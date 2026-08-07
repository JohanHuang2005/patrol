# Changelog

## 1.6.1 — 2026-08-07

Fix CI: `max_queue_depth_for_gpus` scales from the explicit GPU list so runners
without `nvidia-smi` pass unit tests. Matrix `fail-fast: false`.

Git tag: `v1.6.1`

## 1.6.0 — 2026-08-07 (v1 final)

Open-source **patrol** release: rename from AEA, drop legacy compat, CRUP upload
skill helpers, chat-first caller docs, CI and community docs under `docs/`.

Git tag: `v1.6`

## 1.5.0 — 2026-08-06

Lock post-approve human contract; adaptive GPU packing via `patrol_update_hardware`.

Git tag: `v1.5` (`5895101`)

## 1.4.0 — 2026-08-04

Records SSOT (`session` / `runtime` / `journal`); outer caller skill; skill-owned defaults.

Git tag: `v1.4` (`b645b05`)

## 1.3.0 — 2026-08-03

GPU ownership boundary; Beijing-time records; explore guards; lean audit trail.

Git tag: `v1.3` (`d49b3a3`)

## 1.2.0 — 2026-07-30

Guardrails, long-run budgets, and architecture/deploy docs.

Git tag: `v1.2` (`7f27aef`)

## 1.1.0 — 2026-07-28

Drop legacy campaign CLI path; NL plan + skills-only layout.

Git tag: `v1.1` (`78eed9c`)

## 1.0.0 — 2026-07-27

NL session platform with pluggable skills (experiment / upload).

Git tag: `v1.0` (`cabcfc4`)
