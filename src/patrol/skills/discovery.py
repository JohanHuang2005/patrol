"""Discover skill plugins from built-in package + external skill roots."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import sys
from pathlib import Path
from typing import Any

from patrol.env import env_get
from patrol.skills.base import Skill

# Extra roots set by CLI (--skill-path); env / ~/.patrol/skills always consulted.
_EXTRA_ROOTS: list[Path] = []
# name -> filesystem path of the skill package directory
_SKILL_SOURCES: dict[str, str] = {}


def set_extra_skill_roots(paths: list[Path] | str | None) -> None:
    """Replace CLI-provided extra skill search roots (absolute paths)."""
    global _EXTRA_ROOTS
    if not paths:
        _EXTRA_ROOTS = []
        return
    if isinstance(paths, (str, Path)):
        raw_list: list[Any] = [paths]
    else:
        raw_list = list(paths)
    out: list[Path] = []
    for raw in raw_list:
        p = Path(str(raw)).expanduser().resolve()
        if p.is_dir():
            out.append(p)
    _EXTRA_ROOTS = out


def skill_source(name: str) -> str:
    return _SKILL_SOURCES.get(name, "")


def all_skill_sources() -> dict[str, str]:
    return dict(_SKILL_SOURCES)


def resolve_external_skill_roots(extra: list[Path] | None = None) -> list[Path]:
    """Ordered external roots: PATROL_SKILL_PATHS, ~/.patrol/skills, then CLI extras."""
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        try:
            key = str(p.resolve())
        except OSError:
            key = str(p)
        if key in seen:
            return
        if p.is_dir():
            seen.add(key)
            roots.append(p)

    env = str(env_get("PATROL_SKILL_PATHS", "") or "").strip()
    if env:
        for part in env.split(":"):
            part = part.strip()
            if part:
                _add(Path(part).expanduser())

    _add(Path.home() / ".patrol" / "skills")

    for p in list(extra or []) + list(_EXTRA_ROOTS):
        _add(Path(p).expanduser())

    return roots


def _iter_skill_dirs(root: Path) -> list[Path]:
    """Yield skill package dirs under root.

    - If ``root/skill.py`` exists, ``root`` itself is one skill.
    - Else each immediate child directory that contains ``skill.py`` is a skill.
    """
    if (root / "skill.py").is_file():
        return [root]
    found: list[Path] = []
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    for child in children:
        if child.is_dir() and not child.name.startswith("_") and (child / "skill.py").is_file():
            found.append(child)
    return found


def _load_skill_classes_from_module(mod: Any) -> list[Any]:
    """Instantiate *Skill classes; duck-type core hooks (enrich_notify is optional)."""
    required = (
        "describe",
        "draft_config",
        "validate_config",
        "briefing",
        "tools",
        "on_tick",
        "triggers",
        "report_section",
    )
    instances: list[Any] = []
    for cls_name, obj in inspect.getmembers(mod, inspect.isclass):
        if not cls_name.endswith("Skill"):
            continue
        if obj.__module__ != mod.__name__:
            continue
        try:
            instance: Any = obj()
        except TypeError:
            continue
        # Prefer Protocol when complete; otherwise accept core hooks only so
        # older external skills (pre enrich_notify) still load.
        if isinstance(instance, Skill) or all(callable(getattr(instance, m, None)) for m in required):
            instances.append(instance)
    return instances


def _load_from_skill_dir(skill_dir: Path) -> list[tuple[Any, str]]:
    """Load ``skill.py`` from a directory as an isolated package (supports relative imports)."""
    import types

    import importlib.util

    skill_dir = skill_dir.resolve()
    skill_py = skill_dir / "skill.py"
    if not skill_py.is_file():
        return []

    uniq = f"_patrol_ext_skill_{abs(hash(str(skill_dir))) & 0xFFFFFFFF:x}"
    pkg_name = uniq
    mod_name = f"{uniq}.skill"

    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(skill_dir)]  # type: ignore[attr-defined]
        sys.modules[pkg_name] = pkg

    # Load optional package __init__
    init_py = skill_dir / "__init__.py"
    if init_py.is_file() and not getattr(sys.modules[pkg_name], "__file__", None):
        init_spec = importlib.util.spec_from_file_location(
            pkg_name, init_py, submodule_search_locations=[str(skill_dir)]
        )
        if init_spec and init_spec.loader:
            try:
                init_spec.loader.exec_module(sys.modules[pkg_name])
            except Exception:  # noqa: BLE001
                pass

    spec = importlib.util.spec_from_file_location(
        mod_name,
        skill_py,
        submodule_search_locations=[str(skill_dir)],
    )
    if spec is None or spec.loader is None:
        return []
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = pkg_name
    sys.modules[mod_name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception:  # noqa: BLE001 — bad plugin must not break registry
        sys.modules.pop(mod_name, None)
        return []

    out: list[tuple[Any, str]] = []
    for inst in _load_skill_classes_from_module(mod):
        out.append((inst, str(skill_dir)))
    return out


def _discover_builtin() -> list[tuple[Any, str]]:
    import patrol.skills as skills_pkg

    found: list[tuple[Any, str]] = []
    for mod_info in pkgutil.iter_modules(skills_pkg.__path__, skills_pkg.__name__ + "."):
        if mod_info.name.endswith(".discovery") or mod_info.name.endswith(".base"):
            continue
        short = mod_info.name.rsplit(".", 1)[-1]
        if short.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{mod_info.name}.skill")
        except ModuleNotFoundError:
            continue
        except Exception:  # noqa: BLE001
            continue
        try:
            pkg = importlib.import_module(mod_info.name)
            src = str(Path(next(iter(pkg.__path__))).resolve())
        except Exception:  # noqa: BLE001
            src = mod_info.name
        for inst in _load_skill_classes_from_module(mod):
            found.append((inst, src))
    return found


def discover_skill_instances() -> list[Skill]:
    """Load built-in then external skills; external same-name entries override built-ins."""
    global _SKILL_SOURCES
    _SKILL_SOURCES = {}

    by_name: dict[str, Skill] = {}

    def _register(inst: Any, source: str, *, override: bool) -> None:
        try:
            name = inst.describe().name
        except Exception:  # noqa: BLE001
            return
        if name in by_name and not override:
            return
        by_name[name] = inst
        _SKILL_SOURCES[name] = source

    for inst, src in _discover_builtin():
        _register(inst, src, override=False)

    for root in resolve_external_skill_roots():
        for skill_dir in _iter_skill_dirs(root):
            for inst, src in _load_from_skill_dir(skill_dir):
                _register(inst, src, override=True)

    return [by_name[n] for n in sorted(by_name)]
