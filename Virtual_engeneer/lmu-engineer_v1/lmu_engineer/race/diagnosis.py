"""Diagnóstico LOCAL (sem IA) de pneus, freios e desgaste: regras simples sobre os números medidos.

Instantâneo, de graça e sem chance de a IA inventar. Os limites abaixo são critérios gerais de corrida; ajuste aqui se
o carro pedir outra tolerância. Cada função devolve no máximo duas frases curtas para falar no rádio.
"""
from __future__ import annotations

from .state import RaceState

OK_BAND_C = 8.0  # até ±8 °C do ideal: "na faixa"
HOT_C = 10.0  # acima do ideal por mais que isso: quente
COLD_C = 15.0  # abaixo do ideal por mais que isso: frio
AXLE_GAP_C = 8.0  # diferença entre eixos que merece comentário
BRAKE_AXLE_RATIO = 3.0  # frente/trás de freio acima disso: balanço muito à frente
SIDE_NAMES = ("dianteiro esquerdo", "dianteiro direito", "traseiro esquerdo", "traseiro direito")


def _who(idx: list[int]) -> str:
    """Nomes por extenso e sem repetição: 'Todos os pneus', 'Os dianteiros', 'O traseiro esquerdo'..."""
    if len(idx) == 4:
        return "Todos"
    if set(idx) == {0, 1}:
        return "Dianteiros"
    if set(idx) == {2, 3}:
        return "Traseiros"
    names = [SIDE_NAMES[i] for i in idx]
    return (names[0] if len(idx) == 1 else " e ".join(names)).capitalize()


def tires(state: RaceState) -> str:
    temps, ideal = state.tire_temp_c, state.tire_optimal_c
    if len(temps) != 4 or not ideal:
        return ""
    delta = [t - ideal for t in temps]
    front, rear = (delta[0] + delta[1]) / 2, (delta[2] + delta[3]) / 2
    if all(abs(d) <= OK_BAND_C for d in delta):
        return "Todos na faixa."
    parts: list[str] = []
    hot = [i for i, d in enumerate(delta) if d > HOT_C]
    cold = [i for i, d in enumerate(delta) if d < -COLD_C]
    parts: list[str] = []
    if hot:
        parts.append(f"{_who(hot)} {'quente' if len(hot) == 1 else 'quentes'}, até {max(delta):.0f} acima")
    if cold:
        parts.append(f"{_who(cold)} {'frio' if len(cold) == 1 else 'frios'}")
    out = "; ".join(parts) + "." if parts else ""
    if hot:  # o comentário por eixo só faz sentido quando há pneu quente; com pneu frio a frente aquece antes de qualquer jeito
        if rear - front > AXLE_GAP_C:
            out += " Alivie o acelerador na saída."
        elif front - rear > AXLE_GAP_C:
            out += " Entre mais devagar nas curvas."
    elif cold:
        out += " Aqueça com calma."
    if not out:
        out = "Perto do ideal."
    return out.strip()


def brakes(state: RaceState) -> str:
    t = state.brake_temp_c
    if len(t) != 4 or min(t) <= 0:
        return ""
    front, rear = (t[0] + t[1]) / 2, (t[2] + t[3]) / 2
    if rear > front:
        return "Traseiros mais quentes: balanço muito para trás."
    if front / rear > BRAKE_AXLE_RATIO:
        return "Frente muito mais quente: balanço na frente."
    side = abs(t[0] - t[1]) / max(t[0], t[1])
    if side > 0.25:
        return "Lados diferentes: é o traçado da pista."
    return "Equilíbrio normal."


def wear(state: RaceState) -> str:
    from .clair import _wear  # evita importação circular no carregamento

    w = _wear(state)
    if not w:
        return ""
    if "restante_pct_estimado" not in w:
        return "Desgaste ainda indefinido: poucas voltas no stint."
    rest = w["restante_pct_estimado"]
    per = w.get("mudanca_por_volta", [])
    worst = min(range(4), key=lambda i: rest[i])
    msg = f"Restam: dianteiros {rest[0]} e {rest[1]}, traseiros {rest[2]} e {rest[3]} por cento."
    if per and abs(per[worst]) > 0:
        msg += f" Pior: {SIDE_NAMES[worst]}, {f"{abs(per[worst]) * 100:.1f}".replace(".", ",")} por volta."
    return msg
