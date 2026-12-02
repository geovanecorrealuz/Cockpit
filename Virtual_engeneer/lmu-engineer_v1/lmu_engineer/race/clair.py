"""Clair: entende a pergunta falada (já em texto) e responde com cálculo, sem IA.

A pergunta é reconhecida por palavras-chave. Se não bater com nada, a Clair diz o que sabe responder
(e aí uma camada de IA, se existir, pode tentar). Toda resposta é uma frase curta, boa para falar.
"""
from __future__ import annotations

import math
import re
import unicodedata

from . import calc
from .calc import NotEnoughData
from .state import RaceState, Resource


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


INTENTS: list[tuple[str, list[str]]] = [
    ("radio", ["voce esta ai", "esta ai", "voce ta ai", "clair ta ai", "ta me ouvindo", "ta me escutando", "teste de radio", "radio check", "check de radio", "teste de som",
               "me ouve", "me escuta", "esta me ouvindo", "esta me escutando", "tem alguem ai", "alo clair"]),
    ("abastecer", ["abastec", "quantos litros", "quanto de combustivel", "quanto combustivel preciso", "colocar de combustivel", "completar"]),
    ("autonomia", ["autonomia", "da pra chegar", "combustivel aguenta", "combustivel da", "quantas voltas de combustivel", "quantas voltas com o combustivel", "quantas voltas tenho"]),
    ("voltas", ["quantas voltas faltam", "voltas faltam", "quantas voltas falta", "quantas voltas restam", "falta quantas voltas", "voltas para o fim", "voltas ate o fim"]),
    ("clima", ["previsao", "forecast", "weather", "clima", "vai chover", "chovendo", "esta chovendo", "pista molhada", "pista seca",
               "como esta a chuva", "tem chuva", "tempo la fora", "condicoes da pista"]),
    ("tempo", ["quanto tempo falta", "quanto falta de prova", "tempo restante", "quanto tempo resta"]),
    ("sessao", ["sessao"]),
    ("posicao", ["minha posicao", "qual a minha posicao", "em que posicao", "qual posicao", "em que lugar"]),
    ("gap", ["frente e de tras", "frente e o de tras", "da frente e", "os dois carros", "carros ao lado"]),
    ("gap_tras", ["carro de tras", "carro atras", "o de tras", "quem esta atras", "quanto estou na frente", "diferenca de tras"]),
    ("gap_frente", ["quanto falta para o carro da frente", "carro da frente", "carro a frente", "o da frente", "quem esta na frente",
                    "quanto estou atras", "diferenca da frente"]),
    ("gap", ["diferenca para o", "gap"]),
    ("desgaste", ["desgaste", "desgastando", "gastando o pneu", "gastando os pneus", "vida do pneu"]),
    ("pneus", ["temperatura dos pneus", "temperatura do pneu", "como estao os pneus", "pneus"]),
    ("freios", ["temperatura dos freios", "temperatura do freio", "como estao os freios", "freios"]),
    ("consumo", ["consumo", "quanto estou gastando", "quanto gasta por volta"]),
    ("volta", ["tempo de volta", "ritmo", "media de volta"]),
]

# Palavra solta ("combustível", "pneus"): vale quando é a única palavra que sobra depois de tirar as de enfeite.
NAMES = ("clair", "claire", "clar", "clara", "cler", "clea", "clei")  # como o reconhecimento costuma ouvir o nome

FILLER = {
    *NAMES, "o", "a", "os", "as", "um", "uma", "qual", "quais", "como", "esta", "estao", "meu", "meus", "minha",
    "minhas", "de", "do", "da", "dos", "das", "e", "ai", "me", "fala", "fale", "diz", "diga", "ver", "quero",
    "saber", "informa", "status", "situacao", "pra", "para", "por", "favor", "agora", "so", "ta", "tao",
}
SINGLE: dict[str, str] = {
    "combustivel": "resumo_combustivel", "gasolina": "resumo_combustivel", "tanque": "resumo_combustivel",
    "litros": "resumo_combustivel", "energia": "resumo_energia", "bateria": "resumo_energia",
    "voltas": "voltas", "tempo": "tempo", "posicao": "posicao", "colocacao": "posicao", "sessao": "sessao",
    "pneus": "pneus", "pneu": "pneus", "desgaste": "desgaste", "freios": "freios", "freio": "freios", "consumo": "consumo",
    "alo": "radio", "radio": "radio", "gap": "gap", "clima": "clima", "chuva": "clima", "previsao": "clima", "diferenca": "gap", "distancia": "gap", "ritmo": "volta",
    "abastecer": "abastecer", "abastecimento": "abastecer", "autonomia": "autonomia",
}

HELP = ("Posso responder: quantas voltas faltam, quanto abastecer, se o combustível dá até o fim, "
        "quanto tempo falta, consumo por volta, ritmo, posição, diferença para os carros ao lado, "
        "temperatura dos pneus e dos freios.")


