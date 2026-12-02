"""Diário da corrida: fatos que o APP registra (não a IA) para a Clair manter o contexto de uma prova longa.

A IA não tem memória entre uma pergunta e outra: a cada chamada o app envia um resumo deste diário (eventos, paradas,
melhor volta, últimas perguntas e respostas). Assim ela fica coerente com o que já aconteceu e não inventa o passado.
O diário zera sozinho numa nova sessão (ver ``Tracker``) ou por comando, e é salvo em arquivo para sobreviver a um
fechamento do app no meio da prova.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path

from .state import RaceState

MAX_EVENTS = 60
MAX_QA = 8
SUMMARY_EVENTS = 25
RAIN_ON, RAIN_OFF = 0.05, 0.02
SAVE_EVERY_S = 30.0


def _clock(sec: float | None) -> str:
    if sec is None:
        return "?"
    sec = int(max(0, sec))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


class Diary:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else None
        self.reset()

    def reset(self) -> None:
        self.start: dict = {}
        self.events: deque[dict] = deque(maxlen=MAX_EVENTS)
        self.qa: deque[dict] = deque(maxlen=MAX_QA)
        self.stints: list[dict] = []
        self.best_lap: tuple[float, int] | None = None
        self._stops = 0
        self._stint_lap0 = 0
        self._raining = False
        self._yellow = False
        self._place: int | None = None
        self._laps = -1
        self._compound = ""
        self._last_et = 0.0
        self._last_save = -1e9
        self.restored = False

    # ---- registro -----------------------------------------------------------
    def _event(self, et: float, lap: int, text: str) -> None:
        self.events.append({"t": _clock(et), "volta": lap, "fato": text})

    def observe(self, st: RaceState, et: float, yellow: bool = False) -> None:
        """Chamado a cada leitura da telemetria. Só anota mudanças, então é barato."""
        self._last_et = et
        if not self.start:
            self.start = {"pista": st.track_name, "carro": st.car_name, "classe": st.car_class, "sessao": st.session_kind,
                          "duracao_total": _clock(st.session_total_s) if st.session_total_s else None,
                          "limite_de_voltas": st.max_laps, "inicio_do_registro": _clock(et)}
            self._stint_lap0 = st.laps_done
            self._compound = st.tire_compound
        lap = st.laps_done
        for t in st.lap_times_s:
            if self.best_lap is None or t < self.best_lap[0]:
                self.best_lap = (t, lap)
        if st.pit_stops_done > self._stops:
            self._close_stint(st, lap)
            self._event(et, lap, f"parada no box nº {st.pit_stops_done}; combustível agora {st.fuel.now:.0f} L"
                        if st.fuel else f"parada no box nº {st.pit_stops_done}")
            self._stops, self._stint_lap0 = st.pit_stops_done, lap
        if st.rain is not None:
            if not self._raining and st.rain >= RAIN_ON:
                self._raining = True
                self._event(et, lap, f"começou a chover (intensidade {st.rain:.2f})")
            elif self._raining and st.rain < RAIN_OFF:
                self._raining = False
                self._event(et, lap, "a chuva parou" + (f"; umidade da pista {st.wetness_avg:.2f}" if st.wetness_avg is not None else ""))
        if yellow != self._yellow:
            self._yellow = yellow
            self._event(et, lap, "bandeira amarela" if yellow else "fim da amarela")
        if lap != self._laps:
            if st.place is not None and self._place is not None and st.place != self._place:
                self._event(et, lap, f"posição geral {self._place}º → {st.place}º")
            self._place, self._laps = st.place or self._place, lap
        if st.tire_compound and st.tire_compound != self._compound:
            if self._compound:
                self._event(et, lap, f"composto dos pneus: {self._compound} → {st.tire_compound}")
            self._compound = st.tire_compound
        self.save(et)

    def _close_stint(self, st: RaceState, lap: int) -> None:
        n = max(0, lap - self._stint_lap0)
        laps = st.lap_times_s[-n:] if n else []
        fuel = st.fuel.per_lap[-n:] if (st.fuel and n) else []
        self.stints.append({"stint": len(self.stints) + 1, "voltas": n,
                            "ritmo_medio_s": round(sum(laps) / len(laps), 1) if laps else None,
                            "consumo_medio_l": round(sum(fuel) / len(fuel), 2) if fuel else None,
                            "obs": "médias aproximadas das voltas limpas recentes"})

    def add_qa(self, question: str, answer: str, et: float | None = None) -> None:
        question, answer = (question or "").strip(), (answer or "").strip()
        if question and answer:
            self.qa.append({"t": _clock(et if et is not None else self._last_et), "pergunta": question[:120], "resposta": answer[:220]})

    # ---- o que vai para a IA ------------------------------------------------
    def summary(self) -> dict:
        out: dict = {}
        if self.start:
            out["inicio"] = {k: v for k, v in self.start.items() if v}
        if self.best_lap:
            out["melhor_volta_s"] = round(self.best_lap[0], 2)
        if self.stints:
            out["stints_concluidos"] = self.stints[-6:]
        if self.events:
            out["eventos"] = list(self.events)[-SUMMARY_EVENTS:]
        if self.qa:
            out["ultimas_perguntas_e_respostas"] = list(self.qa)
        if out:
            out["nota"] = "fatos registrados pelo app nesta sessão; o que não está aqui não foi registrado"
        return out

    # ---- arquivo ------------------------------------------------------------
    def save(self, et: float, force: bool = False) -> None:
        if self.path is None or (not force and et - self._last_save < SAVE_EVERY_S and et >= self._last_save):
            return
        self._last_save = et
        data = {"start": self.start, "events": list(self.events), "qa": list(self.qa), "stints": self.stints,
                "best_lap": self.best_lap, "stops": self._stops, "stint_lap0": self._stint_lap0, "last_et": et}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # o diário é um extra: não pode atrapalhar a corrida

    def restore(self, st: RaceState, et: float) -> bool:
        """Retoma o diário salvo se for a MESMA sessão (mesma pista, carro e tipo, e o relógio não voltou)."""
        if self.path is None or not self.path.exists():
            return False
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            s = data["start"]
            same = (s.get("pista", "") == st.track_name and s.get("carro", "") == st.car_name
                    and s.get("sessao", "") == st.session_kind and et >= float(data["last_et"]) - 5)
            if not same:
                return False
            self.start = s
            self.events.extend(data.get("events", []))
            self.qa.extend(data.get("qa", []))
            self.stints = list(data.get("stints", []))
            bl = data.get("best_lap")
            self.best_lap = (float(bl[0]), int(bl[1])) if bl else None
            self._stops, self._stint_lap0 = int(data.get("stops", 0)), int(data.get("stint_lap0", 0))
            self._stops = min(self._stops, st.pit_stops_done)  # o jogo manda: paradas não "desfazem"
            self.restored = True
            return True
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def forget_file(self) -> None:
        if self.path is not None:
            try:
                self.path.unlink()
            except OSError:
                pass
