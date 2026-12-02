"""Leitura leve da telemetria do LMU para a Clair.

Usa o mapeamento oficial da memória compartilhada (``lmu_data.py``, o mesmo do Cockpit Pulse).
Feito para gastar quase nada de CPU: consulta ~2 vezes por segundo, só os campos necessários, sem
copiar a memória, e só abre o mapeamento quando o jogo está aberto (não cria nada se ele estiver fechado).
"""
from __future__ import annotations

import sys
import threading
import time
from collections import deque

from .diary import Diary
from .marks import CornerMap, Marks
from .state import RaceState, Resource

MAX_VEHICLES = 104
POLL_S = 0.5  # consulta ao jogo
KEEP_LAPS = 8  # voltas limpas guardadas para a média
MAX_LAPS_SANE = 10_000  # o jogo usa um número enorme quando a prova não é por voltas


def _text(raw) -> str:
    """Texto de um campo char[] do jogo (corta no zero final)."""
    try:
        return bytes(raw).split(b"\0")[0].decode("utf-8", "replace").strip()
    except (TypeError, ValueError):
        return ""


SKY = ["céu limpo", "poucas nuvens", "parcialmente nublado", "bastante nublado", "encoberto", "encoberto com garoa",
       "nublado com chuva fraca", "encoberto com chuva fraca", "encoberto com chuva", "encoberto com chuva forte",
       "encoberto com tempestade"]
GRIP = ["verde (pista sem borracha)", "baixa", "média", "alta", "saturada"]
TREND_MIN_GAP_S = 30.0  # uma amostra de clima a cada 30 s de sessão
TREND_MAX_SAMPLES = 60  # ~30 min de histórico


def _hours(value) -> float | None:
    """Hora do dia em horas. O jogo não documenta a unidade: acima de 24 só pode ser segundos."""
    v = float(value)
    if v <= 0:
        return None
    return v / 3600.0 if v > 24 else v


def _wind(vec) -> float | None:
    try:
        return (float(vec.x) ** 2 + float(vec.y) ** 2 + float(vec.z) ** 2) ** 0.5
    except (AttributeError, TypeError, ValueError):
        return None


def _session_kind(session: int) -> str:
    if session >= 10:
        return "corrida"
    if session == 9:
        return "aquecimento"
    if session >= 5:
        return "classificação"
    return "treino"