# Frases que o reconhecimento de voz aceita (com acento, como o modelo de voz escreve).
# Quanto mais curta e fechada a lista, melhor o reconhecimento; o que não bater exato é aproximado.
PHRASES: dict[str, list[str]] = {
    "radio": ["você está aí", "teste de rádio", "rádio check", "alô", "está me ouvindo", "me ouve", "tem alguém aí"],
    "resumo_combustivel": ["combustível", "como está o combustível", "como está a gasolina", "como está o tanque"],
    "resumo_energia": ["energia", "como está a energia", "como está a bateria"],
    "voltas": ["voltas", "quantas voltas faltam", "quantas voltas restam", "quantas voltas faltam para o fim",
               "faltam quantas voltas", "voltas até o fim"],
    "abastecer": ["abastecer", "quanto devo abastecer", "quantos litros preciso abastecer", "quanto abastecer",
                  "quanto de combustível preciso", "quanta energia preciso", "quanto preciso abastecer"],
    "autonomia": ["autonomia", "dá pra chegar", "dá pra chegar com o combustível", "o combustível dá",
                  "qual a minha autonomia", "quantas voltas de combustível eu tenho"],
    "tempo": ["tempo", "quanto tempo falta", "quanto tempo resta", "tempo restante"],
    "sessao": ["sessão", "que sessão é essa", "qual a sessão"],
    "posicao": ["posição", "qual a minha posição", "em que posição eu estou", "minha posição"],
    "gap": ["diferença", "diferença para os carros ao lado"],
    "gap_frente": ["diferença para o carro da frente", "quanto falta para o carro da frente", "qual a diferença para o da frente"],
    "gap_tras": ["diferença para o carro de trás", "quanto está o carro de trás", "qual a diferença para o de trás"],
    "clima": ["clima", "previsão do tempo", "vai chover", "está chovendo", "como está a chuva"],
    "pneus": ["pneus", "como estão os pneus", "temperatura dos pneus"],
    "desgaste": ["desgaste", "como está o desgaste", "desgaste dos pneus"],
    "freios": ["freios", "como estão os freios", "temperatura dos freios"],
    "consumo": ["consumo", "qual o meu consumo", "quanto estou gastando", "consumo por volta"],
    "volta": ["ritmo", "qual o meu ritmo", "tempo de volta", "média de volta"],
}


# O que cada intenção faz, em palavras (a IA escolhe por aqui) e uma frase canônica para executá-la.
INTENT_DOCS: dict[str, str] = {
    "radio": "teste de rádio: o piloto quer saber se a Clair está ouvindo (você está aí?, alô, teste de rádio)",
    "resumo_combustivel": "situação geral do combustível: quanto tem, consumo, autonomia e o que abastecer",
    "resumo_energia": "situação geral da energia virtual do hipercarro",
    "voltas": "quantas voltas faltam para o fim da prova",
    "abastecer": "quanto abastecer (combustível ou energia) para chegar ao fim",
    "autonomia": "se o combustível ou a energia dá para chegar ao fim",
    "tempo": "quanto tempo falta de prova",
    "sessao": "que tipo de sessão é esta (corrida, classificação, treino, aquecimento)",
    "posicao": "posição na prova (geral e na classe)",
    "gap": "diferença de tempo para os DOIS carros: o da frente e o de trás",
    "gap_frente": "diferença de tempo SÓ para o carro da FRENTE (quanto falta para alcançá-lo)",
    "gap_tras": "diferença de tempo SÓ para o carro de TRÁS (quanto ele está atrás de mim)",
    "clima": "clima agora: chuva, umidade da pista, temperaturas e a tendência (o jogo não dá previsão); inclui perguntas de previsão do tempo",
    "pneus": "temperatura dos pneus e o que ela indica (quentes, frios, qual eixo força)",
    "desgaste": "desgaste dos pneus: quanto resta e quão rápido gasta",
    "freios": "temperatura dos freios e o equilíbrio entre frente e trás",
    "consumo": "consumo médio por volta",
    "volta": "ritmo médio de volta",
}
CANONICAL: dict[str, str] = {name: group[1] if len(group) > 1 else group[0] for name, group in PHRASES.items()}
CANONICAL.update({"resumo_combustivel": "combustível", "resumo_energia": "energia",
                  "autonomia": "dá pra chegar", "abastecer": "quanto devo abastecer"})
CANONICAL_ENERGY = {"abastecer": "quanta energia preciso abastecer", "autonomia": "dá pra chegar com a energia",
                    "consumo": "qual o meu consumo de energia"}


def answer_intent(intent: str, state: RaceState | None, energy: bool = False, reason: str = "") -> str | None:
    """Executa uma intenção já escolhida (por exemplo pela IA). None se a intenção não existe."""
    if intent not in INTENT_DOCS:
        return None
    text = (CANONICAL_ENERGY.get(intent) if energy else None) or CANONICAL[intent]
    return answer(text, state, reason)


