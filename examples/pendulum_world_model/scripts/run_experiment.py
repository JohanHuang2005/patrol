#!/usr/bin/env python3
"""Pendulum-v1 world-model RL — AEA CONTRACT.

Classic MBRL setting (PETS / MBPO lineage on Gym Pendulum):
  - ensemble probabilistic dynamics
  - short-horizon model rollouts to train a SAC actor-critic
  - optional CEM planner eval
Primary metric: eval_return (higher is better).
External env: Gymnasium Pendulum-v1 (Brockman et al. Gym classic control).
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any

# Allow offline reuse of a preinstalled gymnasium (optional).
# Set AEA_GYMNASIUM_SITE to a site-packages dir that contains gymnasium,
# e.g. export AEA_GYMNASIUM_SITE=/path/to/.venv/lib/python3.12/site-packages
_extra = Path(
    __import__("os").environ.get(
        "AEA_GYMNASIUM_SITE",
        "/home/huangyouhan/projects/GTTworkspace/.venv/lib/python3.12/site-packages",
    )
)
if _extra.is_dir() and str(_extra) not in sys.path:
    sys.path.insert(0, str(_extra))

import gymnasium as gym
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.distributions import Normal


DEFAULTS: dict[str, Any] = {
    "lr": 3e-4,
    "model_lr": 1e-3,
    "batch_size": 256,
    "train_iters": 1500,
    "model_epochs": 50,
    "ensemble_size": 5,
    "hidden": 200,
    "rollout_horizon": 15,
    "model_rollouts": 400,
    "real_ratio": 0.05,
    "collect_steps": 250,
    "gamma": 0.99,
    "tau": 0.005,
    "cem_pop": 200,
    "cem_elite": 20,
    "cem_iters": 5,
    "planner": "policy",  # policy | cem
    "grad_clip": 1.0,
    "warmup_random": 2000,
    "eval_episodes": 8,
    "sac_updates": 100,
}


def load_overrides(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = dict(DEFAULTS)
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        key, raw = key.strip(), raw.strip()
        try:
            if raw.lower() in ("true", "false"):
                out[key] = raw.lower() == "true"
            elif any(c in raw.lower() for c in (".", "e")) and _is_number(raw):
                out[key] = float(raw)
            else:
                try:
                    out[key] = int(raw)
                except ValueError:
                    out[key] = raw
        except ValueError:
            out[key] = raw
    return out


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def as_float(cfg: dict[str, Any], key: str) -> float:
    return float(cfg[key])


def as_int(cfg: dict[str, Any], key: str) -> int:
    return int(float(cfg[key]))


def as_str(cfg: dict[str, Any], key: str) -> str:
    return str(cfg[key]).strip().lower()


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


class ReplayBuffer:
    def __init__(self, obs_dim: int, act_dim: int, cap: int = 200_000) -> None:
        self.cap = cap
        self.ptr = 0
        self.size = 0
        self.obs = np.zeros((cap, obs_dim), dtype=np.float32)
        self.act = np.zeros((cap, act_dim), dtype=np.float32)
        self.rew = np.zeros((cap, 1), dtype=np.float32)
        self.nxt = np.zeros((cap, obs_dim), dtype=np.float32)
        self.done = np.zeros((cap, 1), dtype=np.float32)

    def add(self, o, a, r, n, d) -> None:
        self.obs[self.ptr] = o
        self.act[self.ptr] = a
        self.rew[self.ptr] = r
        self.nxt[self.ptr] = n
        self.done[self.ptr] = d
        self.ptr = (self.ptr + 1) % self.cap
        self.size = min(self.size + 1, self.cap)

    def sample(self, batch: int, device: torch.device):
        idx = np.random.randint(0, self.size, size=batch)
        return (
            torch.as_tensor(self.obs[idx], device=device),
            torch.as_tensor(self.act[idx], device=device),
            torch.as_tensor(self.rew[idx], device=device),
            torch.as_tensor(self.nxt[idx], device=device),
            torch.as_tensor(self.done[idx], device=device),
        )


class ProbDynamics(nn.Module):
    def __init__(self, obs_dim: int, act_dim: int, hidden: int) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(obs_dim + act_dim, hidden),
            nn.SiLU(),
            nn.Linear(hidden, hidden),
            nn.SiLU(),
        )
        self.mean = nn.Linear(hidden, obs_dim + 1)  # Δobs + reward
        self.logvar = nn.Linear(hidden, obs_dim + 1)

    def forward(self, obs: torch.Tensor, act: torch.Tensor):
        h = self.net(torch.cat([obs, act], dim=-1))
        mean = self.mean(h)
        logvar = self.logvar(h).clamp(-5.0, 2.0)
        return mean, logvar


class EnsembleDynamics(nn.Module):
    def __init__(self, n: int, obs_dim: int, act_dim: int, hidden: int) -> None:
        super().__init__()
        self.models = nn.ModuleList(
            [ProbDynamics(obs_dim, act_dim, hidden) for _ in range(n)]
        )

    def nll(self, obs, act, nxt, rew) -> torch.Tensor:
        target = torch.cat([nxt - obs, rew], dim=-1)
        losses = []
        for m in self.models:
            mean, logvar = m(obs, act)
            inv = torch.exp(-logvar)
            losses.append(((mean - target) ** 2 * inv + logvar).mean())
        return torch.stack(losses).mean()

    @torch.no_grad()
    def step(self, obs: torch.Tensor, act: torch.Tensor):
        # random member per batch item (PETS-style)
        b = obs.size(0)
        idx = torch.randint(0, len(self.models), (b,), device=obs.device)
        means, logvars = [], []
        for m in self.models:
            mean, logvar = m(obs, act)
            means.append(mean)
            logvars.append(logvar)
        mean = torch.stack(means, dim=0)  # [E,B,D]
        logvar = torch.stack(logvars, dim=0)
        gather = idx.view(1, b, 1).expand(1, b, mean.size(-1))
        mean = mean.gather(0, gather).squeeze(0)
        logvar = logvar.gather(0, gather).squeeze(0)
        std = torch.exp(0.5 * logvar)
        sample = mean + std * torch.randn_like(mean)
        delta = sample[:, :-1]
        rew = sample[:, -1:]
        return obs + delta, rew


class SquashedGaussianActor(nn.Module):
    def __init__(self, obs_dim: int, act_dim: int, hidden: int, max_action: float) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(obs_dim, hidden),
            nn.ReLU(),
            nn.Linear(hidden, hidden),
            nn.ReLU(),
        )
        self.mu = nn.Linear(hidden, act_dim)
        self.log_std = nn.Linear(hidden, act_dim)
        self.max_action = max_action

    def forward(self, obs: torch.Tensor, deterministic: bool = False):
        h = self.net(obs)
        mu = self.mu(h)
        log_std = self.log_std(h).clamp(-20, 2)
        std = log_std.exp()
        dist = Normal(mu, std)
        if deterministic:
            u = mu
        else:
            u = dist.rsample()
        a = torch.tanh(u) * self.max_action
        # log prob with tanh correction
        logp = dist.log_prob(u) - torch.log(1 - torch.tanh(u).pow(2) + 1e-6)
        logp = logp.sum(-1, keepdim=True)
        return a, logp


class Critic(nn.Module):
    def __init__(self, obs_dim: int, act_dim: int, hidden: int) -> None:
        super().__init__()
        self.q1 = nn.Sequential(
            nn.Linear(obs_dim + act_dim, hidden),
            nn.ReLU(),
            nn.Linear(hidden, hidden),
            nn.ReLU(),
            nn.Linear(hidden, 1),
        )
        self.q2 = nn.Sequential(
            nn.Linear(obs_dim + act_dim, hidden),
            nn.ReLU(),
            nn.Linear(hidden, hidden),
            nn.ReLU(),
            nn.Linear(hidden, 1),
        )

    def forward(self, obs, act):
        x = torch.cat([obs, act], dim=-1)
        return self.q1(x), self.q2(x)


class SACAgent:
    def __init__(
        self,
        obs_dim: int,
        act_dim: int,
        hidden: int,
        max_action: float,
        lr: float,
        gamma: float,
        tau: float,
        device: torch.device,
    ) -> None:
        self.device = device
        self.gamma = gamma
        self.tau = tau
        self.max_action = max_action
        self.actor = SquashedGaussianActor(obs_dim, act_dim, hidden, max_action).to(device)
        self.critic = Critic(obs_dim, act_dim, hidden).to(device)
        self.critic_t = Critic(obs_dim, act_dim, hidden).to(device)
        self.critic_t.load_state_dict(self.critic.state_dict())
        self.a_opt = torch.optim.Adam(self.actor.parameters(), lr=lr)
        self.c_opt = torch.optim.Adam(self.critic.parameters(), lr=lr)
        self.log_alpha = torch.tensor(math.log(0.2), device=device, requires_grad=True)
        self.alpha_opt = torch.optim.Adam([self.log_alpha], lr=lr)
        self.target_entropy = -float(act_dim)

    @property
    def alpha(self) -> torch.Tensor:
        return self.log_alpha.exp()

    @torch.no_grad()
    def act(self, obs: np.ndarray, deterministic: bool = False) -> np.ndarray:
        o = torch.as_tensor(obs[None], dtype=torch.float32, device=self.device)
        a, _ = self.actor(o, deterministic=deterministic)
        return a.cpu().numpy()[0]

    def update(self, batch, grad_clip: float) -> dict[str, float]:
        obs, act, rew, nxt, done = batch
        with torch.no_grad():
            a2, logp2 = self.actor(nxt)
            q1_t, q2_t = self.critic_t(nxt, a2)
            q_t = torch.min(q1_t, q2_t) - self.alpha * logp2
            y = rew + (1.0 - done) * self.gamma * q_t
        q1, q2 = self.critic(obs, act)
        c_loss = F.mse_loss(q1, y) + F.mse_loss(q2, y)
        self.c_opt.zero_grad(set_to_none=True)
        c_loss.backward()
        if grad_clip > 0:
            torch.nn.utils.clip_grad_norm_(self.critic.parameters(), grad_clip)
        self.c_opt.step()

        a, logp = self.actor(obs)
        q1_pi, q2_pi = self.critic(obs, a)
        q_pi = torch.min(q1_pi, q2_pi)
        a_loss = (self.alpha.detach() * logp - q_pi).mean()
        self.a_opt.zero_grad(set_to_none=True)
        a_loss.backward()
        if grad_clip > 0:
            torch.nn.utils.clip_grad_norm_(self.actor.parameters(), grad_clip)
        self.a_opt.step()

        alpha_loss = -(self.log_alpha * (logp + self.target_entropy).detach()).mean()
        self.alpha_opt.zero_grad(set_to_none=True)
        alpha_loss.backward()
        self.alpha_opt.step()

        with torch.no_grad():
            for p, pt in zip(self.critic.parameters(), self.critic_t.parameters()):
                pt.data.mul_(1 - self.tau).add_(self.tau * p.data)

        return {
            "critic_loss": float(c_loss.item()),
            "actor_loss": float(a_loss.item()),
            "alpha": float(self.alpha.item()),
        }


def train_dynamics(
    ens: EnsembleDynamics,
    buf: ReplayBuffer,
    opt: torch.optim.Optimizer,
    epochs: int,
    batch: int,
    device: torch.device,
) -> float:
    if buf.size < batch:
        return 0.0
    ens.train()
    total = 0.0
    steps = 0
    for _ in range(epochs):
        obs, act, rew, nxt, _ = buf.sample(batch, device)
        loss = ens.nll(obs, act, nxt, rew)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        total += float(loss.item())
        steps += 1
    return total / max(steps, 1)


@torch.no_grad()
def model_generate(
    ens: EnsembleDynamics,
    agent: SACAgent,
    buf: ReplayBuffer,
    horizon: int,
    n_rollouts: int,
    device: torch.device,
) -> list[tuple]:
    """Produce synthetic transitions via dynamics rollouts (MBPO)."""
    if buf.size == 0:
        return []
    idx = np.random.randint(0, buf.size, size=n_rollouts)
    obs = torch.as_tensor(buf.obs[idx], device=device)
    out = []
    for _ in range(horizon):
        act, _ = agent.actor(obs)
        nxt, rew = ens.step(obs, act)
        done = torch.zeros((obs.size(0), 1), device=device)
        for i in range(obs.size(0)):
            out.append(
                (
                    obs[i].cpu().numpy(),
                    act[i].cpu().numpy(),
                    float(rew[i].item()),
                    nxt[i].cpu().numpy(),
                    0.0,
                )
            )
        obs = nxt
    return out


def cem_action(
    ens: EnsembleDynamics,
    obs0: np.ndarray,
    act_dim: int,
    max_action: float,
    horizon: int,
    pop: int,
    elite: int,
    iters: int,
    device: torch.device,
) -> np.ndarray:
    """CEM open-loop plan; return first action (PETS-style)."""
    mu = np.zeros((horizon, act_dim), dtype=np.float32)
    std = np.ones((horizon, act_dim), dtype=np.float32) * (0.5 * max_action)
    o0 = torch.as_tensor(np.tile(obs0[None], (pop, 1)), device=device, dtype=torch.float32)
    for _ in range(iters):
        eps = np.random.randn(pop, horizon, act_dim).astype(np.float32)
        actions = np.clip(mu + std * eps, -max_action, max_action)
        a_t = torch.as_tensor(actions, device=device)
        obs = o0.clone()
        ret = torch.zeros(pop, device=device)
        for t in range(horizon):
            nxt, rew = ens.step(obs, a_t[:, t, :])
            ret += rew.squeeze(-1)
            obs = nxt
        vals = ret.cpu().numpy()
        elite_idx = vals.argsort()[-elite:]
        elite_acts = actions[elite_idx]
        mu = elite_acts.mean(axis=0)
        std = elite_acts.std(axis=0) + 1e-3
    return mu[0]


def eval_policy(
    env_name: str,
    agent: SACAgent,
    ens: EnsembleDynamics,
    planner: str,
    episodes: int,
    max_action: float,
    cem_cfg: dict[str, int],
    device: torch.device,
    seed: int,
) -> float:
    scores = []
    for ep in range(episodes):
        env = gym.make(env_name)
        obs, _ = env.reset(seed=seed + 1000 + ep)
        done = False
        total = 0.0
        while not done:
            if planner == "cem":
                a = cem_action(
                    ens,
                    obs.astype(np.float32),
                    act_dim=env.action_space.shape[0],
                    max_action=max_action,
                    horizon=cem_cfg["horizon"],
                    pop=cem_cfg["pop"],
                    elite=cem_cfg["elite"],
                    iters=cem_cfg["iters"],
                    device=device,
                )
            else:
                a = agent.act(obs.astype(np.float32), deterministic=True)
            obs, r, term, trunc, _ = env.step(a)
            total += float(r)
            done = term or trunc
        env.close()
        scores.append(total)
    return float(np.mean(scores))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--overrides", required=True)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--gpu", type=str, default="")
    args = p.parse_args()

    run_dir = Path(args.out)
    run_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_overrides(Path(args.overrides))
    set_seed(int(args.seed))

    env_name = "Pendulum-v1"
    env = gym.make(env_name)
    obs_dim = int(env.observation_space.shape[0])
    act_dim = int(env.action_space.shape[0])
    max_action = float(env.action_space.high[0])

    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    hidden = as_int(cfg, "hidden")
    ens = EnsembleDynamics(
        as_int(cfg, "ensemble_size"), obs_dim, act_dim, hidden
    ).to(device)
    model_opt = torch.optim.Adam(ens.parameters(), lr=as_float(cfg, "model_lr"))
    agent = SACAgent(
        obs_dim,
        act_dim,
        hidden,
        max_action,
        lr=as_float(cfg, "lr"),
        gamma=as_float(cfg, "gamma"),
        tau=as_float(cfg, "tau"),
        device=device,
    )
    buf = ReplayBuffer(obs_dim, act_dim)
    model_buf = ReplayBuffer(obs_dim, act_dim, cap=300_000)

    train_iters = max(1, as_int(cfg, "train_iters"))
    collect_steps = max(1, as_int(cfg, "collect_steps"))
    warmup_random = max(0, as_int(cfg, "warmup_random"))
    batch_size = max(32, as_int(cfg, "batch_size"))
    model_epochs = max(1, as_int(cfg, "model_epochs"))
    sac_updates = max(1, as_int(cfg, "sac_updates"))
    rollout_horizon = max(1, as_int(cfg, "rollout_horizon"))
    model_rollouts = max(1, as_int(cfg, "model_rollouts"))
    real_ratio = min(1.0, max(0.0, as_float(cfg, "real_ratio")))
    grad_clip = as_float(cfg, "grad_clip")
    planner = as_str(cfg, "planner")
    if planner not in ("policy", "cem"):
        raise ValueError(f"unknown planner={planner!r} (policy|cem)")

    print(
        f"pendulum_wm start seed={args.seed} device={device} env={env_name} "
        f"iters={train_iters} ensemble={as_int(cfg, 'ensemble_size')} "
        f"hidden={hidden} planner={planner}"
    )

    # warm start random
    obs, _ = env.reset(seed=int(args.seed))
    for t in range(warmup_random):
        a = env.action_space.sample()
        nxt, r, term, trunc, _ = env.step(a)
        buf.add(obs, a, r, nxt, float(term))
        obs = nxt
        if term or trunc:
            obs, _ = env.reset()

    metrics_path = run_dir / "metrics.jsonl"
    best_ret: float | None = None
    best_iter = 0
    final_ret = -1e9
    t0 = time.time()
    cem_cfg = {
        "horizon": rollout_horizon,
        "pop": as_int(cfg, "cem_pop"),
        "elite": as_int(cfg, "cem_elite"),
        "iters": as_int(cfg, "cem_iters"),
    }

    with metrics_path.open("w", encoding="utf-8") as fh:
        for it in range(1, train_iters + 1):
            # real collect
            for _ in range(collect_steps):
                a = agent.act(obs.astype(np.float32), deterministic=False)
                nxt, r, term, trunc, _ = env.step(a)
                buf.add(obs, a, r, nxt, float(term))
                obs = nxt
                if term or trunc:
                    obs, _ = env.reset()

            model_loss = train_dynamics(
                ens, buf, model_opt, model_epochs, batch_size, device
            )

            # refill model buffer
            model_buf = ReplayBuffer(obs_dim, act_dim, cap=300_000)
            syn = model_generate(
                ens, agent, buf, rollout_horizon, model_rollouts, device
            )
            for o, a, r, n, d in syn:
                model_buf.add(o, a, r, n, d)

            last_stats = {"critic_loss": 0.0, "actor_loss": 0.0, "alpha": 0.0}
            for _ in range(sac_updates):
                n_real = max(1, int(batch_size * real_ratio))
                n_model = batch_size - n_real
                if buf.size < n_real or model_buf.size < max(n_model, 1):
                    batch = buf.sample(min(batch_size, buf.size), device)
                else:
                    ro, ra, rr, rn, rd = buf.sample(n_real, device)
                    mo, ma, mr, mn, md = model_buf.sample(n_model, device)
                    batch = (
                        torch.cat([ro, mo], 0),
                        torch.cat([ra, ma], 0),
                        torch.cat([rr, mr], 0),
                        torch.cat([rn, mn], 0),
                        torch.cat([rd, md], 0),
                    )
                last_stats = agent.update(batch, grad_clip)

            eval_ret = eval_policy(
                env_name,
                agent,
                ens,
                planner,
                episodes=as_int(cfg, "eval_episodes"),
                max_action=max_action,
                cem_cfg=cem_cfg,
                device=device,
                seed=int(args.seed) + it,
            )
            final_ret = eval_ret
            if best_ret is None or eval_ret > best_ret:
                best_ret = eval_ret
                best_iter = it
                torch.save(
                    {
                        "actor": agent.actor.state_dict(),
                        "critic": agent.critic.state_dict(),
                        "dynamics": ens.state_dict(),
                        "best_eval_return": best_ret,
                        "iter": it,
                    },
                    run_dir / "model_best.pt",
                )

            row = {
                "step": it,
                "iter": it,
                "eval_return": eval_ret,
                "model_nll": model_loss,
                "buffer": buf.size,
                "critic_loss": last_stats["critic_loss"],
                "actor_loss": last_stats["actor_loss"],
                "alpha": last_stats["alpha"],
                "elapsed_sec": time.time() - t0,
            }
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            print(
                f"iter={it}/{train_iters} eval_return={eval_ret:.2f} "
                f"model_nll={model_loss:.4f} buf={buf.size} "
                f"best={best_ret:.2f}"
            )

    env.close()
    config = {k: cfg[k] for k in DEFAULTS}
    summary = {
        "best": best_ret,
        "final": final_ret,
        "best_iter": best_iter,
        "primary_metric": "eval_return",
        "higher_is_better": True,
        "train_iters": train_iters,
        "seed": int(args.seed),
        "device": str(device),
        "elapsed_sec": time.time() - t0,
        "config": config,
        "env": env_name,
        "method": "ensemble_dynamics_mbpo_sac",
        "lineage": "PETS (Chua et al.) / MBPO (Janner et al.) on Gym Pendulum",
    }
    (run_dir / "result_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(
        f"done best_eval_return={best_ret:.2f} (iter {best_iter}) "
        f"final={final_ret:.2f} elapsed={time.time() - t0:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
