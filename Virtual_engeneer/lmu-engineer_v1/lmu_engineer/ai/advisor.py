"""Engenheiro de IA: entende o relato e propõe ajustes; o código valida tudo antes de aceitar.

A IA só escolhe entre opções fechadas: um sintoma conhecido (ou "outro"), grupos de ajuste da lista
``rules/ai_adjustments.json``, um efeito do vocabulário do app e de 1 a 3 passos. Ela nunca escreve
índice nem chave de arquivo. Cada proposta passa pelo MESMO avaliador das regras
(``diagnosis.evaluate_remedy``): o ajuste existe no carro, o sentido do índice está provado e o
valor cabe. O que não passa vira sugestão "manual", com o motivo.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..core.catalog import ROOT, Catalog
from ..core.svm import SvmFile
from ..engine.diagnosis import OPPOSITE, TRUSTED, Suggestion, effective_semantics, evaluate_remedy
from ..engine.diagnosis import prove_by_labels
from .backend import AiError, Backend

OTHER = "outro"
MAX_PROPOSALS = 3
MAX_STEPS = 3
PHASES = ("entrada", "meio", "saida", "reta", "frenagem", "desconhecida")
SEVERITIES = ("leve", "media", "forte")

WANT_PT = {
    "stiffer": "mais duro", "softer": "mais mole", "taller": "mais alto", "lower": "mais baixo",
    "more_pressure": "mais pressão", "less_pressure": "menos pressão",
    "more_negative_camber": "mais câmber negativo", "less_negative_camber": "menos câmber negativo",
    "more_lock": "mais travamento", "less_lock": "menos travamento",
    "more_downforce": "mais carga", "less_downforce": "menos carga",
    "more_rear_bias": "freio mais para trás", "more_front_bias": "freio mais para a frente",
    "more_intervention": "mais intervenção", "less_intervention": "menos intervenção",
    "more_toe_in": "mais convergência", "less_toe_in": "menos convergência",
    "more_closed": "mais fechado", "more_open": "mais aberto",
}

SYSTEM = """Você é um engenheiro de corrida de simracing (Le Mans Ultimate) falando com o piloto, em português do Brasil.
Receba o relato do piloto e o contexto (carro, pista, condição, valores atuais do setup) e devolva a análise pela ferramenta.