class Tracker:
    """Acompanha a corrida: guarda voltas limpas e o consumo por volta. Não conhece o jogo, só recebe ``data``."""

    def __init__(self, diary_path=None, corners_path=None, marks_path=None) -> None:
        self.diary = Diary(diary_path)
        self.marks = Marks(marks_path)
        self.corners = CornerMap(corners_path)
        self.reset(keep_file=True)  # app aberto no meio de uma prova: o arquivo salvo ainda pode valer

    def reset(self, keep_file: bool = False) -> None:
        self.diary.reset()
        self.marks.reset()  # marcações valem só para esta sessão
        if not keep_file:
            self.diary.forget_file()  # sessão nova: o arquivo da anterior não vale mais
        self._restore_tried = False
        self.lap_times: deque[float] = deque(maxlen=KEEP_LAPS)
        self.fuel_per_lap: deque[float] = deque(maxlen=KEEP_LAPS)
        self.energy_per_lap: deque[float] = deque(maxlen=KEEP_LAPS)
        self._lap = None  # número da volta em andamento
        self._fuel_start = None
        self._energy_start = None
        self._dirty = False
        self._wait_time: tuple[float, float] | None = None  # (último tempo visto antes da virada, prazo)
        self._prev_last = 0.0
        self._last_fuel = None
        self._last_et = None
        self._session = None
        self.has_energy = False
        self._ident: tuple[str, str] | None = None
        self._weather: list[tuple[float, float, float, float]] = []
        self._wear_start: list[float] | None = None
        self._wear_stops = 0
        self._wear_lap0 = 0
        self.state: RaceState | None = None  # última leitura válida
        self.reason = "o jogo não está aberto"  # por que não há dados, quando state é None

    # ---- leitura do jogo ---------------------------------------------------
    @staticmethod
    def _player_scoring(scoring, fallback: int):
        veh = scoring.vehScoringInfo
        n = int(scoring.scoringInfo.mNumVehicles)
        n = n if 0 < n <= MAX_VEHICLES else MAX_VEHICLES
        for j in range(n):
            if veh[j].mIsPlayer:
                return veh[j]
        return veh[fallback]

    @staticmethod
    def _leader(scoring):
        """Linha do líder geral (posição 1), ou None."""
        veh = scoring.vehScoringInfo
        n = int(scoring.scoringInfo.mNumVehicles)
        n = n if 0 < n <= MAX_VEHICLES else MAX_VEHICLES
        for j in range(n):
            if veh[j].mPlace == 1:
                return veh[j]
        return None

    @staticmethod
    def _standings(scoring, me):
        """Posição geral e na classe, e as diferenças de tempo para o carro da frente e o de trás."""
        veh = scoring.vehScoringInfo
        n = int(scoring.scoringInfo.mNumVehicles)
        n = n if 0 < n <= MAX_VEHICLES else MAX_VEHICLES
        place = int(me.mPlace)
        if place <= 0:
            return None, None, None, None
        my_class = bytes(me.mVehicleClass)
        class_place, behind = 1, None
        for j in range(n):
            row = veh[j]
            if row is me or row.mIsPlayer:
                continue
            if int(row.mPlace) < place and bytes(row.mVehicleClass) == my_class:
                class_place += 1
            if int(row.mPlace) == place + 1:
                behind = float(row.mTimeBehindNext)  # quanto ele está atrás de quem está à frente dele (eu)
        ahead = float(me.mTimeBehindNext) if place > 1 else None
        return place, class_place, ahead, behind

    @staticmethod
    def _class_count(scoring) -> int:
        n = int(scoring.scoringInfo.mNumVehicles)
        n = n if 0 < n <= MAX_VEHICLES else MAX_VEHICLES
        return max(1, len({bytes(scoring.vehScoringInfo[j].mVehicleClass) for j in range(n)}))

    @staticmethod
    def _lap_pace(row) -> float | None:
        """Ritmo de volta do carro: a última volta se for normal, senão a melhor, senão a estimada."""
        last, best, est = float(row.mLastLapTime), float(row.mBestLapTime), float(row.mEstimatedLapTime)
        if last > 0 and (best <= 0 or last <= best * 1.15):
            return last
        if best > 0:
            return best * 1.01
        return est if est > 0 else None

    def update(self, data) -> RaceState | None:
        """Lê um instante do jogo (``LMUObjectOut``). Devolve o estado da corrida ou None sem dados vivos."""
        telem = data.telemetry
        if not telem.playerHasVehicle or telem.playerVehicleIdx >= MAX_VEHICLES:
            return self._none("você não está num carro (menu ou garagem)")
        car = telem.telemInfo[telem.playerVehicleIdx]
        info = data.scoring.scoringInfo
        if not info.mInRealtime:
            return self._none("o jogo não está em tempo real (garagem ou monitor)")
        me = self._player_scoring(data.scoring, telem.playerVehicleIdx)

        session = int(info.mSession)
        et = float(info.mCurrentET)
        if self._session is not None and (session != self._session or (self._last_et is not None and et < self._last_et - 1)):
            self.reset()  # nova sessão: esquece as voltas da anterior
        track_now, car_now = _text(info.mTrackName), _text(me.mVehicleName)
        if self._ident is not None and self._ident != (track_now, car_now):
            self.reset()  # trocou de pista ou de carro: é outra sessão
        self._ident = (track_now, car_now)
        self._session, self._last_et = session, et

        fuel = float(car.mFuel)
        energy = float(car.mVirtualEnergy) * 100.0
        if energy > 0:
            self.has_energy = True
        phase = int(info.mGamePhase)
        lap = int(car.mLapNumber)

        # volta suja = não serve para média (box, amarela, limitador, reabastecimento)
        bad = bool(me.mInPits or me.mUnderYellow or phase != 5 or car.mSpeedLimiter
                   or (self._last_fuel is not None and fuel > self._last_fuel + 0.05))
        if bad:
            self._dirty = True
        self._last_fuel = fuel

        if self._lap is None:
            self._lap, self._fuel_start, self._energy_start, self._dirty = lap, fuel, energy, True
        elif lap != self._lap:
            if lap == self._lap + 1 and not self._dirty:
                # o tempo da volta vem do scoring, que pode atualizar depois do número da volta:
                # fica pendente até o valor mudar (ou até 3 s)
                self._wait_time = (self._prev_last, et + 3.0)
                used = self._fuel_start - fuel
                if used > 0:
                    self.fuel_per_lap.append(used)
                if self.has_energy and self._energy_start is not None and self._energy_start - energy > 0:
                    self.energy_per_lap.append(self._energy_start - energy)
            # a volta nova já nasce suja se esta leitura (ex.: saída do box) já é suja
            self._lap, self._fuel_start, self._energy_start, self._dirty = lap, fuel, energy, bad

        max_laps = int(info.mMaxLaps)
        lap_based = 0 < max_laps < MAX_LAPS_SANE
        if self._wait_time is not None:
            before, deadline = self._wait_time
            last = float(me.mLastLapTime)
            if last > 0 and last != before:
                self.lap_times.append(last)
                self._wait_time = None
            elif et > deadline:
                self._wait_time = None  # o jogo não atualizou: melhor sem esse tempo do que com o da volta errada
        self._prev_last = float(me.mLastLapTime)

        left: float | None = float(info.mSessionTimeRemaining)
        if left <= 0 and info.mEndET > info.mCurrentET:
            left = float(info.mEndET - info.mCurrentET)
        if left <= 0:
            # tempo zerado: numa prova por voltas é só "sem limite de tempo"; numa prova por tempo,
            # o tempo acabou e falta a volta da bandeirada
            left = None if lap_based or info.mEndET <= 0 else 0.0
        if phase == 8:
            left = 0.0
        lead = self._leader(data.scoring)
        lead_lap = self._lap_pace(lead) if lead is not None else None
        lead_to_line = (max(0.0, lead_lap - float(lead.mTimeIntoLap)) if lead_lap else None)
        place, class_place, ahead, behind = self._standings(data.scoring, me)
        wear = [float(car.mWheels[i].mWear) for i in range(4)]
        pressure = [float(car.mWheels[i].mPressure) for i in range(4)]
        stops = int(me.mNumPitstops)
        if self._wear_start is None or stops != self._wear_stops:
            self._wear_start, self._wear_stops, self._wear_lap0 = wear, stops, lap  # pneu novo (ou 1ª leitura)
        trend, trend_min = self._weather_sample(et, float(info.mRaining), float(info.mAvgPathWetness), float(info.mTrackTemp))
        wheels = car.mWheels
        tires = [sum(wheels[i].mTemperature) / 3.0 - 273.15 for i in range(4)]
        brakes = [float(wheels[i].mBrakeTemp) for i in range(4)]
        capacity = float(car.mFuelCapacity) or None
        self.state = RaceState(
            time_left_s=left,
            lap_times_s=list(self.lap_times),
            time_to_line_s=max(0.0, self._est_lap() - (float(car.mElapsedTime) - float(car.mLapStartET))) if self.lap_times else None,
            fuel=Resource("combustível", "litros", fuel, list(self.fuel_per_lap), capacity),
            energy=Resource("energia virtual", "por cento", energy, list(self.energy_per_lap), 100.0) if self.has_energy else None,
            place=place, class_place=class_place, gap_ahead_s=ahead, gap_behind_s=behind,
            n_classes=self._class_count(data.scoring),
            lap_dist_m=float(me.mLapDist), track_length_m=float(info.mLapDist) or None,
            tire_temp_c=tires, tire_optimal_c=float(wheels[0].mOptimalTemp) or None, brake_temp_c=brakes,
            leader_time_to_line_s=lead_to_line,
            leader_lap_s=lead_lap,
            leader_finished=bool(lead is not None and int(lead.mFinishStatus) == 1),
            leader_is_other=bool(lead is not None and not lead.mIsPlayer),
            pit_stops_done=int(me.mNumPitstops),
            max_laps=max_laps if lap_based else None,
            laps_done=int(me.mTotalLaps),
            track_name=_text(info.mTrackName), car_name=_text(me.mVehicleName), car_class=_text(me.mVehicleClass),
            session_kind=_session_kind(session), session_elapsed_s=et,
            session_total_s=float(info.mEndET) if (not lap_based and info.mEndET > 0) else None,
            rain=float(info.mRaining), air_temp_c=float(info.mAmbientTemp), track_temp_c=float(info.mTrackTemp),
            tire_wear=wear, tire_wear_start=list(self._wear_start), tire_wear_laps=max(0, lap - self._wear_lap0),
            tire_pressure_kpa=pressure,
            tire_compound=" / ".join(dict.fromkeys(t for t in (_text(car.mFrontTireCompoundName), _text(car.mRearTireCompoundName)) if t)),
            wetness_avg=float(info.mAvgPathWetness), wetness_max=float(info.mMaxPathWetness),
            sky=SKY[int(info.mCloudCoverage)] if int(info.mCloudCoverage) < len(SKY) else "",
            wind_ms=_wind(info.mWind), grip_level=GRIP[int(info.mTrackGripLevel)] if int(info.mTrackGripLevel) < len(GRIP) else "",
            time_of_day_h=_hours(info.mTimeOfDay),
            weather_trend=trend, weather_trend_min=trend_min,
        )
        if not self._restore_tried:
            self._restore_tried = True
            self.diary.restore(self.state, et)  # app reaberto no meio da MESMA prova: retoma o diário
        self.diary.observe(self.state, et, bool(me.mUnderYellow))
        self.reason = ""
        return self.state

    def _est_lap(self) -> float:
        return sum(self.lap_times) / len(self.lap_times)

    def _weather_sample(self, et: float, rain: float, wet: float, track_temp: float) -> tuple[dict, float | None]:
        """Guarda uma amostra de clima de tempos em tempos e devolve a variação na janela guardada."""
        hist = self._weather
        if not hist or et - hist[-1][0] >= TREND_MIN_GAP_S or et < hist[-1][0]:
            if hist and et < hist[-1][0]:
                hist.clear()
            hist.append((et, rain, wet, track_temp))
            del hist[:-TREND_MAX_SAMPLES]
        if len(hist) < 3:
            return {}, None
        first, last = hist[0], hist[-1]
        return ({"chuva": round(last[1] - first[1], 2), "umidade_da_pista": round(last[2] - first[2], 2),
                 "temperatura_da_pista_graus": round(last[3] - first[3], 1)}, round((last[0] - first[0]) / 60.0, 1))

    def _none(self, why: str) -> None:
        self.state = None
        self.reason = why
        return None


