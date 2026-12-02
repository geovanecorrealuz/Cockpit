"""O que a Clair precisa saber da corrida. A telemetria preenche isto; os cálculos só leem."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Resource:
    """Combustível (litros) ou energia virtual (%, hipercarros): mesmo cálculo, outra unidade."""

    name: str  # "combustível" | "energia virtual"
    unit: str  # "litros" | "por cento"
    now: float  # quantidade atual
    per_lap: list[float] = field(default_factory=list)  # consumo das últimas voltas limpas
    capacity: float | None = None  # tanque / máximo


@dataclass
class RaceState:
    time_left_s: float | None = None  # tempo que falta na prova (sessão por tempo)
    lap_times_s: list[float] = field(default_factory=list)  # últimas voltas limpas (sem box)
    time_to_line_s: float | None = None  # tempo até cruzar a linha de chegada na volta atual
    fuel: Resource | None = None
    energy: Resource | None = None
    pit_loss_s: float = 0.0  # tempo perdido por parada (informado pelo piloto)
    pit_stops_done: int = 0
    # líder geral (a bandeirada é dada a ele): quando cruza a linha e quanto dura a volta dele
    leader_time_to_line_s: float | None = None
    leader_lap_s: float | None = None
    leader_finished: bool = False
    leader_is_other: bool = False  # True quando o líder não sou eu (a conta usa o ritmo dele)
    place: int | None = None  # posição geral
    class_place: int | None = None
    gap_ahead_s: float | None = None  # segundos para o carro da frente (geral)
    gap_behind_s: float | None = None  # segundos que o de trás está de você
    tire_temp_c: list[float] = field(default_factory=list)  # FE, FD, TE, TD
    tire_optimal_c: float | None = None
    brake_temp_c: list[float] = field(default_factory=list)  # FE, FD, TE, TD
    max_laps: int | None = None  # prova limitada por voltas (None = só por tempo)
    laps_done: int = 0  # voltas completas do jogador
    laps_fixed_left: int | None = None  # prova por voltas (se o evento tiver número de voltas)
    # contexto da prova (para a IA saber onde está e com o quê)
    track_name: str = ""
    car_name: str = ""
    car_class: str = ""
    session_kind: str = ""  # "corrida" | "classificação" | "treino" | "aquecimento"
    session_elapsed_s: float | None = None
    session_total_s: float | None = None  # duração total da sessão por tempo (aproximada: fim - 0)
    rain: float | None = None  # intensidade da chuva 0..1
    air_temp_c: float | None = None
    track_temp_c: float | None = None
    # pneus (desgaste/pressão) e clima
    tire_wear: list[float] = field(default_factory=list)  # valor bruto do jogo (0..1), FE FD TE TD
    tire_wear_start: list[float] = field(default_factory=list)  # valor no começo do stint atual
    tire_wear_laps: int = 0  # voltas completas no stint atual
    tire_pressure_kpa: list[float] = field(default_factory=list)
    tire_compound: str = ""
    wetness_avg: float | None = None  # umidade média da pista 0..1
    wetness_max: float | None = None
    sky: str = ""
    wind_ms: float | None = None
    grip_level: str = ""  # borracha na pista: verde..saturada
    time_of_day_h: float | None = None
    weather_trend: dict = field(default_factory=dict)  # variação recente: chuva, umidade, temperatura da pista
    weather_trend_min: float | None = None  # janela (min de sessão) a que a tendência se refere
    n_classes: int = 1  # quantas classes estão na pista (1 = geral e classe são a mesma coisa)
    lap_dist_m: float | None = None  # distância percorrida na volta atual (m)
    track_length_m: float | None = None
