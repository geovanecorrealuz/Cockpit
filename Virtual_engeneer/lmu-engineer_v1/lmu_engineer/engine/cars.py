"""Carros do LMU: a lista por categoria e o que o app já sabe de cada um.

Um carro está "pronto" quando tem catálogo e ao menos um setup de referência (semente). Os dados
que vêm com o app ficam na pasta do app; o que o usuário ensina ("Ensinar com um setup meu") fica
na pasta de dados do usuário e sobrevive a atualizações do app.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..core.catalog import ROOT, Catalog
from ..core.config import data_dir
from .tracks import load_tracks

CATEGORY_ORDER = ["Hypercar", "LMP2", "LMP3", "LMGT3", "GTE"]
DEFAULT_CONDITIONS = {
    "dry": {"name": "Dry", "label": "Seco", "seed": "dry", "changes": []},
    "wet": {"name": "Wet", "label": "Chuva", "seed": "wet", "changes": []},
}
DEFAULT_SESSIONS = {
    "race": {"name": "Race", "changes": []},
    "quali": {"name": "Quali", "changes": []},
}


class CarError(Exception):
    pass


@dataclass
class CarInfo:
    id: str
    name: str
    category: str
    vehicle_class: str | None
    file_name: str
    ready: bool = False
    conditions: tuple[str, ...] = ()

    @property
    def menu_label(self) -> str:
        return self.name if self.ready else f"{self.name}  (falta setup de exemplo)"


def default_user_root() -> Path:
    return data_dir() / "aprendido"


class CarStore:
    def __init__(self, shipped: Path = ROOT, user: Path | None = None) -> None:
        self.shipped = Path(shipped)
        self.user = Path(user) if user is not None else default_user_root()
        self.extra_tracks = None  # função opcional que devolve pistas achadas nas pastas reais

    # ---- lista ---------------------------------------------------------------
    def _read_cars(self, root: Path) -> list[dict]:
        path = root / "data" / "cars.json"
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8")).get("cars", [])

    def _raw(self) -> list[dict]:
        merged: dict[str, dict] = {}
        for entry in self._read_cars(self.shipped) + self._read_cars(self.user):
            merged[entry["id"]] = {**merged.get(entry["id"], {}), **entry}
        return list(merged.values())

    def cars(self) -> list[CarInfo]:
        out = []
        for e in self._raw():
            info = CarInfo(e["id"], e["name"], e["category"], e.get("vehicle_class"), e["file_name"])
            info.conditions = tuple(self.conditions(info.id))
            info.ready = self.root_for(info.id) is not None and bool(info.conditions)
            out.append(info)
        return out

    def categories(self) -> list[str]:
        found = {c.category for c in self.cars()}
        ordered = [c for c in CATEGORY_ORDER if c in found]
        return ordered + sorted(found - set(ordered))

    def in_category(self, category: str) -> list[CarInfo]:
        cars = [c for c in self.cars() if c.category == category]
        return sorted(cars, key=lambda c: (not c.ready, c.name))

    def get(self, car_id: str) -> CarInfo:
        for c in self.cars():
            if c.id == car_id:
                return c
        raise CarError(f"carro '{car_id}' desconhecido")

    def by_class(self, vehicle_class: str | None) -> CarInfo | None:
        if not vehicle_class:
            return None
        return next((c for c in self.cars() if c.vehicle_class == vehicle_class), None)

    # ---- dados do carro ------------------------------------------------------
    def root_for(self, car_id: str) -> Path | None:
        for root in (self.user, self.shipped):
            if (root / "catalog" / f"{car_id}.json").exists():
                return root
        return None

    def seed_path(self, car_id: str, seed: str) -> Path | None:
        for root in (self.user, self.shipped):
            path = root / "seeds" / car_id / f"{seed}.svm"
            if path.exists():
                return path
        return None

    def rules(self, car_id: str) -> dict:
        root = self.root_for(car_id)
        if root is None:
            raise CarError(f"o app ainda não tem dados do carro '{car_id}'")
        rules = json.loads((root / "rules" / f"{car_id}.json").read_text(encoding="utf-8"))
        conds = rules.setdefault("conditions", {})
        for cid, default in DEFAULT_CONDITIONS.items():
            if cid not in conds:  # o nome existe sempre; só há setup de referência se houver semente
                conds[cid] = json.loads(json.dumps(default))
        tracks = rules.setdefault("tracks", {})
        extra = self.extra_tracks() if self.extra_tracks else []
        for t in [*load_tracks(), *extra]:  # pista sem regra própria: parte da semente, sem ajuste
            tracks.setdefault(t.id, {"name": t.name, "label": t.label, "changes": []})
        from .diagnosis import load_symptoms
        from .trackfx import load_effects

        rules["semantics"] = load_symptoms(car_id, car_root=root)["semantics"]
        rules["track_effects"] = load_effects(ROOT)
        return rules

    def conditions(self, car_id: str) -> list[str]:
        if self.root_for(car_id) is None:
            return []
        rules = self.rules(car_id)
        return [c for c, v in rules["conditions"].items() if self.seed_path(car_id, v.get("seed", c))]

    def catalog(self, car_id: str) -> Catalog:
        root = self.root_for(car_id)
        if root is None:
            raise CarError(f"o app ainda não tem dados do carro '{car_id}'")
        cat = Catalog.load(car_id, root)
        self._merge_library(cat, car_id)
        return cat

    def library_dir(self, car_id: str) -> Path:
        return self.user / "library" / car_id

    def _merge_library(self, cat: Catalog, car_id: str) -> None:
        """Soma ao catálogo o que os setups guardados pelo usuário mostram (índices e rótulos)."""
        from ..core.svm import SvmFile

        lib = self.library_dir(car_id)
        if not lib.is_dir():
            return
        for path in sorted(lib.glob("*.svm")):
            svm = SvmFile.load(path)
            if svm.vehicle_class != cat.vehicle_class:
                continue
            tag = f"user_{path.stem}"
            cat.data["sources"][tag] = {
                "file": path.name, "native": True, "vehicle_class_setting": svm.vehicle_class,
            }
            for line in svm.settings():
                entry = cat.entry(line.section, line.key) if line.section else None
                if entry is None or entry.get("kind") != "index":
                    continue
                entry.setdefault("observed", {}).setdefault(line.value, {})[tag] = line.label or ""

    def observed_count(self, car_id: str) -> int:
        cat = self.catalog(car_id)
        return sum(len(e.get("observed", {})) for s, k in cat.keys() if (e := cat.entry(s, k)))

    def seed_for(self, car_id: str, condition: str) -> Path:
        rules = self.rules(car_id)
        cond = rules["conditions"].get(condition)
        if cond is None:
            raise CarError(f"condição '{condition}' desconhecida para este carro")
        path = self.seed_path(car_id, cond.get("seed", condition))
        if path is None:
            raise CarError(
                f"este carro não tem setup de referência para '{cond.get('label', condition)}'. "
                "Use 'Ensinar com um setup meu' para adicionar um."
            )
        return path