def snapshot(state: RaceState | None) -> dict | None:
    """Resumo compacto e legível da telemetria para a IA analisar (None sem dados). Só números que o app mede."""
    if state is None:
        return None

    def r(x, n=1):
        return None if x is None else round(x, n)

    def res(x):
        return None if x is None else {"agora": r(x.now), "unidade": x.unit, "consumo_por_volta": [r(v, 2) for v in x.per_lap[-5:]],
                                       "capacidade": r(x.capacity)}

    context = {
        "pista": state.track_name or None, "carro": state.car_name or None, "classe": state.car_class or None,
        "sessao": state.session_kind or None, "decorrido_s": r(state.session_elapsed_s, 0),
        "duracao_total_s": r(state.session_total_s, 0), "limite_de_voltas": state.max_laps,
        "chuva_0_a_1": r(state.rain, 2), "umidade_media_da_pista": r(state.wetness_avg, 2), "ceu": state.sky or None,
        "composto_dos_pneus": state.tire_compound or None, "ar_graus": r(state.air_temp_c), "pista_graus": r(state.track_temp_c),
    }
    data = {
        "contexto": {k: v for k, v in context.items() if v is not None},
        "tempo_restante_s": r(state.time_left_s, 0), "voltas_feitas": state.laps_done, "posicao_geral": state.place,
        "posicao_classe": state.class_place, "diferenca_carro_da_frente_s": r(state.gap_ahead_s),
        "diferenca_carro_de_tras_s": r(state.gap_behind_s), "voltas_limpas_s": [r(v, 2) for v in state.lap_times_s[-5:]],
        "paradas_feitas": state.pit_stops_done, "combustivel": res(state.fuel), "energia_virtual": res(state.energy),
        "pneus_graus_FE_FD_TE_TD": [r(v, 0) for v in state.tire_temp_c], "pneu_ideal_graus": r(state.tire_optimal_c, 0),
        "freios_graus_FE_FD_TE_TD": [r(v, 0) for v in state.brake_temp_c],
    }
    return {k: v for k, v in data.items() if v not in (None, [], 0) or k in ("voltas_feitas", "paradas_feitas")}


DATA_GROUPS: dict[str, str] = {
    "pneus": "temperatura e pressão de cada pneu, composto, média frente/trás, diferença esquerda/direita, distância do ideal",
    "desgaste": "desgaste de cada pneu (valor bruto do jogo, quanto mudou no stint, ritmo por volta, estimativa do que resta)",
    "clima": "chuva, umidade da pista, céu, vento, temperaturas, aderência da borracha, hora do dia e TENDÊNCIA recente (subindo/caindo)",
    "freios": "temperatura de cada freio, média frente/trás, diferença esquerda/direita",
    "ritmo": "todos os tempos de volta limpos, melhor, média, tendência (melhorando/piorando)",
    "combustivel": "combustível atual, capacidade, consumo de cada volta, média, voltas de autonomia",
    "energia": "energia virtual atual, consumo por volta, média, voltas de autonomia",
    "posicao": "posição geral e de classe, diferença para o carro da frente e de trás, voltas e paradas",
    "tempo": "tempo restante, tempo até a linha, volta do líder, limite de voltas",
}


