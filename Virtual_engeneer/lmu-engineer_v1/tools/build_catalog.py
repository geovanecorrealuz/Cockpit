"""Monta o catálogo de um carro a partir de setups reais.

Uso:
    python tools/build_catalog.py --car-id oreca_07_wec --name "Oreca 07 Gibson (WEC)" \
        --file-name Oreca07_WEC \
        --source wec_cota_er=tests/fixtures/wec_cota_er.svm:native \
        --source elms_lm_wq=tests/fixtures/elms_lm_wq.svm:related \
        --out catalog/oreca_07_wec.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lmu_engineer.core.catalog_build import build_catalog  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--car-id", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--file-name", required=True)
    ap.add_argument("--source", action="append", required=True, help="tag=caminho:native|related")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    sources = []
    for spec in args.source:
        tag, rest = spec.split("=", 1)
        path, mode = rest.rsplit(":", 1)
        sources.append((tag, path, mode == "native"))
    data = build_catalog(args.car_id, args.name, args.file_name, sources)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"catálogo gravado: {args.out} ({sum(len(v) for v in data['parameters'].values())} ajustes)")


if __name__ == "__main__":
    main()
