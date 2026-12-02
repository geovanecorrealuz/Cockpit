"""Cálculos de corrida. Funções puras, sem rede e sem IA: dão sempre a mesma resposta para os mesmos dados."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .state import RaceState, Resource

RESERVE_LAPS = 0.5  # sobra de segurança, em voltas de consumo
MIN_SAMPLES = 2  # voltas limpas mínimas para confiar na média


class NotEnoughData(Exception):
    pass


def _avg(values: list[float], last: int = 5) -> float:
    values = [v for v in values if v and v > 0][-last:]
    if len(values) < 1:
        raise NotEnoughData("ainda não tenho voltas limpas suficientes")
    return sum(values) / len(values)


def lap_time(state: RaceState) -> float:
    return _avg(state.lap_times_s)


def _pace(state: RaceState) -> float:
    """Ritmo para contar voltas: o seu; nas primeiras voltas, sem nenhuma volta limpa sua, o do líder (estimativa)."""
    if not state.lap_times_s and state.leader_lap_s and state.leader_lap_s > 0:
        return state.leader_lap_s
    return lap_time(state)


def _leader_finish(state: RaceState, my_to_line: float, my_lap: float) -> float:
    """Instante (segundos a partir de agora) em que o líder recebe a bandeirada.

    Quando o tempo acaba, o líder termina na primeira passagem dele pela linha depois disso, e cada
    carro termina na primeira passagem dele depois do líder. Sem dados do líder, usa o próprio carro.
    """
    if state.leader_finished:
        return 0.0
    left = state.time_left_s or 0.0
    lt, lap = state.leader_time_to_line_s, state.leader_lap_s
    if lt is None or not lap or lap <= 0:
        lt, lap = my_to_line, my_lap
    if left <= lt:
        return lt
    return lt + math.ceil((left - lt) / lap) * lap


def _laps_until(finish: float, to_line: float, lap: float) -> int:
    """Quantas passagens pela linha o carro faz até a primeira que acontece depois de ``finish``."""
    if finish <= to_line:
        return 1
    return math.ceil((finish - to_line) / lap) + 1


def laps_remaining(state: RaceState) -> int:
    """Voltas que ainda faltam para a bandeirada.

    Prova por tempo: quando o tempo acaba, ela só termina na próxima passagem pela linha. Então
    contam-se as passagens até a primeira que acontece depois do fim do tempo. Prova por voltas:
    max_laps menos as completas. Se o jogo informar os dois, vale o que acabar primeiro.
    O líder pode terminar depois do tempo acabar; você só termina quando cruzar a linha depois dele,
    então estar uma volta atrás ou cruzar a linha antes do líder pode somar uma volta. É uma estimativa:
    o ritmo do líder muda (box, amarela).
    """
    options: list[int] = []
    if state.max_laps:
        options.append(max(1, state.max_laps - state.laps_done))
    if state.time_left_s is not None:
        try:
            lap = _pace(state)
        except NotEnoughData:
            if not options:  # só a prova por tempo precisa do ritmo; por voltas basta max_laps
                raise
        else:
            to_line = state.time_to_line_s if state.time_to_line_s is not None else lap
            options.append(_laps_until(_leader_finish(state, to_line, lap), to_line, lap))
    if not options:
        raise NotEnoughData("não sei quanto tempo ou quantas voltas faltam na prova")
    return min(options)


def laps_of_work(state: RaceState) -> float:
    """Voltas que ainda faltam em consumo: ``laps_remaining`` menos a parte da volta atual que já foi feita
    (o combustível/energia que você tem agora já descontou essa parte)."""
    laps = float(laps_remaining(state))
    if state.time_to_line_s is None or not state.lap_times_s:
        return laps
    done = 1.0 - state.time_to_line_s / lap_time(state)
    return laps - min(1.0, max(0.0, done))


@dataclass
class Refuel:
    resource: str
    unit: str
    laps: int
    per_lap: float
    needed: float
    now: float
    to_add: float
    stops_needed: int  # paradas extras se não couber num tanque
    capacity: float | None


def plan_refuel(state: RaceState, res: Resource | None = None, reserve_laps: float = RESERVE_LAPS) -> Refuel:
    res = res or state.fuel
    if res is None:
        raise NotEnoughData("não tenho a leitura de combustível")
    if len([v for v in res.per_lap if v > 0]) < MIN_SAMPLES:
        raise NotEnoughData("preciso de pelo menos duas voltas limpas para medir o consumo")
    per_lap = _avg(res.per_lap)
    laps = laps_remaining(state)
    needed = per_lap * (laps_of_work(state) + reserve_laps)
    to_add = max(0.0, needed - res.now)
    stops = 0
    if res.capacity and to_add > 0:
        room = res.capacity - res.now
        if to_add > room:
            stops = math.ceil((to_add - room) / res.capacity)
    return Refuel(res.name, res.unit, laps, per_lap, needed, res.now, to_add, stops, res.capacity)


def laps_of_resource(res: Resource) -> float:
    """Quantas voltas ainda dá para fazer com o que há no tanque."""
    per_lap = _avg(res.per_lap)
    return res.now / per_lap
