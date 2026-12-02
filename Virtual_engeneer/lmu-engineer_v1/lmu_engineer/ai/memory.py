"""Memória da Clair: aprende quais dados cada tipo de pergunta precisa.

Quando a IA precisou de mais dados para responder uma pergunta, o app guarda "pergunta -> grupos de dados".
Na próxima pergunta parecida, esses dados já vão completos na primeira chamada (uma chamada só, mais rápido).
É um arquivo JSON simples; apagar o arquivo "zera" o aprendizado. Nada aqui altera código.
"""
from __future__ import annotations

import difflib
import json
from pathlib import Path

from ..race.clair import _norm

MAX_ENTRIES = 100
STOP = {"o", "a", "os", "as", "de", "do", "da", "dos", "das", "e", "que", "por", "meu", "minha", "esta", "estao", "esta", "ta",
        "clair", "voce", "um", "uma", "no", "na", "em", "pra", "para", "eu", "com", "se", "como", "porque"}


def _words(text: str) -> set[str]:
    return {w for w in _norm(text).split() if w not in STOP and len(w) > 1}


def similarity(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    jacc = len(wa & wb) / len(wa | wb) if wa and wb else 0.0
    ratio = difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()
    return max(jacc, ratio)


class Memory:
    def __init__(self, path: Path, threshold: float = 0.6) -> None:
        self.path, self.threshold = Path(path), threshold
        self.entries: list[dict] = []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self.entries = [e for e in data if isinstance(e, dict) and isinstance(e.get("pergunta"), str)
                                and isinstance(e.get("grupos"), list)]
        except (OSError, ValueError):
            pass

    def lookup(self, text: str) -> list[str]:
        """Grupos de dados da pergunta mais parecida já aprendida (vazio se nenhuma passa do limite)."""
        best, score = None, self.threshold
        for entry in self.entries:
            s = similarity(text, entry["pergunta"])
            if s >= score:
                best, score = entry, s
        return list(best["grupos"]) if best else []

    def learn(self, text: str, groups: list[str]) -> None:
        text = _norm(text)
        if not text or not groups:
            return
        for entry in self.entries:
            if similarity(text, entry["pergunta"]) >= 0.9:
                entry["grupos"] = sorted(set(entry["grupos"]) | set(groups))
                entry["usos"] = entry.get("usos", 1) + 1
                break
        else:
            self.entries.append({"pergunta": text, "grupos": sorted(set(groups)), "usos": 1})
            self.entries.sort(key=lambda e: e.get("usos", 1), reverse=True)
            del self.entries[MAX_ENTRIES:]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.entries, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass  # aprender é um extra: não pode atrapalhar a corrida
