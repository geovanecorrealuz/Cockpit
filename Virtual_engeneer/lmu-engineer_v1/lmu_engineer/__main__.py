"""Linha de comando do Engenheiro de Setup LMU."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core.catalog import Catalog
from .core.config import Config, ConfigError
from .core.svm import SvmFile
from .core.validate import errors, validate
from .engine import naming
from .engine.cars import CarError, CarStore
from .engine.diagnosis import (
    OPPOSITE, TRUSTED, TRUSTED_WITH_INFERRED, DiagnosisError, diagnose,
    find_symptoms, load_symptoms, to_changes,
)
from .engine.generator import GenerationError, generate, load_rules
from .engine.library import LibraryError, list_setups, resolve_base

STATUS_TAG = {"auto": "aplicável", "manual": "manual", "unavailable": "indisponível"}


class CliError(Exception):
    pass


def _base_and_out(args, cfg: Config, catalog: Catalog) -> tuple[Path, Path, bool]:
    """Resolve o setup base e a pasta de saída. Sem --out, usa a pasta do LMU da pista."""
    track_dir = None
    if args.base_name or not args.out:
        track_dir = cfg.track_dir(args.track)
    if args.base_name:
        base = resolve_base(track_dir, args.base_name, catalog)
    elif args.base:
        base = Path(args.base)
    else:
        raise CliError("informe --base (arquivo) ou --base-name (nome na pasta da pista)")
    if args.out:
        return base, Path(args.out), True
    return base, track_dir, False  # pasta do LMU: nunca criar


def _print_results(results) -> None:
    for r in results:
        print(f"\n{r.session}: {r.path}")
        for c in r.changes:
            print(f"  {c.section}.{c.key}: {c.old} -> {c.new}  ({c.why})")
        for i in r.issues:
            print(f"  {i}")


def cmd_config(args, cfg: Config) -> int:
    changed = False
    if args.settings_dir:
        cfg.lmu_settings_dir = args.settings_dir
        changed = True
        if not Path(args.settings_dir).is_dir():
            print(f"aviso: a pasta {args.settings_dir} não existe neste computador")
    for item in args.track_folder or []:
        if "=" not in item:
            raise CliError("use --track-folder pista=\"nome da subpasta\"")
        track, name = item.split("=", 1)
        cfg.track_folders[track.strip()] = name.strip()
        changed = True
    if args.name_template:
        naming.check_template(args.name_template)
        cfg.name_template = args.name_template
        changed = True
    if args.confirm_direction or args.forget_direction:
        rules = load_symptoms(args.car)
        for item in args.confirm_direction or []:
            if "=" not in item:
                raise CliError("use --confirm-direction Chave=efeito")
            key, effect = (s.strip() for s in item.split("=", 1))
            if key not in rules["semantics"]:
                raise CliError(f"ajuste '{key}' desconhecido para {args.car}")
            if effect not in OPPOSITE:
                raise CliError(f"efeito '{effect}' desconhecido. Opções: {', '.join(sorted(OPPOSITE))}")
            cfg.semantics_overrides[key] = effect
            changed = True
        for key in args.forget_direction or []:
            cfg.semantics_overrides.pop(key, None)
            changed = True
    if changed:
        cfg.save()
        print("configuração salva")
    print(f"padrão de nome: {cfg.name_template}")
    print(f"pasta de setups do LMU: {cfg.lmu_settings_dir or '(não configurada)'}")
    for track, name in sorted(cfg.track_folders.items()):
        print(f"  pista {track} -> subpasta '{name}'")
    for key, effect in sorted(cfg.semantics_overrides.items()):
        print(f"  sentido confirmado: {key} (índice maior = {effect})")
    if cfg.lmu_settings_dir and Path(cfg.lmu_settings_dir).is_dir():
        print("subpastas encontradas: " + (", ".join(cfg.subfolders()) or "(nenhuma)"))
    return 0


def cmd_list(args, cfg: Config) -> int:
    catalog = Catalog.load(args.car)
    folder = cfg.track_dir(args.track)
    infos = list_setups(folder, catalog)
    if not infos:
        print(f"nenhum .svm em {folder}")
        return 0
    print(f"{folder}")
    for i in infos:
        mark = "este carro" if i.matches_car else f"outro carro ({i.vehicle_class})"
        print(f"  {i.path.name}  [{mark}]  {i.notes}")
    return 0


def cmd_generate(args, cfg: Config) -> int:
    template = args.name_template or cfg.name_template
    store = CarStore()
    catalog = store.catalog(args.car)
    rules = store.rules(args.car)
    if args.base or args.base_name:
        base, out, create = _base_and_out(args, cfg, catalog)
    else:  # sem setup base: parte da semente do carro
        base = store.seed_for(args.car, args.condition)
        out, create = (Path(args.out), True) if args.out else (cfg.track_dir(args.track, must_exist=False), True)
    results = generate(
        base, catalog, rules, args.track, args.condition, out, template, create_dir=create
    )
    _print_results(results)
    return 0


def cmd_diagnose(args, cfg: Config) -> int:
    rules = load_symptoms(args.car)
    if args.list:
        for sid, item in rules["symptoms"].items():
            print(f"{sid}: {item['name']}")
        return 0
    if not args.symptom:
        raise CliError("informe --symptom (id ou frase) ou use --list")
    found = find_symptoms(rules, args.symptom)
    if not found:
        raise CliError("não entendi o sintoma. Opções: " + ", ".join(rules["symptoms"]))
    if len(found) > 1:
        raise CliError("sintoma ambíguo, escolha um: " + ", ".join(found))
    sid = found[0]
    if not args.track or not args.condition:
        raise CliError("informe --track e --condition")

    catalog = Catalog.load(args.car)
    base, out, create = _base_and_out(args, cfg, catalog)
    trust = TRUSTED_WITH_INFERRED if args.allow_inferred else TRUSTED
    suggestions = diagnose(
        sid, SvmFile.load(base), catalog, rules,
        condition=args.condition, overrides=cfg.semantics_overrides, trust=trust,
    )

    print(f"Sintoma: {rules['symptoms'][sid]['name']}  ({sid})")
    print(f"Base: {base.name}\n")
    for s in suggestions:
        print(f"{s.rank}. [{STATUS_TAG[s.status]}] {s.intent}")
        print(f"   por quê: {s.why} (fonte: {s.source})")
        for t in s.targets:
            if t.new is not None:
                lbl = f" ({t.label})" if t.label else ""
                print(f"   mudança: {t.section}.{t.key}: {t.old} -> {t.new}{lbl}")
        if s.reason:
            print(f"   motivo: {s.reason}")
        for w in s.warnings:
            print(f"   aviso: {w}")
        print(f"   confirme com: {s.confirm_with}")
    print("\nMude uma coisa por vez. Para gerar o setup novo: --apply <número>")

    if args.apply is None:
        return 0
    if not 1 <= args.apply <= len(suggestions):
        raise CliError(f"--apply deve estar entre 1 e {len(suggestions)}")
    chosen = suggestions[args.apply - 1]
    changes = to_changes(chosen)
    results = generate(
        base, catalog, load_rules(args.car), args.track, args.condition, out,
        args.name_template or cfg.name_template, create_dir=create,
        extra_changes=changes, apply_context=False,
        note=f"Claude | {sid} | {chosen.intent}",
    )
    _print_results(results)
    return 0


def cmd_validate(args, cfg: Config) -> int:
    catalog = Catalog.load(args.car)
    issues = validate(SvmFile.load(args.file), catalog)
    for i in issues:
        print(i)
    print(f"{len(errors(issues))} erro(s), {len(issues) - len(errors(issues))} aviso(s)")
    return 1 if errors(issues) else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="lmu_engineer")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, need_track=True):
        p.add_argument("--car", default="oreca_07_wec")
        p.add_argument("--track", required=need_track)

    c = sub.add_parser("config", help="pasta do LMU, padrão de nome e sentidos confirmados")
    c.add_argument("--car", default="oreca_07_wec")
    c.add_argument("--settings-dir", help="pasta de setups do LMU (a que tem uma subpasta por pista)")
    c.add_argument("--track-folder", action="append", metavar="PISTA=SUBPASTA")
    c.add_argument("--name-template")
    c.add_argument("--confirm-direction", action="append", metavar="CHAVE=EFEITO",
                   help="ex.: RearBrakeSetting=more_rear_bias (índice maior = mais freio atrás)")
    c.add_argument("--forget-direction", action="append", metavar="CHAVE")
    c.set_defaults(func=cmd_config)

    l = sub.add_parser("list", help="lista os setups da pasta da pista")
    common(l)
    l.set_defaults(func=cmd_list)

    g = sub.add_parser("generate", help="gera o par corrida/qualy (sem --base, parte do setup de referência do carro)")
    common(g)
    g.add_argument("--condition", required=True)
    g.add_argument("--base", help="arquivo .svm base (qualquer lugar)")
    g.add_argument("--base-name", help="nome do setup base na pasta da pista")
    g.add_argument("--out", help="pasta de saída; sem isso grava na pasta do LMU da pista")
    g.add_argument("--name-template")
    g.set_defaults(func=cmd_generate)

    d = sub.add_parser("diagnose", help="Módulo 2: do sintoma à mudança de setup")
    d.add_argument("--car", default="oreca_07_wec")
    d.add_argument("--list", action="store_true", help="lista os sintomas conhecidos")
    d.add_argument("--symptom", help="id ou frase, ex.: \"sai de frente na entrada\"")
    d.add_argument("--track")
    d.add_argument("--condition")
    d.add_argument("--base")
    d.add_argument("--base-name")
    d.add_argument("--out")
    d.add_argument("--name-template")
    d.add_argument("--allow-inferred", action="store_true",
                   help="também aplica sozinho mudanças cujo sentido de índice é só suposição")
    d.add_argument("--apply", type=int, help="número da sugestão a aplicar (gera corrida e qualy)")
    d.set_defaults(func=cmd_diagnose)

    v = sub.add_parser("validate", help="confere um .svm contra o catálogo")
    v.add_argument("file")
    v.add_argument("--car", default="oreca_07_wec")
    v.set_defaults(func=cmd_validate)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, Config.load())
    except (ConfigError, CliError, GenerationError, LibraryError, DiagnosisError, CarError,
            naming.TemplateError) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