Regras:
1. Escolha o sintoma pelo id da lista "sintomas_conhecidos". Se nada servir, use "outro". Se o relato for ambíguo, preencha "pergunta" com UMA pergunta curta e deixe "propostas" vazio.
2. Proponha no máximo 3 mudanças, da mais importante para a menos. Cada uma usa só um "grupo" da lista "ajustes", um "efeito" da lista permitida e de 1 a 3 "passos". Prefira 1 passo.
3. Nunca cite números de índice, nomes de arquivo ou valores que não estejam no contexto. Você não conhece a escala interna do jogo.
4. O campo "o_app_aplica_sozinho" só informa se o app consegue gravar a mudança sozinho; escolha pelo mérito de engenharia, não por ele.
5. Considere a pista, a condição e o tipo de carro. Mude pouca coisa por vez; explique o porquê em 1 ou 2 frases.
6. Se o relato não tem a ver com setup (ex.: técnica de pilotagem), diga isso em "explicacao" e não proponha mudanças."""


@dataclass
class Proposal:
    group: str
    want: str
    steps: int
    why: str


@dataclass
class AiAdvice:
    symptom_id: str
    phase: str
    severity: str
    question: str
    explanation: str
    proposals: list[Proposal] = field(default_factory=list)


def load_groups(root: Path = ROOT) -> dict[str, dict]:
    data = json.loads((root / "rules" / "ai_adjustments.json").read_text(encoding="utf-8"))
    return {g["id"]: g for g in data["groups"]}


def build_schema(symptom_ids: list[str], group_ids: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "sintoma": {"type": "string", "enum": [*symptom_ids, OTHER]},
            "fase": {"type": "string", "enum": list(PHASES)},
            "gravidade": {"type": "string", "enum": list(SEVERITIES)},
            "pergunta": {"type": "string", "description": "uma pergunta curta, ou vazio"},
            "explicacao": {"type": "string"},
            "propostas": {
                "type": "array", "maxItems": MAX_PROPOSALS,
                "items": {
                    "type": "object",
                    "properties": {
                        "grupo": {"type": "string", "enum": group_ids},
                        "efeito": {"type": "string", "enum": sorted(OPPOSITE)},
                        "passos": {"type": "integer", "minimum": 1, "maximum": MAX_STEPS},
                        "porque": {"type": "string"},
                    },
                    "required": ["grupo", "efeito", "passos", "porque"],
                },
            },
        },
        "required": ["sintoma", "fase", "gravidade", "pergunta", "explicacao", "propostas"],
    }


def build_context(
    text: str, car_name: str, track_label: str, condition_label: str, profile: dict | None,
    symptoms: dict, svm: SvmFile, catalog: Catalog, sems: dict, groups: dict[str, dict],
) -> dict:
    """Só o recorte que importa: nada de arquivo inteiro nem de dados pessoais."""
    from ..engine.diagnosis import _expand

    adjustments = []
    for gid, group in groups.items():
        section, key = _expand(group["param"])[0]
        line = svm.get(section, key)
        if line is None:
            continue
        sem = prove_by_labels(sems.get(key), catalog, section, key)
        adjustments.append({
            "id": gid, "nome": group["name"],
            "valor_atual": (line.label or line.value),
            "o_app_aplica_sozinho": bool(sem and sem.get("increase") and sem["confidence"] in TRUSTED),
        })
    ctx = {
        "relato": text,
        "carro": car_name, "pista": track_label, "condicao": condition_label,
        "sintomas_conhecidos": [{"id": k, "nome": v["name"]} for k, v in symptoms["symptoms"].items()],
        "ajustes": adjustments,
    }
    if profile:
        ctx["perfil_da_pista"] = {
            "carga_aerodinamica": profile["downforce"], "resumo": profile["summary"],
            "exigencias": profile.get("demands", []),
        }
    return ctx


def _clean(
    raw: dict, symptom_ids: list[str], group_ids: list[str], max_proposals: int = MAX_PROPOSALS
) -> AiAdvice:
    """Aceita só o que cabe nas listas fechadas; descarta o resto sem reclamar."""
    sid = raw.get("sintoma")
    sid = sid if sid in symptom_ids else OTHER
    phase = raw.get("fase") if raw.get("fase") in PHASES else "desconhecida"
    sev = raw.get("gravidade") if raw.get("gravidade") in SEVERITIES else "media"
    advice = AiAdvice(
        sid, phase, sev, str(raw.get("pergunta") or "").strip(), str(raw.get("explicacao") or "").strip()
    )
    seen: set[tuple[str, str]] = set()
    for item in raw.get("propostas") or []:
        if not isinstance(item, dict):
            continue
        group, want = item.get("grupo"), item.get("efeito")
        if group not in group_ids or want not in OPPOSITE or (group, want) in seen:
            continue
        try:
            steps = int(item.get("passos", 1))
        except (TypeError, ValueError):
            steps = 1
        seen.add((group, want))
        advice.proposals.append(Proposal(group, want, max(1, min(MAX_STEPS, steps)), str(item.get("porque") or "").strip()))
        if len(advice.proposals) == max_proposals:
            break
    return advice


def ask(
    backend: Backend, text: str, car_name: str, track_label: str, condition_label: str,
    profile: dict | None, symptoms: dict, svm: SvmFile, catalog: Catalog, rules_semantics: dict,
    groups: dict[str, dict] | None = None,
) -> AiAdvice:
    groups = groups if groups is not None else load_groups()
    symptom_ids = list(symptoms["symptoms"])
    context = build_context(
        text, car_name, track_label, condition_label, profile, symptoms, svm, catalog,
        effective_semantics({"semantics": rules_semantics}), groups,
    )
    raw = backend.complete(SYSTEM, context, build_schema(symptom_ids, list(groups)))
    if not isinstance(raw, dict):
        raise AiError("resposta da IA em formato inesperado")
    return _clean(raw, symptom_ids, list(groups))


def to_suggestions(
    proposals: list[Proposal], first_rank: int, symptom_id: str, svm: SvmFile, catalog: Catalog,
    rules_semantics: dict, trust: tuple[str, ...] = TRUSTED, groups: dict[str, dict] | None = None,
) -> list[Suggestion]:
    """Transforma as propostas da IA em sugestões avaliadas pelo mesmo avaliador das regras. Sem rede."""
    groups = groups if groups is not None else load_groups()
    sems = effective_semantics({"semantics": rules_semantics})
    out = []
    for i, p in enumerate(proposals):
        group = groups[p.group]
        remedy = {
            "param": group["param"], "want": p.want,
            "intent": f"{group['name']}: {WANT_PT.get(p.want, p.want)}",
            "why": p.why or "proposta da IA", "source": "IA (não vem das regras do app)",
            "confirm_with": "teste no jogo e analise de novo",
        }
        out.append(evaluate_remedy(remedy, first_rank + i, symptom_id, svm, catalog, sems, trust, p.steps))
    return out


# ---- geração: refinar o setup inicial --------------------------------------------------------
MAX_GEN_PROPOSALS = 5

SYSTEM_GEN = """Você é um engenheiro de corrida de simracing (Le Mans Ultimate) montando o PONTO DE PARTIDA do setup para o piloto, em português do Brasil.
O app já partiu de um setup de referência do carro e aplicou regras de pista e de condição (lista "ja_aplicado"). Seu trabalho é refinar isso conforme o pedido do piloto e o contexto, pela ferramenta.

