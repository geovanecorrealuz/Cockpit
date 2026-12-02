"""Gerador de setups: base + condição + pista + sessão, sempre em duas versões."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..core.catalog import ROOT, Catalog
from ..core.svm import SvmFile
from ..core.validate import Issue, errors, validate
from . import naming
from .trackfx import resolve_effects

SESSIONS = ("race", "quali")


class GenerationError(Exception):
    pass


@dataclass
class Change:
    section: str
    key: str
    old: str
    new: int
    why: str


@dataclass
class Generated:
    session: str
    path: Path | None
    changes: list[Change] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # efeitos de pista que ficaram só como dica


def load_rules(car_id: str, root: Path = ROOT) -> dict:
    return json.loads((root / "rules" / f"{car_id}.json").read_text(encoding="utf-8"))


def _pick(rules: dict, group: str, name: str) -> dict:
    options = rules[group]
    if name not in options:
        raise GenerationError(
            f"{group[:-1]} '{name}' desconhecido. Opções: {', '.join(options)}"
        )
    return options[name]


def _apply(svm: SvmFile, catalog: Catalog, changes: list[dict]) -> list[Change]:
    done: list[Change] = []
    for rule in changes:
        sections, key = rule["param"].rsplit(".", 1)
        for section in sections.split("|"):
            line = svm.get(section, key)
            if line is None:
                raise GenerationError(
                    f"o setup base não tem {section}.{key}; regra '{rule['why']}'"
                )
            if line.value == str(rule["value"]):
                continue
            old = line.value
            svm.set_index(section, key, rule["value"], catalog.label(section, key, rule["value"]))
            done.append(Change(section, key, old, rule["value"], rule["why"]))
    return done


def build_one(
    base: SvmFile,
    catalog: Catalog,
    rules: dict,
    track: str,
    condition: str,
    session: str,
    extra_changes: list[dict] | None = None,
    apply_context: bool = True,
    note: str | None = None,
    notes: list[str] | None = None,
) -> tuple[SvmFile, list[Change]]:
    """Monta uma versão (corrida ou qualy).

    ``apply_context=False`` não reaplica as regras de condição e de pista: usado quando o
    setup base já é de uma sessão em andamento e só se quer a sessão e uma mudança extra.
    """
    cond = _pick(rules, "conditions", condition)
    trk = _pick(rules, "tracks", track)
    ses = _pick(rules, "sessions", session)

    svm = base.copy()
    changes: list[Change] = []
    groups = [cond["changes"], trk["changes"], ses["changes"]] if apply_context else [ses["changes"]]
    for group in groups:
        changes += _apply(svm, catalog, group)
    if apply_context and rules.get("track_effects"):
        effects, skipped = resolve_effects(svm, catalog, rules, track)
        changes += _apply(svm, catalog, effects)
        if notes is not None:
            notes += skipped
    if extra_changes:
        changes += _apply(svm, catalog, extra_changes)
    svm.set_notes(
        note or f"Claude | {catalog.name} | {trk['name']} | {cond['name']} | {ses['name']}"
    )
    return svm, changes


def generate(
    base_path: str | Path,
    catalog: Catalog,
    rules: dict,
    track: str,
    condition: str,
    out_dir: str | Path,
    name_template: str = naming.DEFAULT_TEMPLATE,
    today: date | None = None,
    create_dir: bool = True,
    extra_changes: list[dict] | None = None,
    apply_context: bool = True,
    note: str | None = None,
) -> list[Generated]:
    naming.check_template(name_template)
    base = SvmFile.load(base_path)
    out_dir = Path(out_dir)
    today = today or date.today()

    results: list[Generated] = []
    built: list[tuple[str, SvmFile, list[Change], list[Issue], list[str]]] = []
    for session in SESSIONS:
        skipped: list[str] = []
        svm, changes = build_one(
            base, catalog, rules, track, condition, session,
            extra_changes=extra_changes, apply_context=apply_context, note=note, notes=skipped,
        )
        issues = validate(svm, catalog)
        if errors(issues):
            raise GenerationError(
                "setup bloqueado pela validação:\n" + "\n".join(str(i) for i in errors(issues))
            )
        built.append((session, svm, changes, issues, skipped))

    if create_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    elif not out_dir.is_dir():
        raise GenerationError(f"a pasta de saída não existe: {out_dir}")
    for session, svm, changes, issues, skipped in built:
        values = {
            "carro": catalog.file_name,
            "pista": rules["tracks"][track]["name"],
            "condicao": rules["conditions"][condition]["name"],
            "sessao": rules["sessions"][session]["name"],
            "data": today.isoformat(),
            "versao": "v1",
        }
        path = naming.unique_path(out_dir, naming.render(name_template, values))
        svm.save(path)
        results.append(Generated(session, path, changes, issues, skipped))
    return results