def _avg(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _round(x, n=1):
    return None if x is None else round(x, n)


def _four(values: list[float], unit: str, ideal: float | None = None) -> dict | None:
    if len(values) != 4:
        return None
    fl, fr, rl, rr = values
    out = {"FE": _round(fl, 0), "FD": _round(fr, 0), "TE": _round(rl, 0), "TD": _round(rr, 0), "unidade": unit,
           "media_dianteiros": _round((fl + fr) / 2), "media_traseiros": _round((rl + rr) / 2),
           "esquerda_menos_direita_dianteiros": _round(fl - fr), "esquerda_menos_direita_traseiros": _round(rl - rr),
           "traseiros_menos_dianteiros": _round((rl + rr) / 2 - (fl + fr) / 2)}
    if ideal:
        out["ideal"] = _round(ideal, 0)
        out["distancia_do_ideal"] = {k: _round(v - ideal, 0) for k, v in zip(("FE", "FD", "TE", "TD"), values)}
    return out


def _resource(res: Resource | None) -> dict | None:
    if res is None:
        return None
    avg = _avg(res.per_lap)
    return {"agora": _round(res.now), "unidade": res.unit, "capacidade": _round(res.capacity),
            "consumo_por_volta": [_round(v, 2) for v in res.per_lap], "consumo_medio": _round(avg, 2),
            "voltas_de_autonomia": _round(res.now / avg) if avg else None}


def _wear(state: RaceState) -> dict | None:
    """Desgaste: o jogo dá 0..1 sem dizer o sentido, então o app deduz pela variação desde o pneu novo."""
    now, start = state.tire_wear, state.tire_wear_start
    if len(now) != 4 or len(start) != 4:
        return None
    delta = [n - s for n, s in zip(now, start)]
    moved = sum(delta) / 4
    out: dict = {"FE_FD_TE_TD_valor_bruto": [round(v, 3) for v in now], "voltas_no_stint": state.tire_wear_laps,
                 "mudanca_no_stint": [round(v, 3) for v in delta]}
    if state.tire_wear_laps >= 1 and abs(moved) > 0.001:
        out["mudanca_por_volta"] = [round(v / state.tire_wear_laps, 4) for v in delta]
        if moved < 0:  # valor caindo: 1,0 = pneu novo
            out["sentido"] = "valor cai com o uso (1,0 = novo)"
            out["restante_pct_estimado"] = [round(max(0.0, min(1.0, v)) * 100) for v in now]
        else:  # valor subindo: 0,0 = novo
            out["sentido"] = "valor sobe com o uso (0,0 = novo)"
            out["restante_pct_estimado"] = [round(max(0.0, min(1.0, 1 - v)) * 100) for v in now]
        out["observacao"] = "estimativa assume que o pneu estava novo no começo do stint e não é proporcional à aderência"
    else:
        out["sentido"] = "ainda não deu para saber (poucas voltas no stint)"
    return out


def _climate(state: RaceState) -> str:
    """Clima em frases para falar. O jogo não informa previsão: só há o medido e a tendência."""
    if state.rain is None and state.wetness_avg is None:
        raise NotEnoughData("não tenho a leitura do clima")
    parts = []
    if state.sky:
        parts.append(state.sky.capitalize())
    rain = state.rain or 0.0
    parts.append("sem chuva" if rain < 0.02 else "chuva fraca" if rain < 0.2 else "chuva moderada" if rain < 0.5 else "chuva forte")
    wet = state.wetness_avg
    if wet is not None:
        parts.append("pista seca" if wet < 0.05 else "pista úmida" if wet < 0.3 else "pista molhada" if wet < 0.6 else "pista encharcada")
    if state.air_temp_c is not None and state.track_temp_c is not None:
        parts.append(f"ar {state.air_temp_c:.0f}, pista {state.track_temp_c:.0f} graus")
    msg = ", ".join(parts) + "."
    tr, win = state.weather_trend, state.weather_trend_min
    if tr and win:
        if tr.get("chuva", 0) >= 0.1 or tr.get("umidade_da_pista", 0) >= 0.1:
            msg += " Chuva aumentando."
        elif tr.get("chuva", 0) <= -0.1 or tr.get("umidade_da_pista", 0) <= -0.1:
            msg += " Chuva diminuindo."
        else:
            msg += " Estável."
    return msg + " Sem previsão do jogo."


def _weather(state: RaceState) -> dict:
    out = {"chuva_0_a_1": _round(state.rain, 2), "umidade_media_da_pista_0_a_1": _round(state.wetness_avg, 2),
           "umidade_maxima_0_a_1": _round(state.wetness_max, 2), "ceu": state.sky or None, "vento_ms": _round(state.wind_ms),
           "ar_graus": _round(state.air_temp_c), "pista_graus": _round(state.track_temp_c), "aderencia_da_borracha": state.grip_level or None,
           "hora_do_dia_h": _round(state.time_of_day_h)}
    if state.weather_trend:
        out["tendencia"] = {**state.weather_trend, "janela_min": state.weather_trend_min}
    else:
        out["tendencia"] = "ainda sem histórico suficiente (o app só mede a variação desde que foi aberto)"
    out["previsao"] = "o jogo não informa previsão ao app; só dá para usar a tendência medida"
    return {k: v for k, v in out.items() if v is not None}


def detail(state: RaceState | None, groups: list[str]) -> dict:
    """Dados completos (com pré-cálculos) dos grupos pedidos. Grupos desconhecidos são ignorados."""
    if state is None:
        return {}
    out: dict = {}
    for g in dict.fromkeys(groups):
        if g == "pneus":
            out[g] = _four(state.tire_temp_c, "graus C", state.tire_optimal_c)
            if out[g] is not None:
                if state.tire_compound:
                    out[g]["composto"] = state.tire_compound
                press = _four(state.tire_pressure_kpa, "kPa")
                if press:
                    out[g]["pressao_kpa"] = press
        elif g == "desgaste":
            out[g] = _wear(state)
        elif g == "clima":
            out[g] = _weather(state)
        elif g == "freios":
            out[g] = _four(state.brake_temp_c, "graus C")
        elif g == "ritmo":
            laps = state.lap_times_s
            half = len(laps) // 2
            trend = None
            if half >= 1:
                trend = _round(_avg(laps[half:]) - _avg(laps[:half]), 2)  # negativo = melhorando
            out[g] = {"voltas_s": [_round(v, 2) for v in laps], "melhor_s": _round(min(laps), 2) if laps else None,
                      "media_s": _round(_avg(laps), 2), "segunda_metade_menos_primeira_s": trend}
        elif g == "combustivel":
            out[g] = _resource(state.fuel)
        elif g == "energia":
            out[g] = _resource(state.energy)
        elif g == "posicao":
            out[g] = {"geral": state.place, "classe": state.class_place, "diferenca_frente_s": _round(state.gap_ahead_s),
                      "diferenca_tras_s": _round(state.gap_behind_s), "voltas_feitas": state.laps_done,
                      "paradas_feitas": state.pit_stops_done}
        elif g == "tempo":
            out[g] = {"tempo_restante_s": _round(state.time_left_s, 0), "ate_a_linha_s": _round(state.time_to_line_s),
                      "volta_do_lider_s": _round(state.leader_lap_s, 1), "limite_de_voltas": state.max_laps}
    return {k: v for k, v in out.items() if v is not None}


RESET_PHRASES = ["nova corrida", "zerar a sessão", "reiniciar a sessão", "resetar a sessão"]
CONFIRM_PHRASES = ["confirmar", "confirmo", "pode zerar"]


def is_reset(text: str) -> bool:
    """Pedido de zerar a sessão. Fica FORA das intenções da IA de propósito: só o reconhecimento local aciona."""
    t = _norm(text)
    return any(k in t for k in ("nova corrida", "zerar sessao", "zerar a sessao", "reiniciar sessao", "reiniciar a sessao",
                                "resetar sessao", "resetar a sessao"))


_UNITS = ["zero", "um", "dois", "tres", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze", "treze",
          "catorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove"]
_TENS = {"vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50}
_UNIT_WORDS = {w: i for i, w in enumerate(_UNITS)} | {"uma": 1, "duas": 2, "quatorze": 14, "dezasseis": 16, "dezassete": 17}
_PT_DISPLAY = ["zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez", "onze", "doze", "treze",
               "catorze", "quinze", "dezesseis", "dezessete", "dezoito", "dezenove"]


def parse_number(text: str) -> int | None:
    """Primeiro número do texto: dígitos ('15') ou por extenso ('quinze', 'vinte e três')."""
    words = _norm(text).split()
    for i, w in enumerate(words):
        if w.isdigit():
            return int(w)
        if w in _TENS:
            n = _TENS[w]
            if i + 2 < len(words) + 0 and words[i + 1] == "e" and words[i + 2] in _UNIT_WORDS and 0 < _UNIT_WORDS[words[i + 2]] < 10:
                n += _UNIT_WORDS[words[i + 2]]
            return n
        if w in _UNIT_WORDS:
            return _UNIT_WORDS[w]
    return None


def number_words(n: int) -> str:
    """Número por extenso em português (para a gramática do reconhecimento)."""
    if n < 20:
        return _PT_DISPLAY[n]
    tens = {v: k for k, v in _TENS.items()}
    return tens[n // 10 * 10] + (f" e {_PT_DISPLAY[n % 10]}" if n % 10 else "")


MAX_SPOKEN_N = 30
MARK_WORDS = {"agora", "marque", "marca", "marcar", "anote", "anota", "esse", "este", "ponto", "ai", "aqui", *NAMES, "o", "a",
              "por", "favor", "isso"}
MARK_PHRASES = ["agora", "marque", "marque agora", "marque esse ponto", "marque este ponto", "marca aí", "anote"]
EVENT_PHRASES = (["quantos eventos você marcou", "quantos eventos", "lista os eventos", "leia os eventos"]
                 + [f"qual o evento {number_words(i)}" for i in range(1, MAX_SPOKEN_N + 1)]
                 + [f"esta é a curva {number_words(i)}" for i in range(1, MAX_SPOKEN_N + 1)])


def mark_command(text: str) -> tuple | None:
    """Comandos de marcação, tratados localmente (nunca pela IA):
    ('mark',) | ('get', n) | ('count',) | ('list',) | ('learn', n)."""
    t = _norm(text)
    words = t.split()
    if not words:
        return None
    if words and all(w in MARK_WORDS for w in words) and any(w in ("agora", "marque", "marca", "marcar", "anote", "anota", "ponto")
                                                              for w in words):
        return ("mark",)
    has_event = any(w in ("evento", "eventos", "marcacao", "marcacoes", "marcas", "pontos") for w in words)
    if has_event and any(w in ("quantos", "quantas") for w in words):
        return ("count",)
    if has_event and any(w in ("lista", "listar", "leia", "ler", "todos", "todas") for w in words):
        return ("list",)
    if "evento" in words or "marcacao" in words:
        n = parse_number(" ".join(words[words.index("evento" if "evento" in words else "marcacao") + 1:]))
        if n is not None:
            return ("get", n)
    if "curva" in words and any(w in ("esta", "estou", "aqui", "aprender", "aprenda", "ensinar") for w in words):
        n = parse_number(" ".join(words[words.index("curva") + 1:]))
        if n is not None:
            return ("learn", n)
    if has_event:
        return ("list",)  # "qual o evento" sem número (o reconhecimento costuma perder o número): lê a lista
    return None


DATA_PHRASES = ["o que está faltando", "o que você não está lendo", "quais dados você tem", "diagnóstico dos dados", "dados do jogo"]


def is_data_check(text: str) -> bool:
    """Pergunta sobre o que o app está (ou não) lendo do jogo. Local, nunca vai para a IA."""
    t = _norm(text)
    return any(k in t for k in ("o que esta faltando", "nao esta lendo", "nao esta captando", "quais dados", "diagnostico dos dados",
                                "dados do jogo", "o que voce le", "o que voce esta lendo"))


# o que o app tenta ler do jogo: (nome falado, como saber se veio)
COVERAGE = [
    ("tipo de sessão", lambda s: bool(s.session_kind)),
    ("pista e carro", lambda s: bool(s.track_name and s.car_name)),
    ("tempo restante", lambda s: s.time_left_s is not None),
    ("distância na volta", lambda s: s.lap_dist_m is not None),
    ("combustível", lambda s: s.fuel is not None),
    ("consumo por volta", lambda s: bool(s.fuel and s.fuel.per_lap) or bool(s.energy and s.energy.per_lap)),
    ("posição", lambda s: s.place is not None),
    ("diferença para os carros", lambda s: s.gap_ahead_s is not None or s.gap_behind_s is not None),
    ("tempos de volta", lambda s: bool(s.lap_times_s)),
    ("temperatura dos pneus", lambda s: len(s.tire_temp_c) == 4),
    ("temperatura ideal do pneu", lambda s: bool(s.tire_optimal_c)),
    ("temperatura dos freios", lambda s: len(s.brake_temp_c) == 4),
    ("desgaste dos pneus", lambda s: len(s.tire_wear) == 4),
    ("pressão dos pneus", lambda s: len(s.tire_pressure_kpa) == 4),
    ("composto do pneu", lambda s: bool(s.tire_compound)),
    ("chuva", lambda s: s.rain is not None),
    ("umidade da pista", lambda s: s.wetness_avg is not None),
    ("temperatura do ar e da pista", lambda s: s.air_temp_c is not None and s.track_temp_c is not None),
    ("vento", lambda s: s.wind_ms is not None),
]


def coverage(state):
    """(dado, o app está lendo?) para cada item. Sem estado: nada é lido."""
    return [(name, bool(state is not None and ok(state))) for name, ok in COVERAGE]


def missing(state) -> list[str]:
    return [name for name, ok in coverage(state) if not ok]


def answer_data_check(state, reason: str = "") -> str:
    if state is None:
        return f"Sem dados do jogo: {reason or 'o jogo não está aberto'}."
    lost = missing(state)
    if not lost:
        return "Estou lendo tudo."
    shown = ", ".join(lost[:4]) + (f" e mais {len(lost) - 4}" if len(lost) > 4 else "")
    return f"Não estou lendo: {shown}."


REPEAT_PHRASES = ["repete", "repita", "pode repetir", "repete por favor", "de novo", "não ouvi", "o que você disse"]


def is_repeat(text: str) -> bool:
    """Pedido para repetir a última informação. Só o reconhecimento local aciona (não vai para a IA)."""
    t = _norm(text)
    return any(k in t for k in ("repet", "repit", "de novo", "nao ouvi", "o que voce disse", "nao escutei", "fala de novo"))


def is_confirm(text: str) -> bool:
    words = [w for w in _norm(text).split() if w not in NAMES]
    return " ".join(words) in ("confirmar", "confirmo", "confirma", "pode zerar", "sim pode zerar")


def phrases() -> list[str]:
    """Todas as frases para a gramática do reconhecimento de voz (mais 'clair' como prefixo opcional)."""
    base = [p for group in PHRASES.values() for p in group] + RESET_PHRASES + CONFIRM_PHRASES + REPEAT_PHRASES + DATA_PHRASES + MARK_PHRASES + EVENT_PHRASES
    return base + ["clair " + p for p in base]


TIRE_GUARD = ("chuva", "molhad", "slick", "trocar", "troca", "parar", "box", "pressao", "composto", "duro", "macio")
TIRE_ASK = ("por que", "porque", "esquent", "quente", "frio", "temperatura", "como esta", "como anda", "tudo bem")


def detect(text: str) -> str | None:
    t = _norm(text)
    if t in (*NAMES, "alo", *(f"{p} {n}" for p in ("alo", "oi", "ola", "e ai") for n in NAMES)):
        return "radio"
    wants_energy = "energia" in t
    words = t.split()
    if ("tras" in words) != ("frente" in words) and any(k in words for k in ("carro", "diferenca", "gap")) \
            and not any(k in words for k in ("pneu", "pneus", "freio", "freios")):
        return "gap_tras" if "tras" in words else "gap_frente"  # 'qual o carro está trás' (reconhecimento falho)
    # "por que o pneu esquenta?": fala de temperatura do pneu, a menos que seja sobre chuva/troca (aí é com a IA)
    if (("pneu" in t.split() or "freio" in t.split()) and not any(g in t for g in TIRE_GUARD)
            and any(k in t for k in TIRE_ASK)):
        return "freios" if "freio" in t.split() else "pneus"
    about_wheels = any(k in words for k in ("pneu", "pneus", "freio", "freios"))
    if about_wheels and not any(k in words for k in ("combustivel", "energia", "gasolina")) \
            and any(w.startswith("gast") for w in words):
        return "desgaste"  # "está gastando muito pneu"
    for name, keys in INTENTS:
        if about_wheels and name.startswith("gap"):
            continue  # "freio de trás" / "pneu da frente" não são o carro de trás / da frente
        if any(k in t for k in keys):
            return name
    rest = [w for w in t.split() if w not in FILLER]
    if rest and len(set(rest)) == 1 and rest[0] in SINGLE:
        return SINGLE[rest[0]]
    if wants_energy:
        return "abastecer"
    return _closest(t)


def _content(t: str) -> str:
    return " ".join(w for w in t.split() if w not in FILLER)


def _closest(t: str) -> str | None:
    """Última chance: a frase conhecida mais parecida (cobre erro de uma palavra no reconhecimento de voz).

    Compara só as palavras que carregam sentido (sem "qual a minha..."), senão "minha sessão" parecia "minha posição"."""
    import difflib

    mine = _content(t)
    if len(mine) < 5:
        return None
    best, best_score = None, 0.0
    for name, group in PHRASES.items():
        for phrase in group:
            score = difflib.SequenceMatcher(None, mine, _content(_norm(phrase))).ratio()
            if score > best_score:
                best, best_score = name, score
    return best if best_score >= 0.75 else None


def _wants_energy(text: str, state: RaceState) -> bool:
    return "energia" in _norm(text) and state.energy is not None


def _dec(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _num(x: float, unit: str) -> str:
    if unit == "litros":
        return f"{_dec(x)} litros"
    return f"{_dec(x)} por cento" if x < 10 else f"{x:.0f} por cento"


def _up(x: float, unit: str) -> float:
    """Quantidade a abastecer arredondada PARA CIMA (uma casa em litros, inteiro em por cento)."""
    return math.ceil(x * 10 - 1e-9) / 10 if unit == "litros" else float(math.ceil(x - 1e-9))


def _minutes(sec: float) -> str:
    sec = max(0, int(round(sec)))
    m, s = divmod(sec, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h} hora{'s' if h > 1 else ''}" + (f" e {m} minutos" if m else "")
    if m >= 5:
        return f"{m} minutos"  # na corrida os segundos só distraem
    if m:
        return f"{m} minuto{'s' if m > 1 else ''}" + (f" e {s} segundos" if s else "")
    return f"{s} segundos"


def _summary(state: RaceState, res: Resource | None) -> str:
    """Resposta curta para 'combustível' / 'energia': quanto tem, consumo, autonomia e o que falta."""
    if res is None:
        raise NotEnoughData("não tenho essa leitura neste carro")
    name = res.name.capitalize()
    parts = [f"{name}: {_num(res.now, res.unit)}"]
    if len([v for v in res.per_lap if v > 0]) < calc.MIN_SAMPLES:
        return parts[0] + ". Consumo ainda não medido."
    parts.append(f"{_num(calc._avg(res.per_lap), res.unit).replace(' litros', '')} por volta")
    parts.append(f"{_dec(calc.laps_of_resource(res))} voltas")
    text = ", ".join(parts) + "."
    if _free_session(state):
        return text
    try:
        r = calc.plan_refuel(state, res)
    except NotEnoughData:
        return text
    if r.to_add <= 0:
        return text + f" Não precisa abastecer. Faltam {r.laps}."
    return text + f" Faltam {r.laps}: coloque {_num(_up(r.to_add, r.unit), r.unit)}."


def _free_session(state: RaceState) -> bool:
    """Treino, aquecimento ou classificação sem limite de voltas: não existe "fim de prova" para calcular."""
    return state.session_kind in ("treino", "aquecimento", "classificação") and not state.max_laps


def _free_name(state: RaceState) -> str:
    return {"treino": "Treino", "aquecimento": "Aquecimento", "classificação": "Classificação"}[state.session_kind]


def answer_radio(state: RaceState | None, reason: str = "") -> str:
    """Teste de rádio: responde sempre, até com o jogo fechado."""
    if state is not None:
        return "Na escuta. Rádio ok, telemetria ok."
    why = f": {reason}" if reason else ""
    return f"Na escuta. Rádio ok, sem telemetria{why}."


def answer(text: str, state: RaceState | None, reason: str = "") -> str:
    intent = detect(text)
    if intent == "radio":
        return answer_radio(state, reason)
    if state is None:
        return f"Não estou recebendo dados do jogo: {reason or 'o jogo não está aberto'}."
    if intent is None:
        return "Não entendi. " + HELP
    res: Resource | None = state.energy if _wants_energy(text, state) or intent == "resumo_energia" else state.fuel
    try:
        if intent in ("resumo_combustivel", "resumo_energia"):
            return _summary(state, res)
        if intent == "sessao":
            if not state.session_kind:
                raise NotEnoughData("não sei que tipo de sessão é esta")
            return "Estamos na corrida." if state.session_kind == "corrida" else f"Estamos em sessão de {state.session_kind}."
        if intent == "posicao":
            if state.place is None:
                raise NotEnoughData("não sei a sua posição")
            if state.n_classes <= 1 or not state.class_place:
                return f"{state.place}º."  # uma classe só: geral e classe são a mesma coisa
            return f"{state.place}º na geral, {state.class_place}º na classe."
        if intent in ("gap", "gap_frente", "gap_tras"):
            parts = []
            if intent != "gap_tras":
                if state.gap_ahead_s is not None:
                    parts.append(f"Frente {_dec(state.gap_ahead_s)} segundos")
                elif intent == "gap_frente":
                    if state.place == 1:
                        return "Você é o líder: não há carro à sua frente."
                    raise NotEnoughData("não tenho a diferença para o carro da frente")
            if intent != "gap_frente":
                if state.gap_behind_s is not None:
                    parts.append(f"Trás {_dec(state.gap_behind_s)} segundos")
                elif intent == "gap_tras":
                    raise NotEnoughData("não tenho a diferença para o carro de trás")
            if not parts:
                raise NotEnoughData("não tenho a diferença de tempo para os outros carros")
            return parts[0] + (", " + parts[1].lower() if len(parts) > 1 else "") + "."
        if intent == "clima":
            return _climate(state)
        if intent in ("pneus", "freios"):
            temps = state.tire_temp_c if intent == "pneus" else state.brake_temp_c
            if len(temps) != 4:
                raise NotEnoughData("não tenho a leitura de temperatura")
            body = f"dianteiros {temps[0]:.0f} e {temps[1]:.0f}, traseiros {temps[2]:.0f} e {temps[3]:.0f}"
            ideal = f" Ideal {state.tire_optimal_c:.0f}." if intent == "pneus" and state.tire_optimal_c else ""
            from . import diagnosis

            note = diagnosis.tires(state) if intent == "pneus" else diagnosis.brakes(state)
            return f"{'Pneus' if intent == 'pneus' else 'Freios'}: {body}.{ideal}" + (f" {note}" if note else "")
        if intent == "desgaste":
            from . import diagnosis

            text = diagnosis.wear(state)
            if not text:
                raise NotEnoughData("não tenho a leitura de desgaste")
            return text
        if intent == "voltas":
            if _free_session(state):
                return f"{_free_name(state)}: sem limite de voltas."
            n = calc.laps_remaining(state)
            msg = f"Faltam {n} voltas." if n != 1 else "Falta 1 volta."
            return msg
        if intent == "tempo":
            if state.time_left_s is None:
                raise NotEnoughData("não sei quanto tempo falta na prova")
            return f"Faltam {_minutes(state.time_left_s)}."
        if intent == "volta":
            return f"Ritmo médio {_minutes(calc.lap_time(state))}."
        if intent == "consumo":
            if res is None or not res.per_lap:
                raise NotEnoughData("não tenho a leitura de consumo")
            return f"Gasta {_num(calc._avg(res.per_lap), res.unit)} por volta."
        if intent == "autonomia":
            if res is None:
                raise NotEnoughData("não tenho a leitura de combustível")
            have = calc.laps_of_resource(res)
            if _free_session(state):
                return f"{_free_name(state)}, sem fim de prova. Você tem {_dec(have)} voltas de {res.name}."
            left = calc.laps_remaining(state)
            work = calc.laps_of_work(state)
            if have >= work + calc.RESERVE_LAPS:
                return f"Dá. Tem {_dec(have)} voltas, faltam {left}."
            short = work + calc.RESERVE_LAPS - have
            return f"Não dá. Faltam {_dec(short)} voltas de {res.name}."
        if intent == "abastecer":
            if _free_session(state):
                return f"{_free_name(state)}, sem fim de prova para calcular. Você tem {_num(res.now, res.unit)}."
            r = calc.plan_refuel(state, res)
            if r.to_add <= 0:
                return f"Não precisa abastecer. Faltam {r.laps} voltas."
            msg = f"Coloque {_num(_up(r.to_add, r.unit), r.unit)}. Faltam {r.laps} voltas."
            if r.stops_needed:
                msg += f" Não cabe: mais {r.stops_needed} parada{'s' if r.stops_needed > 1 else ''}."
            return msg
    except NotEnoughData as exc:
        return f"Ainda não consigo: {exc}."
    return "Não entendi. " + HELP
