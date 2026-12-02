"""Módulo 2: do sintoma relatado pelo piloto a uma mudança de setup.

Cada sintoma tem uma lista de remédios em ordem de prioridade. Um remédio diz o EFEITO
que se quer (ex.: "barra dianteira mais mole"); o sentido do índice de cada ajuste
(índice maior = mais duro?) vem de uma tabela de semântica, com o grau de certeza:

- label:     o sentido aparece nos rótulos dos setups reais
- documented: o sentido vem de guia publicado (e não contradiz os setups reais)
- confirmed: o usuário confirmou no jogo (config --confirm-direction)
- inferred:  suposição razoável, mas sem prova nos arquivos
- unknown:   não dá para saber (ex.: qual lado da distribuição de freio é o dianteiro)

Só se aplica sozinho o que é "label", "documented" ou "confirmed". O resto vira instrução manual.
Uma mudança por vez, em passos pequenos.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from ..core.catalog import ROOT, VERIFIED, Catalog
from ..core.svm import SvmFile

OPPOSITE = {
    "stiffer": "softer", "softer": "stiffer",
    "taller": "lower", "lower": "taller",
    "more_pressure": "less_pressure", "less_pressure": "more_pressure",
    "more_negative_camber": "less_negative_camber",
    "less_negative_camber": "more_negative_camber",
    "more_lock": "less_lock", "less_lock": "more_lock",
    "more_downforce": "less_downforce", "less_downforce": "more_downforce",
    "more_rear_bias": "more_front_bias", "more_front_bias": "more_rear_bias",
    "more_intervention": "less_intervention", "less_intervention": "more_intervention",
    "more_toe_in": "less_toe_in", "less_toe_in": "more_toe_in",
    "more_closed": "more_open", "more_open": "more_closed",
}
TRUSTED = ("label", "documented", "confirmed")
TRUSTED_WITH_INFERRED = ("label", "documented", "confirmed", "inferred")


class DiagnosisError(Exception):
    pass


@dataclass
class Target:
    section: str
    key: str
    old: int
    new: int | None = None
    label: str | None = None


@dataclass
class Suggestion:
    rank: int
    symptom: str
    intent: str
    why: str
    source: str
    confirm_with: str
    want: str
    status: str  # "auto" | "manual" | "unavailable"
    reason: str = ""
    targets: list[Target] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def load_symptoms(car_id: str | None = None, root: Path = ROOT, car_root: Path | None = None) -> dict:
    """Sintomas e semântica comuns a todos os carros, com a semântica própria do carro por cima."""
    data = json.loads((root / "rules" / "symptoms.json").read_text(encoding="utf-8"))
    if car_id:
        path = (car_root or root) / "rules" / f"{car_id}.json"
        if path.exists():
            own = json.loads(path.read_text(encoding="utf-8")).get("semantics", {})
            merged = {k: dict(v) for k, v in data["semantics"].items()}
            for key, sem in own.items():  # campo a campo: o carro não apaga o que é geral (ex. label_up)
                merged[key] = {**merged.get(key, {}), **sem}
            data["semantics"] = merged
    return data


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


def find_symptoms(rules: dict, text: str) -> list[str]:
    """Acha o sintoma pelo id ou por uma frase livre (comparando com os apelidos)."""
    symptoms = rules["symptoms"]
    if text in symptoms:
        return [text]
    wanted = normalize(text)
    scores: dict[str, int] = {}
    for sid, item in symptoms.items():
        best = 0
        for alias in item["aliases"] + [item["name"]]:
            a = normalize(alias)
            if wanted == a:
                best = max(best, 100)
            elif a in wanted or wanted in a:
                best = max(best, len(min(a, wanted, key=len)))
        if best:
            scores[sid] = best
    if not scores:
        return []
    top = max(scores.values())
    return [sid for sid, s in scores.items() if s == top]


_NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?")


def _label_number(label: str | None) -> float | None:
    m = _NUMBER.match((label or "").strip())
    return float(m.group().replace(",", ".")) if m else None


def prove_by_labels(sem: dict | None, catalog: Catalog, section: str, key: str) -> dict | None:
    """Promove um sentido só suposto/documentado a "label" quando os setups do carro provam.

    Vale para ajustes cujo rótulo é um número e cujo número maior tem efeito conhecido
    (``label_up`` na semântica, ex.: taxa de mola maior = mais dura). Precisa de ao menos dois
    índices vistos NESTA seção, em setups do próprio carro, com valores estritamente crescentes
    ou decrescentes.
    """
    if not sem or not sem.get("label_up") or sem["confidence"] not in ("inferred", "documented"):
        return sem
    entry = catalog.entry(section, key) or {}
    points = []
    for idx in entry.get("observed", {}):
        if catalog.status(section, key, int(idx)) != VERIFIED:
            continue
        number = _label_number(catalog.label(section, key, int(idx)))
        if number is not None:
            points.append((int(idx), number))
    points.sort()
    if len(points) < 2:
        return sem
    values = [v for _, v in points]
    up = all(b > a for a, b in zip(values, values[1:]))
    down = all(b < a for a, b in zip(values, values[1:]))
    if not (up or down):
        return sem
    effect = sem["label_up"] if up else OPPOSITE[sem["label_up"]]
    shown = ", ".join(f"{catalog.label(section, key, i)} (índice {i})" for i, _ in points)
    return {**sem, "increase": effect, "confidence": "label",
            "evidence": f"provado nos setups deste carro, {section}: {shown}"}


def effective_semantics(rules: dict, overrides: dict | None = None) -> dict:
    sems = {k: dict(v) for k, v in rules["semantics"].items()}
    for key, effect in (overrides or {}).items():
        if effect not in OPPOSITE:
            raise DiagnosisError(
                f"efeito '{effect}' desconhecido. Opções: {', '.join(sorted(OPPOSITE))}"
            )
        sems[key] = {
            "increase": effect,
            "confidence": "confirmed",
            "evidence": "confirmado pelo usuário no jogo",
        }
    return sems


def _expand(param: str) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for piece in param.split(","):
        sections, key = piece.strip().rsplit(".", 1)
        pairs += [(s, key) for s in sections.split("|")]
    return pairs


def _direction(want: str, increase: str) -> int | None:
    if want == increase:
        return 1
    if OPPOSITE.get(want) == increase:
        return -1
    return None


def evaluate_remedy(
    remedy: dict,
    rank: int,
    symptom_id: str,
    svm: SvmFile,
    catalog: Catalog,
    sems: dict,
    trust: tuple[str, ...] = TRUSTED,
    steps: int = 1,
) -> Suggestion:
    """Avalia um remédio (das regras ou proposto pela IA) contra o setup real.

    O remédio só diz "este ajuste, este efeito, tantos passos". Quem decide se dá para gravar
    é esta função: o ajuste existe, o sentido do índice está provado e o valor cabe.
    """
    sug = Suggestion(
        rank=rank, symptom=symptom_id, intent=remedy["intent"], why=remedy["why"],
        source=remedy["source"], confirm_with=remedy["confirm_with"], want=remedy["want"],
        status="auto",
    )
    problems: list[tuple[str, str]] = []  # (status, motivo)
    for section, key in _expand(remedy["param"]):
        line = svm.get(section, key)
        if line is None:
            problems.append(("unavailable", f"o setup não tem {section}.{key}"))
            continue
        old = int(line.value)
        sug.targets.append(Target(section, key, old))
        sem = prove_by_labels(sems.get(key), catalog, section, key)
        if sem is None or sem.get("increase") is None:
            why = sem["evidence"] if sem else "sem informação sobre o sentido do índice"
            problems.append(("manual", f"{key}: sentido do índice desconhecido. {why}"))
            continue
        sign = _direction(remedy["want"], sem["increase"])
        if sign is None:
            problems.append(("manual", f"{key}: o efeito '{remedy['want']}' não se aplica a esse ajuste"))
            continue
        if sem["confidence"] not in trust:
            problems.append((
                "manual",
                f"{key}: o app ainda não tem prova de que índice maior = mais {sem['increase']} "
                f"(grau: {sem['confidence']}). {sem['evidence']}",
            ))
            continue
        new = old + sign * steps
        entry = catalog.entry(section, key) or {}
        rng = entry.get("range") or {}
        low, high = rng.get("min", 0), rng.get("max")
        if new < low:
            problems.append(("unavailable", f"{section}.{key} já está no mínimo (índice {old})"))
            continue
        if high is not None and new > high:
            problems.append(("unavailable", f"{section}.{key} já está no máximo (índice {old})"))
            continue
        tgt = sug.targets[-1]
        tgt.new = new
        tgt.label = catalog.label(section, key, new)
        if catalog.status(section, key, new) != VERIFIED:
            sug.warnings.append(
                f"{section}.{key}: índice {new} não foi visto num setup deste carro; "
                "confira no jogo (a faixa completa depende dos arquivos do carro)"
            )
    if problems:
        order = {"unavailable": 0, "manual": 1}
        problems.sort(key=lambda p: order[p[0]])
        sug.status = problems[0][0]
        sug.reason = "; ".join(dict.fromkeys(p[1] for p in problems))  # sem repetir (uma por roda)
    return sug


def diagnose(
    symptom_id: str,
    svm: SvmFile,
    catalog: Catalog,
    rules: dict,
    condition: str | None = None,
    overrides: dict | None = None,
    trust: tuple[str, ...] = TRUSTED,
    steps: int = 1,
) -> list[Suggestion]:
    if symptom_id not in rules["symptoms"]:
        raise DiagnosisError(f"sintoma '{symptom_id}' desconhecido")
    sems = effective_semantics(rules, overrides)
    out: list[Suggestion] = []
    for remedy in rules["symptoms"][symptom_id]["remedies"]:
        only = remedy.get("when", {}).get("condition")
        if only and condition not in only:
            continue
        out.append(evaluate_remedy(remedy, len(out) + 1, symptom_id, svm, catalog, sems, trust, steps))
    return out


def to_changes(suggestion: Suggestion) -> list[dict]:
    """Converte uma sugestão aplicável em regras de mudança para o gerador."""
    if suggestion.status != "auto":
        raise DiagnosisError(
            f"a sugestão {suggestion.rank} não é aplicável sozinha: {suggestion.reason}"
        )
    return [
        {"param": f"{t.section}.{t.key}", "value": t.new, "why": suggestion.intent}
        for t in suggestion.targets
    ]
