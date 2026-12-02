"""Ensinar o app com um setup do usuário: vira a semente de um carro/condição.

O cabeçalho do .svm (VehicleClassSetting) diz de que carro ele é. Se o carro escolhido já tem
catálogo no app, só entra uma semente nova; se não tem, o catálogo é montado a partir do arquivo.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

from ..core.catalog_build import build_catalog
from ..core.svm import SvmFile
from .cars import DEFAULT_CONDITIONS, DEFAULT_SESSIONS, CarError, CarStore


class LearnError(Exception):
    pass


def _guess_name_token(name: str) -> str:
    return "".join(c for c in name if c.isalnum())


def learn(store: CarStore, path: str | Path, car_id: str, condition: str) -> list[str]:
    if condition not in DEFAULT_CONDITIONS:
        raise LearnError(f"condição '{condition}' desconhecida")
    path = Path(path)
    try:
        svm = SvmFile.load(path)
    except OSError as exc:
        raise LearnError(f"não consegui ler {path}: {exc}") from exc
    vclass = svm.vehicle_class
    if not vclass or svm.get("GENERAL", "FuelSetting") is None:
        raise LearnError("esse arquivo não parece um setup do LMU (.svm)")
    try:
        car = store.get(car_id)
    except CarError as exc:
        raise LearnError(str(exc)) from exc
    other = store.by_class(vclass)
    if other and other.id != car.id:
        raise LearnError(f"esse setup é do carro '{other.name}', não do '{car.name}'.")
    if car.vehicle_class and car.vehicle_class != vclass:
        raise LearnError(
            f"esse setup é da classe '{vclass}', mas o app conhece o '{car.name}' como '{car.vehicle_class}'."
        )

    user = store.user
    seeds_dir = user / "seeds" / car.id
    seeds_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, seeds_dir / f"{condition}.svm")
    lines = [f"Setup de {DEFAULT_CONDITIONS[condition]['label'].lower()} guardado para o {car.name}."]

    shipped_has_data = (store.shipped / "catalog" / f"{car.id}.json").exists()
    if not shipped_has_data:
        sources = [
            (p.stem, p, True) for p in sorted(seeds_dir.glob("*.svm"))
        ]
        data = build_catalog(car.id, car.name, car.file_name, sources)
        (user / "catalog").mkdir(parents=True, exist_ok=True)
        (user / "catalog" / f"{car.id}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        rules_path = user / "rules" / f"{car.id}.json"
        if not rules_path.exists():
            rules_path.parent.mkdir(parents=True, exist_ok=True)
            rules = {
                "car_id": car.id,
                "version": "aprendido",
                "notes": ["Criado pelo app a partir de um setup do usuário. Sem regras de pista nem de qualy."],
                "conditions": DEFAULT_CONDITIONS,
                "tracks": {},
                "sessions": DEFAULT_SESSIONS,
            }
            rules_path.write_text(json.dumps(rules, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        lines.append(
            "Catálogo criado só com este setup: ajustes fora do que ele mostra vão sair com aviso."
        )
        lines.append("A versão de qualy sai igual à de corrida (sem referência de combustível de qualy).")

    cars_path = user / "data" / "cars.json"
    cars_path.parent.mkdir(parents=True, exist_ok=True)
    existing = json.loads(cars_path.read_text(encoding="utf-8")) if cars_path.exists() else {"cars": []}
    existing["cars"] = [c for c in existing["cars"] if c["id"] != car.id] + [
        {
            "id": car.id, "name": car.name, "category": car.category,
            "vehicle_class": vclass, "file_name": car.file_name,
        }
    ]
    cars_path.write_text(json.dumps(existing, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    lines.append("Use um setup de CORRIDA como exemplo: o combustível dele vira o da corrida.")
    return lines


MAX_FILES = 3000


def learn_folder(store: CarStore, folder: str | Path) -> list[str]:
    """Lê todos os .svm de uma pasta e soma o que eles mostram ao catálogo de cada carro conhecido.

    Os arquivos são copiados (uma vez cada, pelo conteúdo) para a biblioteca do usuário; nada na
    pasta original é alterado. Setups de carros que o app ainda não conhece só são contados.
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise LearnError(f"essa pasta não existe: {folder}")
    files = sorted(folder.rglob("*.svm"))[:MAX_FILES]
    if not files:
        raise LearnError("não achei nenhum setup (.svm) nessa pasta")
    before = {}
    new: Counter = Counter()
    total: Counter = Counter()
    unknown: Counter = Counter()
    invalid = 0
    for path in files:
        try:
            svm = SvmFile.load(path)
            data = path.read_bytes()
        except OSError:
            invalid += 1
            continue
        vclass = svm.vehicle_class
        if not vclass or svm.get("GENERAL", "FuelSetting") is None:
            invalid += 1
            continue
        car = store.by_class(vclass)
        if car is None or store.root_for(car.id) is None:
            unknown[vclass] += 1
            continue
        before.setdefault(car.id, store.observed_count(car.id))
        lib = store.library_dir(car.id)
        lib.mkdir(parents=True, exist_ok=True)
        dest = lib / f"{hashlib.sha1(data).hexdigest()[:12]}.svm"
        total[car.id] += 1
        if not dest.exists():
            dest.write_bytes(data)
            new[car.id] += 1
    lines = []
    for car_id in total:
        gained = store.observed_count(car_id) - before[car_id]
        lines.append(
            f"{store.get(car_id).name}: {total[car_id]} setup(s) lido(s), {new[car_id]} novo(s); "
            f"{gained} valor(es) de ajuste novo(s) aprendido(s)."
        )
    if not total:
        lines.append("Nenhum setup de carro que o app já conhece. Use 'Ensinar com um setup meu' no carro.")
    for vclass, n in unknown.items():
        lines.append(f"Ignorei {n} setup(s) de '{vclass}': carro que o app ainda não conhece.")
    if invalid:
        lines.append(f"Ignorei {invalid} arquivo(s) que não parecem setup do LMU.")
    return lines
