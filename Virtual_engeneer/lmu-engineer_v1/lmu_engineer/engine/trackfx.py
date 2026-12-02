"""Efeitos de pista: mudanças RELATIVAS ao setup, aplicadas só quando o sentido do índice está provado."""
from __future__ import annotations

import json
from pathlib import Path

from ..core.catalog import Catalog
from ..core.svm import SvmFile
from .diagnosis import TRUSTED, _direction, _expand, prove_by_labels


def load_effects(root: Path) -> dict:
    path = root / "rules" / "track_effects.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("effects", {})


def resolve_effects(svm: SvmFile, catalog: Catalog, rules: dict, track: str) -> tuple[list[dict], list[str]]:
    """Devolve (mudanças aplicáveis, avisos do que ficou só como dica).

    Cada efeito é tudo-ou-nada: se um dos ajustes não tem sentido provado, nenhum deles é mexido,
    para não deixar o carro assimétrico.
    """
    changes: list[dict] = []
    notes: list[str] = []
    sems = rules.get("semantics", {})
    for effect in rules.get("track_effects", {}).get(track, []):
        planned: list[dict] = []
        problem: str | None = None
        for section, key in _expand(effect["param"]):
            line = svm.get(section, key)
            if line is None:
                problem = f"o setup não tem {section}.{key}"
                break
            sem = prove_by_labels(sems.get(key), catalog, section, key)
            sign = _direction(effect["want"], sem["increase"]) if sem and sem.get("increase") else None
            if sign is None:
                problem = f"{key}: o sentido do índice não é conhecido"
                break
            if sem["confidence"] not in TRUSTED:
                problem = f"{key}: o sentido do índice ainda é suposição ({sem['confidence']})"
                break
            old = int(line.value)
            new = old + sign * effect["steps"]
            rng = (catalog.entry(section, key) or {}).get("range") or {}
            if new < rng.get("min", 0) or (rng.get("max") is not None and new > rng["max"]):
                problem = f"{section}.{key} não tem mais folga nesse sentido (índice {old})"
                break
            planned.append({
                "param": f"{section}.{key}", "value": new,
                "why": f"pista: {effect['why']} [{effect['source']}]",
            })
        if problem:
            notes.append(f"Não apliquei ({effect['want']}: {effect['why']}): {problem}. Fica como dica.")
        else:
            changes += planned
    return changes, notes
