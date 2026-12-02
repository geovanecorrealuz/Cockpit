"""Marcações de pontos durante a corrida ("Clair, marque") e o mapa de curvas por pista.

Cada marcação guarda a volta e a distância percorrida na volta. O jogo NÃO informa o número da curva; por isso o app
mantém um mapa por pista (``curvas.json``) que o próprio piloto ensina ("Clair, esta é a curva 5" no meio da curva).
Sem o mapa a marcação ainda vale: a Clair diz a volta e a distância depois da linha.
As marcações vivem só na memória e zeram em outra sessão ou ao sair do jogo (``Tracker.reset``).
"""
from __future__ import annotations

import json
from pathlib import Path

TOL_M = 120.0  # uma marcação a até 120 m do ápice aprendido conta como "aquela curva"


class Marks:
    """Lista da sessão (em memória). Cada marcação também vai para ``marcacoes.json`` e ``marcacoes.txt``: o arquivo
    NÃO é apagado quando a sessão zera, só é reescrito na próxima marcação. Assim dá para consultar a lista depois
    que a corrida acaba, mesmo que o jogo já tenha mudado de sessão."""

    def __init__(self, path: Path | None = None) -> None:
        self.events: list[dict] = []
        self.path = Path(path) if path else None

    def reset(self) -> None:
        self.events = []

    def save(self, corner_of=None) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.events, ensure_ascii=False), encoding="utf-8")
            lines = ["Evento;Curva;Volta;Distancia_m;Pista"]
            for e in self.events:
                corner = corner_of(e) if corner_of else None
                lines.append(f"{e['n']};{corner or '?'};{e['volta']};{int(e['dist_m'])};{e.get('pista', '')}")
            self.path.with_suffix(".txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass  # a lista é um extra: não pode atrapalhar a corrida

    def previous(self) -> list[dict]:
        """Lista salva da sessão anterior (vazia se não houver arquivo)."""
        if not self.path or not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return [e for e in raw if isinstance(e, dict) and {"n", "volta", "dist_m"} <= set(e)]
        except (OSError, ValueError, TypeError):
            return []

    def add(self, lap: int, dist_m: float, track: str = "", track_len: float | None = None) -> dict:
        ev = {"n": len(self.events) + 1, "volta": lap, "dist_m": round(dist_m, 1), "pista": track, "len": track_len}
        self.events.append(ev)
        return ev

    def get(self, n: int) -> dict | None:
        return self.events[n - 1] if 1 <= n <= len(self.events) else None

    def __len__(self) -> int:
        return len(self.events)


class CornerMap:
    """pista -> {número da curva -> distâncias (m) em que o piloto disse 'esta é a curva N'}."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else None
        self.data: dict[str, dict[str, list[float]]] = {}
        if self.path and self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.data = {str(t): {str(k): [float(x) for x in v] for k, v in c.items()}
                                 for t, c in raw.items() if isinstance(c, dict)}
            except (OSError, ValueError, TypeError, AttributeError):
                self.data = {}

    def learn(self, track: str, number: int, dist_m: float) -> None:
        self.data.setdefault(track, {}).setdefault(str(number), []).append(round(dist_m, 1))
        self.data[track][str(number)] = self.data[track][str(number)][-5:]  # só as 5 últimas amostras
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass  # o mapa é um extra: não pode atrapalhar a corrida

    def known(self, track: str) -> int:
        return len(self.data.get(track, {}))

    def corner_at(self, track: str, dist_m: float, track_len: float | None = None) -> int | None:
        best, best_d = None, TOL_M
        for num, samples in self.data.get(track, {}).items():
            if not samples:
                continue
            apex = sum(samples) / len(samples)
            d = abs(dist_m - apex)
            if track_len and track_len > 0:
                d = min(d, track_len - d)  # a volta é circular: 5 m antes da linha está perto de 5 m depois
            if d <= best_d:
                best, best_d = int(num), d
        return best