def game_is_open() -> bool:
    """True se o mapeamento do LMU existe. Não cria nada (abrir pelo nome sem checar criaria um mapeamento vazio)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        k32.OpenFileMappingW.restype = ctypes.c_void_p
        handle = k32.OpenFileMappingW(0x0004, False, "LMU_Data")  # FILE_MAP_READ
        if not handle:
            return False
        k32.CloseHandle(ctypes.c_void_p(handle))
        return True
    except Exception:
        return False


FROZEN_CLOSE_S = 30.0  # relógio do jogo parado por tanto tempo + processo sumiu = o LMU foi fechado


def game_process_running() -> bool | None:
    """True/False se existe um processo do LMU; None se não deu para saber (fora do Windows ou erro)."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class ENTRY(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

        k32 = ctypes.windll.kernel32
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == ctypes.c_void_p(-1).value:
            return None
        try:
            entry = ENTRY()
            entry.dwSize = ctypes.sizeof(ENTRY)
            ok = k32.Process32FirstW(wintypes.HANDLE(snap), ctypes.byref(entry))
            while ok:
                name = entry.szExeFile.lower()
                if "le mans" in name or "lemans" in name or name in ("lmu.exe", "lmu_dx12.exe"):
                    return True
                ok = k32.Process32NextW(wintypes.HANDLE(snap), ctypes.byref(entry))
            return False
        finally:
            k32.CloseHandle(wintypes.HANDLE(snap))
    except Exception:
        return None


