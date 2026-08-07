"""CRUP — Chunked Reliable Upload Protocol (application-layer resume)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

DEFAULT_CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB
DEFAULT_WINDOW = 2

PHASE_IDLE = "idle"
PHASE_HANDSHAKE = "handshake"
PHASE_TRANSFER = "transfer"
PHASE_VERIFY = "verify"
PHASE_DONE = "done"


@runtime_checkable
class Transport(Protocol):
    def ensure_parent(self, path: str) -> None: ...

    def write_chunk(self, path: str, offset: int, data: bytes) -> None: ...

    def size(self, path: str) -> int: ...

    def read_text(self, path: str) -> str | None: ...

    def write_text(self, path: str, text: str) -> None: ...

    def sha256(self, path: str) -> str: ...

    def rename(self, src: str, dest: str) -> None: ...

    def remove(self, path: str) -> None: ...

    def truncate(self, path: str, length: int) -> None: ...


def empty_stats() -> dict[str, Any]:
    return {
        "bytes_sent": 0,
        "bytes_acked": 0,
        "chunks_ok": 0,
        "chunks_fail": 0,
        "retransmit_bytes": 0,
        "ticks": 0,
        "ack_history": [],
        "started_at": None,
        "finished_at": None,
    }


def ensure_crup_defaults(cfg: dict[str, Any]) -> dict[str, Any]:
    out = dict(cfg)
    out.setdefault("chunk_size", DEFAULT_CHUNK_SIZE)
    out.setdefault("window", DEFAULT_WINDOW)
    out.setdefault("file_size", None)
    out.setdefault("file_sha256", None)
    out.setdefault("acked_bytes", 0)
    out.setdefault("remote_partial", None)
    out.setdefault("remote_meta", None)
    out.setdefault("phase", PHASE_IDLE)
    out.setdefault("ssh_port", None)
    out.setdefault("ssh_opts", [])
    stats = out.get("stats")
    if not isinstance(stats, dict):
        out["stats"] = empty_stats()
    else:
        base = empty_stats()
        base.update(stats)
        out["stats"] = base
    return out


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            block = f.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def resolve_paths(dest: str) -> tuple[str, str, str]:
    """Return (final, partial, meta) remote/local path strings."""
    final = dest.rstrip("/")
    return final, f"{final}.crup.partial", f"{final}.crup.meta.json"


def _record_ack(stats: dict[str, Any], acked: int) -> None:
    hist = stats.setdefault("ack_history", [])
    hist.append({"ts": time.time(), "acked_bytes": int(acked)})
    # keep bounded
    if len(hist) > 500:
        del hist[:-500]
    stats["bytes_acked"] = max(int(stats.get("bytes_acked") or 0), int(acked))


def _read_local_chunk(src: Path, offset: int, size: int) -> bytes:
    with src.open("rb") as f:
        f.seek(offset)
        return f.read(size)


def _load_remote_meta(transport: Transport, meta_path: str) -> dict[str, Any] | None:
    raw = transport.read_text(meta_path)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _write_remote_meta(transport: Transport, meta_path: str, meta: dict[str, Any]) -> None:
    transport.write_text(meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")


def run_crup_tick(
    cfg: dict[str, Any],
    src: Path,
    transport: Transport,
    dest_final: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Advance CRUP by one tick. Returns (updated_cfg, action_rows)."""
    cfg = ensure_crup_defaults(cfg)
    actions: list[dict[str, Any]] = []
    stats = cfg["stats"]
    stats["ticks"] = int(stats.get("ticks") or 0) + 1
    if stats.get("started_at") is None:
        stats["started_at"] = time.time()

    chunk_size = int(cfg["chunk_size"])
    window = max(1, int(cfg["window"]))
    final, partial, meta_path = resolve_paths(dest_final)
    cfg["remote_partial"] = partial
    cfg["remote_meta"] = meta_path

    try:
        if cfg.get("phase") == PHASE_DONE:
            actions.append(
                {
                    "ts": time.time(),
                    "skill": "upload",
                    "action": "upload_done",
                    "ok": True,
                    "phase": PHASE_DONE,
                    "acked_bytes": cfg.get("acked_bytes"),
                    "file_size": cfg.get("file_size"),
                }
            )
            cfg["last_status"] = "ok"
            cfg["last_upload_at"] = time.time()
            return cfg, actions

        # --- handshake ---
        need_hs = cfg.get("phase") in (PHASE_IDLE, PHASE_HANDSHAKE, None) or not cfg.get("file_sha256")
        if need_hs or cfg.get("phase") == PHASE_VERIFY:
            # VERIFY path handled below; handshake when idle/handshake
            pass

        if cfg.get("phase") in (PHASE_IDLE, PHASE_HANDSHAKE) or not cfg.get("file_sha256"):
            size = src.stat().st_size
            digest = file_sha256(src)
            # src changed → reset
            if cfg.get("file_sha256") and cfg["file_sha256"] != digest:
                actions.append(
                    {
                        "ts": time.time(),
                        "skill": "upload",
                        "action": "crup_reset",
                        "reason": "src_changed",
                    }
                )
                cfg["acked_bytes"] = 0
                try:
                    transport.remove(partial)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    transport.remove(meta_path)
                except Exception:  # noqa: BLE001
                    pass

            cfg["file_size"] = size
            cfg["file_sha256"] = digest
            transport.ensure_parent(final)
            transport.ensure_parent(partial)

            remote_meta = _load_remote_meta(transport, meta_path)
            remote_size = transport.size(partial)
            acked = 0
            if (
                remote_meta
                and remote_meta.get("file_sha256") == digest
                and int(remote_meta.get("file_size") or -1) == size
            ):
                meta_acked = int(remote_meta.get("acked_bytes") or 0)
                acked = min(remote_size, meta_acked, size)
                if remote_size != meta_acked:
                    # half-write: truncate to safe ACK
                    if acked < remote_size:
                        transport.truncate(partial, acked)
                    actions.append(
                        {
                            "ts": time.time(),
                            "skill": "upload",
                            "action": "crup_reconcile",
                            "remote_size": remote_size,
                            "meta_acked": meta_acked,
                            "acked_bytes": acked,
                        }
                    )
            else:
                # fresh transfer
                if remote_size > 0:
                    transport.truncate(partial, 0)
                acked = 0

            cfg["acked_bytes"] = acked
            _record_ack(stats, acked)
            meta = {
                "file_size": size,
                "file_sha256": digest,
                "acked_bytes": acked,
                "chunk_size": chunk_size,
            }
            _write_remote_meta(transport, meta_path, meta)
            cfg["phase"] = PHASE_TRANSFER
            actions.append(
                {
                    "ts": time.time(),
                    "skill": "upload",
                    "action": "crup_handshake",
                    "ok": True,
                    "file_size": size,
                    "file_sha256": digest,
                    "acked_bytes": acked,
                    "chunk_size": chunk_size,
                    "window": window,
                }
            )

        file_size = int(cfg["file_size"] or 0)
        acked = int(cfg["acked_bytes"] or 0)

        if acked >= file_size and file_size >= 0:
            cfg["phase"] = PHASE_VERIFY
        elif cfg.get("phase") == PHASE_TRANSFER:
            base_seq = acked // chunk_size
            for i in range(window):
                offset = (base_seq + i) * chunk_size
                if offset >= file_size:
                    break
                length = min(chunk_size, file_size - offset)
                # bytes already covered by cumulative ACK (shouldn't happen for i=0)
                if offset < acked:
                    continue
                data = _read_local_chunk(src, offset, length)
                prev_hw = int(stats.get("high_water_sent") or 0)
                is_retransmit = offset < prev_hw
                expected = offset + length
                try:
                    # Mark high-water before send so in-flight kills still count retries as retransmit.
                    stats["high_water_sent"] = max(prev_hw, expected)
                    transport.write_chunk(partial, offset, data)
                    remote_size = transport.size(partial)
                    if remote_size != expected:
                        raise RuntimeError(
                            f"ack mismatch: remote_size={remote_size} expected={expected}"
                        )
                    stats["bytes_sent"] = int(stats.get("bytes_sent") or 0) + length
                    if is_retransmit:
                        stats["retransmit_bytes"] = int(stats.get("retransmit_bytes") or 0) + length
                    stats["chunks_ok"] = int(stats.get("chunks_ok") or 0) + 1
                    acked = expected
                    cfg["acked_bytes"] = acked
                    _record_ack(stats, acked)
                    _write_remote_meta(
                        transport,
                        meta_path,
                        {
                            "file_size": file_size,
                            "file_sha256": cfg["file_sha256"],
                            "acked_bytes": acked,
                            "chunk_size": chunk_size,
                        },
                    )
                    actions.append(
                        {
                            "ts": time.time(),
                            "skill": "upload",
                            "action": "chunk_send",
                            "ok": True,
                            "seq": offset // chunk_size,
                            "offset": offset,
                            "length": length,
                            "acked_bytes": acked,
                            "retransmit": is_retransmit,
                        }
                    )
                    actions.append(
                        {
                            "ts": time.time(),
                            "skill": "upload",
                            "action": "ack",
                            "acked_bytes": acked,
                            "file_size": file_size,
                        }
                    )
                    if is_retransmit:
                        actions.append(
                            {
                                "ts": time.time(),
                                "skill": "upload",
                                "action": "retransmit",
                                "offset": offset,
                                "length": length,
                            }
                        )
                except Exception as exc:  # noqa: BLE001
                    stats["chunks_fail"] = int(stats.get("chunks_fail") or 0) + 1
                    # Go-Back-N: do not advance ACK past last good
                    cfg["last_status"] = "error"
                    cfg["phase"] = PHASE_TRANSFER
                    actions.append(
                        {
                            "ts": time.time(),
                            "skill": "upload",
                            "action": "chunk_send",
                            "ok": False,
                            "seq": offset // chunk_size,
                            "offset": offset,
                            "length": length,
                            "error": str(exc),
                            "acked_bytes": acked,
                        }
                    )
                    actions.append(
                        {
                            "ts": time.time(),
                            "skill": "upload",
                            "action": "upload_failed",
                            "error": str(exc),
                            "acked_bytes": acked,
                            "phase": PHASE_TRANSFER,
                        }
                    )
                    return cfg, actions

            cfg["acked_bytes"] = acked
            if acked >= file_size:
                cfg["phase"] = PHASE_VERIFY
            else:
                cfg["phase"] = PHASE_TRANSFER
                cfg["last_status"] = "transferring"
                cfg["last_upload_at"] = time.time()
                return cfg, actions

        # --- verify ---
        if cfg.get("phase") == PHASE_VERIFY:
            remote_digest = transport.sha256(partial)
            ok = remote_digest == cfg.get("file_sha256")
            actions.append(
                {
                    "ts": time.time(),
                    "skill": "upload",
                    "action": "verify",
                    "ok": ok,
                    "expected": cfg.get("file_sha256"),
                    "actual": remote_digest,
                }
            )
            if not ok:
                cfg["last_status"] = "verify_failed"
                cfg["phase"] = PHASE_HANDSHAKE
                cfg["acked_bytes"] = 0
                cfg["file_sha256"] = None
                try:
                    transport.remove(partial)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    transport.remove(meta_path)
                except Exception:  # noqa: BLE001
                    pass
                actions.append(
                    {
                        "ts": time.time(),
                        "skill": "upload",
                        "action": "upload_failed",
                        "error": "checksum mismatch",
                    }
                )
                return cfg, actions

            transport.ensure_parent(final)
            # replace final
            try:
                transport.remove(final)
            except Exception:  # noqa: BLE001
                pass
            transport.rename(partial, final)
            try:
                transport.remove(meta_path)
            except Exception:  # noqa: BLE001
                pass
            cfg["phase"] = PHASE_DONE
            cfg["last_status"] = "ok"
            cfg["last_upload_at"] = time.time()
            stats["finished_at"] = time.time()
            actions.append(
                {
                    "ts": time.time(),
                    "skill": "upload",
                    "action": "upload_done",
                    "ok": True,
                    "src": str(src),
                    "dest": final,
                    "file_size": file_size,
                    "file_sha256": cfg.get("file_sha256"),
                    "stats": {
                        "bytes_sent": stats.get("bytes_sent"),
                        "retransmit_bytes": stats.get("retransmit_bytes"),
                        "chunks_ok": stats.get("chunks_ok"),
                        "chunks_fail": stats.get("chunks_fail"),
                        "ticks": stats.get("ticks"),
                    },
                }
            )
            # compat for smoke tests / reports
            actions.append(
                {
                    "ts": time.time(),
                    "skill": "upload",
                    "action": "upload_once",
                    "ok": True,
                    "src": str(src),
                    "dest": final,
                    "mode": "resumable",
                }
            )
            return cfg, actions

    except Exception as exc:  # noqa: BLE001
        cfg["last_status"] = "error"
        actions.append(
            {
                "ts": time.time(),
                "skill": "upload",
                "action": "upload_failed",
                "error": str(exc),
                "phase": cfg.get("phase"),
                "acked_bytes": cfg.get("acked_bytes"),
            }
        )
        return cfg, actions

    return cfg, actions
