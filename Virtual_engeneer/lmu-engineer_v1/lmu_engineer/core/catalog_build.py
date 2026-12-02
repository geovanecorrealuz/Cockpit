"""Monta o catálogo de um carro a partir de setups reais (usado pelo app e por tools/)."""
from __future__ import annotations

from pathlib import Path

from .svm import SvmFile


def _kind_of(key: str, values: list[str]) -> str:
    if key == "Notes":
        return "text"
    for v in values:
        try:
            int(v)
        except ValueError:
            return "float"
    return "index"


def build_catalog(
    car_id: str, name: str, file_name: str, sources: list[tuple[str, str | Path, bool]]
) -> dict:
    """``sources``: lista de (tag, caminho do .svm, nativo?). A 1ª nativa dá a identidade do carro.

    Fonte nativa é setup do próprio carro; não nativa é de um carro parecido e só serve de pista.
    """
    meta: dict[str, dict] = {}
    files: dict[str, SvmFile] = {}
    for tag, path, native in sources:
        svm = SvmFile.load(path)
        files[tag] = svm
        meta[tag] = {"file": Path(path).name, "native": native, "vehicle_class_setting": svm.vehicle_class}

    native_tag = next((t for t, m in meta.items() if m["native"]), None)
    if native_tag is None:
        raise ValueError("precisa de ao menos uma fonte nativa")
    native = files[native_tag]
    veh_hint = next(
        (ln.raw[2:] for ln in native.lines if ln.kind == "comment" and ln.raw.startswith("//VEH=")),
        None,
    )
    identity = {
        "vehicle_class_setting": native.vehicle_class,
        "upgrade_setting": native.get("", "UpgradeSetting").value,
        "veh_path_hint": veh_hint,
    }

    params: dict[str, dict] = {}
    for tag, svm in files.items():
        for line in svm.settings():
            if line.section == "":
                continue
            entry = params.setdefault(line.section, {}).setdefault(
                line.key, {"values": [], "observed": {}}
            )
            entry["values"].append(line.value)
            entry["observed"].setdefault(line.value, {})[tag] = line.label or ""

    out_params: dict[str, dict] = {}
    for section, keys in params.items():
        for key, entry in keys.items():
            kind = _kind_of(key, entry["values"])
            item: dict = {"kind": kind, "adjust": "unknown"}
            if kind == "index":
                item["observed"] = entry["observed"]
            out_params.setdefault(section, {})[key] = item

    return {
        "car_id": car_id,
        "name": name,
        "file_name": file_name,
        "game": "LMU",
        "identity": identity,
        "sources": meta,
        "parameters": out_params,
        "notes": [
            "Faixas completas dos parâmetros ainda não conhecidas: 'observed' lista "
            "só os índices vistos em setups reais.",
            "'adjust' diz se o ajuste pode ser feito dentro do carro; 'unknown' até confirmar.",
        ],
    }