class LiveFeed:
    """Thread de segundo plano que alimenta o Tracker a cada POLL_S enquanto o jogo estiver aberto."""

    def __init__(self, tracker: Tracker | None = None, open_game=None, process_running=None, clock=time.monotonic) -> None:
        self.tracker = tracker or Tracker()
        self._open_game = open_game  # injetável nos testes
        self._process_running = process_running or game_process_running
        self._clock = clock
        self._et_seen: float | None = None
        self._frozen_since: float | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._info = None
        self.error = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="clair-telemetria", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _open(self):
        if self._open_game:
            return self._open_game()
        if not game_is_open():
            return None
        from .lmu_data import SimInfo

        return SimInfo()

    def _check_game_closed(self) -> None:
        """O app segura o mapeamento do jogo, então ele continua "existindo" depois que o LMU fecha (dados congelados).
        Relógio parado por 30 s E nenhum processo do LMU = jogo fechado: zera tudo (marcações, diário, voltas)."""
        et = self.tracker._last_et
        now = self._clock()
        if self._et_seen is None or et != self._et_seen:
            self._et_seen, self._frozen_since = et, None
            return
        if self._frozen_since is None:
            self._frozen_since = now
            return
        if now - self._frozen_since >= FROZEN_CLOSE_S and self._process_running() is False:
            self._close_game()

    def _close_game(self) -> None:
        if self._info is not None and hasattr(self._info, "close"):
            try:
                self._info.close()
            except Exception:
                pass
        self._info = None
        self._et_seen = self._frozen_since = None
        self.tracker.reset()  # sair do LMU zera marcações, diário e tendência
        self.tracker._none("o jogo não está aberto")

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                if self._info is None:
                    try:
                        self._info = self._open()
                    except Exception as exc:  # leitura nunca derruba o app
                        self._info, self.error = None, f"{type(exc).__name__}: {exc}"
                if self._info is None:
                    self.tracker._none("o jogo não está aberto")
                    self._stop.wait(5.0)  # jogo fechado: olha de novo só a cada 5 s
                    continue
                try:
                    self.tracker.update(self._info.LMUData)
                    self.error = ""
                except Exception as exc:
                    self.error = f"{type(exc).__name__}: {exc}"
                self._check_game_closed()
                self._stop.wait(POLL_S)
        finally:
            if self._info is not None and hasattr(self._info, "close"):
                try:
                    self._info.close()
                except Exception:
                    pass
                self._info = None
