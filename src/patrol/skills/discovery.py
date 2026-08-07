"""Discover skill plugins under ``patrol.skills.<name>.skill`` automatically."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from typing import Any

from patrol.skills.base import Skill


def discover_skill_instances() -> list[Skill]:
    """Load every ``*Skill`` class from sibling packages that ship ``skill.py``.

    Adding a new skill requires only ``src/patrol/skills/<name>/skill.py`` — no
    manual registry edit. Packages without a concrete ``*Skill`` class are skipped.
    """
    import patrol.skills as skills_pkg

    found: list[Skill] = []
    seen_names: set[str] = set()

    for mod_info in pkgutil.iter_modules(skills_pkg.__path__, skills_pkg.__name__ + "."):
        if mod_info.name.endswith(".discovery") or mod_info.name.endswith(".base"):
            continue
        # Only load packages that look like skill plugins (have skill submodule).
        short = mod_info.name.rsplit(".", 1)[-1]
        if short.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{mod_info.name}.skill")
        except ModuleNotFoundError:
            continue
        except Exception:  # noqa: BLE001 — bad plugin must not break registry
            continue

        for cls_name, obj in inspect.getmembers(mod, inspect.isclass):
            if not cls_name.endswith("Skill"):
                continue
            if obj.__module__ != mod.__name__:
                continue
            try:
                instance: Any = obj()
            except TypeError:
                continue
            if not isinstance(instance, Skill):
                continue
            try:
                name = instance.describe().name
            except Exception:  # noqa: BLE001
                continue
            if name in seen_names:
                continue
            seen_names.add(name)
            found.append(instance)

    found.sort(key=lambda s: s.describe().name)
    return found
