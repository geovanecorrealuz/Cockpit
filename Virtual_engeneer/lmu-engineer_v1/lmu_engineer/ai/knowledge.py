"""Manual de engenharia da Clair: textos em ``knowledge/*.md`` que o app entrega à IA conforme a pergunta.

Em vez de a IA "adivinhar" engenharia de corrida, ela recebe só o trecho relevante: o tema dos dados pedidos e os
temas cujas palavras-chave aparecem na pergunta. Os textos são editáveis (Bloco de Notas): é só salvar o arquivo.
A primeira linha de cada arquivo é "palavras: a, b, c" (palavras-chave; "sempre" = vai em toda chamada).
"""
from __future__ import annotations

from pathlib import Path

from ..core.catalog import ROOT
from ..race.clair import _norm

MAX_CHARS = 5000  # limite do manual por chamada (a IA lê tudo, então precisa ser enxuto)
DEFAULT_DIR = ROOT / "knowledge"
# grupos de dados -> tema do manual (nome do arquivo)
GROUP_TOPIC = {"pneus": "pneus", "desgaste": "desgaste", "freios": "freios", "combustivel": "combustivel_energia",
               "energia": "combustivel_energia", "ritmo": "ritmo", "posicao": "estrategia", "tempo": "estrategia",
               "clima": "clima"}


def load(folder: Path | None = None) -> dict[str, tuple[list[str], str]]:
    """nome -> (palavras-chave normalizadas, texto). Arquivos ilegíveis são ignorados."""
    out: dict[str, tuple[list[str], str]] = {}
    for path in sorted(Path(folder or DEFAULT_DIR).glob("*.md")):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        keys: list[str] = []
        if lines and lines[0].lower().startswith("palavras:"):
            keys = [_norm(k) for k in lines[0].split(":", 1)[1].split(",") if k.strip()]
            lines = lines[1:]
        out[path.stem] = (keys, "\n".join(lines).strip())
    return out


def select(groups: list[str] | tuple[str, ...] = (), question: str = "", folder: Path | None = None) -> str:
    """Trechos do manual para esta chamada: base + temas dos grupos pedidos + temas das palavras da pergunta."""
    topics = load(folder)
    q = _norm(question)
    wanted = ["base"] if "base" in topics else []
    for g in groups:
        name = GROUP_TOPIC.get(g)
        if name in topics and name not in wanted:
            wanted.append(name)
    for name, (keys, _text) in topics.items():
        if name not in wanted and any(k and k != "sempre" and k in q for k in keys):
            wanted.append(name)
    for name, (keys, _text) in topics.items():  # "sempre" fora da base
        if name not in wanted and "sempre" in keys:
            wanted.append(name)
    text = "\n\n".join(topics[n][1] for n in wanted)
    return text[:MAX_CHARS]
