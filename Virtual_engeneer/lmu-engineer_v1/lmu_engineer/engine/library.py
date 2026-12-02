"""Leitura dos setups que já existem na pasta do LMU."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..core.catalog import Catalog
from ..core.svm import SvmFile


class LibraryError(Exception):
    pass


@dataclass
class SetupInfo:
    path: Path
    vehicle_class: str | None
    matches_car: bool
    notes: str
    mtime: float


def _notes(svm: SvmFile) -> str:
    line = svm.get("GENERAL", "Notes")
    return line.value.strip('"') if line else ""


def list_setups(folder: Path, catalog: Catalog) -> list[SetupInfo]:
    """Lê os .svm da pasta (sem entrar em subpastas), mais novos primeiro."""
    infos: list[SetupInfo] = []
    for path in folder.iterdir():
        if not path.is_file() or path.suffix.lower() != ".svm":
            continue
        try:
            svm = SvmFile.load(path)
        except OSError:
            continue
        infos.append(
            SetupInfo(
                path=path,
                vehicle_class=svm.vehicle_class,
                matches_car=svm.vehicle_class == catalog.vehicle_class,
                notes=_notes(svm),
                mtime=path.stat().st_mtime,
            )
        )
    return sorted(infos, key=lambda i: i.mtime, reverse=True)


def resolve_base(folder: Path, name: str, catalog: Catalog) -> Path:
    """Acha um setup pelo nome (com ou sem .svm, sem diferenciar maiúsculas)."""
    wanted = name.lower()
    wanted_svm = wanted if wanted.endswith(".svm") else wanted + ".svm"
    hits = [
        p for p in folder.iterdir()
        if p.is_file() and p.name.lower() in (wanted, wanted_svm)
    ]
    if not hits:
        raise LibraryError(f"não achei '{name}' em {folder}")
    if len(hits) > 1:
        raise LibraryError(f"'{name}' é ambíguo em {folder}: {', '.join(p.name for p in hits)}")
    svm = SvmFile.load(hits[0])
    if svm.vehicle_class != catalog.vehicle_class:
        raise LibraryError(
            f"'{hits[0].name}' é de '{svm.vehicle_class}', mas o carro escolhido é "
            f"'{catalog.vehicle_class}'"
        )
    return hits[0]
