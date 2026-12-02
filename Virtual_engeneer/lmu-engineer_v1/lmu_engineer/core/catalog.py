"""Catálogo de um carro: quais ajustes existem e o que cada índice significa.

O catálogo é montado a partir de setups reais (``tools/build_catalog.py``). Cada
valor guarda de qual fonte veio. Fonte "nativa" é um setup do próprio carro;
fonte "relacionada" é de um carro parecido (ex.: o Oreca do ELMS) e só serve
como pista, não como confirmação.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

VERIFIED = "verified"  # visto num setup do próprio carro
OTHER_SOURCE = "other_source"  # visto só em carro relacionado
UNOBSERVED = "unobserved"  # nunca visto em nenhum arquivo
UNKNOWN_KEY = "unknown_key"

# Rótulos que dizem "este ajuste não existe neste carro".
NON_ADJUSTABLE = {"non-adjustable", "n/a", "n/d", "fixed"}


class Catalog:
    def __init__(self, data: dict) -> None:
        self.data = data

    @classmethod
    def load(cls, car_id: str, root: Path = ROOT) -> "Catalog":
        path = root / "catalog" / f"{car_id}.json"
        return cls(json.loads(path.read_text(encoding="utf-8")))

    @property
    def car_id(self) -> str:
        return self.data["car_id"]

    @property
    def name(self) -> str:
        return self.data["name"]

    @property
    def file_name(self) -> str:
        return self.data["file_name"]

    @property
    def vehicle_class(self) -> str:
        return self.data["identity"]["vehicle_class_setting"]

    def entry(self, section: str, key: str) -> dict | None:
        return self.data["parameters"].get(section, {}).get(key)

    def keys(self):
        for section, params in self.data["parameters"].items():
            for key in params:
                yield section, key

    def _native(self) -> set[str]:
        return {s for s, meta in self.data["sources"].items() if meta["native"]}

    def status(self, section: str, key: str, index: int) -> str:
        entry = self.entry(section, key)
        if entry is None:
            return UNKNOWN_KEY
        seen = entry.get("observed", {}).get(str(index))
        if not seen:
            return UNOBSERVED
        return VERIFIED if self._native() & set(seen) else OTHER_SOURCE

    def label(self, section: str, key: str, index: int) -> str | None:
        """Rótulo do índice, preferindo o de uma fonte nativa."""
        entry = self.entry(section, key)
        if entry is None:
            return None
        seen = entry.get("observed", {}).get(str(index))
        if not seen:
            return None
        for source in self.data["sources"]:
            if source in seen and self.data["sources"][source]["native"]:
                return seen[source]
        return next(iter(seen.values()))

    def is_fixed(self, section: str, key: str) -> bool:
        """True quando o único valor visto é 0 com rótulo de "não ajustável" (ex.: diferencial do GT3)."""
        entry = self.entry(section, key)
        seen = (entry or {}).get("observed") or {}
        if set(seen) != {"0"}:
            return False
        labels = {str(l).strip().lower() for l in seen["0"].values()}
        return bool(labels) and labels <= NON_ADJUSTABLE