Regras:
1. Proponha no máximo 5 mudanças, da mais importante para a menos, só se forem realmente úteis. Zero mudanças é uma resposta válida.
2. Cada mudança usa só um "grupo" da lista "ajustes", um "efeito" permitido e de 1 a 3 "passos". Prefira 1 passo.
3. Nunca cite números de índice, nomes de arquivo ou valores que não estejam no contexto. Você não conhece a escala interna do jogo.
4. Não repita nem desfaça o que está em "ja_aplicado".
5. Sem outro pedido, busque um carro seguro, previsível e estável. Considere a pista, a condição, o tipo de carro e a duração da prova, se o piloto disse.
6. "o_app_aplica_sozinho" só informa se o app consegue gravar a mudança sozinho; escolha pelo mérito de engenharia.
7. Em "explicacao", diga em 2 a 4 frases a ideia geral do setup e o que o piloto deve observar no jogo."""


@dataclass
class AiPlan:
    explanation: str
    proposals: list[Proposal] = field(default_factory=list)


def build_gen_schema(group_ids: list[str]) -> dict:
    item = {
        "type": "object",
        "properties": {
            "grupo": {"type": "string", "enum": group_ids},
            "efeito": {"type": "string", "enum": sorted(OPPOSITE)},
            "passos": {"type": "integer", "minimum": 1, "maximum": MAX_STEPS},
            "porque": {"type": "string"},
        },
        "required": ["grupo", "efeito", "passos", "porque"],
    }
    return {
        "type": "object",
        "properties": {
            "explicacao": {"type": "string"},
            "propostas": {"type": "array", "maxItems": MAX_GEN_PROPOSALS, "items": item},
        },
        "required": ["explicacao", "propostas"],
    }


def ask_plan(
    backend: Backend, brief: str, car_name: str, track_label: str, condition_label: str,
    profile: dict | None, already: list[str], svm: SvmFile, catalog: Catalog, rules_semantics: dict,
    groups: dict[str, dict] | None = None,
) -> AiPlan:
    """Pede à IA refinamentos para o setup que o app acabou de montar (``svm`` já com as regras)."""
    groups = groups if groups is not None else load_groups()
    sems = effective_semantics({"semantics": rules_semantics})
    ctx = build_context(
        brief, car_name, track_label, condition_label, profile, {"symptoms": {}}, svm, catalog, sems, groups,
    )
    ctx["pedido"] = ctx.pop("relato") or "sem pedido específico: faça um setup seguro e estável"
    ctx.pop("sintomas_conhecidos", None)
    ctx["ja_aplicado"] = already
    raw = backend.complete(SYSTEM_GEN, ctx, build_gen_schema(list(groups)))
    if not isinstance(raw, dict):
        raise AiError("resposta da IA em formato inesperado")
    cleaned = _clean({"sintoma": OTHER, "propostas": raw.get("propostas"), "explicacao": raw.get("explicacao")},
                     [], list(groups), MAX_GEN_PROPOSALS)
    return AiPlan(cleaned.explanation, cleaned.proposals)
