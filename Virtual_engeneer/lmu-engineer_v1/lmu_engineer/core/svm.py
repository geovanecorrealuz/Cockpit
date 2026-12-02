"""Leitura e gravação de arquivos .svm do Le Mans Ultimate.

O arquivo é texto no formato ``Chave=índice//rótulo``, organizado em seções
(``[GENERAL]``, ``[FRONTLEFT]``...). O leitor guarda cada linha como veio e só
reescreve as linhas que foram alteradas, então ler e gravar sem mudar nada
devolve um arquivo idêntico byte a byte (fim de linha e codificação incluídos).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

_SECTION = re.compile(r"^\[(?P<name>[^\]]+)\]$")
_SETTING = re.compile(r"^(?P<key>[A-Za-z0-9_]+)=(?P<rest>.*)$")


@dataclass
class Line:
    raw: str
    kind: str  # "blank" | "comment" | "section" | "setting"
    section: str = ""
    key: str = ""
    value: str = ""
    label: str | None = None

    def rebuild(self) -> None:
        """Atualiza ``raw`` a partir dos campos (só para linhas de ajuste)."""
        text = f"{self.key}={self.value}"
        if self.label is not None:
            text += f"//{self.label}"
        self.raw = text


def _split_rest(rest: str) -> tuple[str, str | None]:
    # Texto entre aspas (Notes, VehicleClassSetting) fica inteiro como valor.
    if rest.startswith('"'):
        return rest, None
    if "//" in rest:
        value, label = rest.split("//", 1)
        return value, label
    return rest, None


class SvmFile:
    def __init__(self, lines: list[Line], newline: str) -> None:
        self.lines = lines
        self.newline = newline
        self._index: dict[tuple[str, str], Line] = {
            (ln.section, ln.key): ln for ln in lines if ln.kind == "setting"
        }

    # ---- leitura / gravação -------------------------------------------------
    @classmethod
    def parse(cls, data: bytes) -> "SvmFile":
        text = data.decode("utf-8", errors="surrogateescape")
        newline = "\r\n" if "\r\n" in text else "\n"
        lines: list[Line] = []
        section = ""
        for raw in text.split(newline):
            if raw.strip() == "":
                lines.append(Line(raw, "blank", section))
                continue
            if raw.startswith("//"):
                lines.append(Line(raw, "comment", section))
                continue
            m = _SECTION.match(raw)
            if m:
                section = m.group("name")
                lines.append(Line(raw, "section", section))
                continue
            m = _SETTING.match(raw)
            if m:
                value, label = _split_rest(m.group("rest"))
                lines.append(
                    Line(raw, "setting", section, m.group("key"), value, label)
                )
                continue
            # Linha que não conhecemos: guardada como comentário, sem mexer.
            lines.append(Line(raw, "comment", section))
        return cls(lines, newline)

    @classmethod
    def load(cls, path: str | Path) -> "SvmFile":
        return cls.parse(Path(path).read_bytes())

    def to_bytes(self) -> bytes:
        text = self.newline.join(ln.raw for ln in self.lines)
        return text.encode("utf-8", errors="surrogateescape")

    def save(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())

    def copy(self) -> "SvmFile":
        return SvmFile.parse(self.to_bytes())

    # ---- consulta -----------------------------------------------------------
    def settings(self) -> Iterator[Line]:
        return (ln for ln in self.lines if ln.kind == "setting")

    def get(self, section: str, key: str) -> Line | None:
        return self._index.get((section, key))

    def index(self, section: str, key: str) -> int:
        line = self._index[(section, key)]
        return int(line.value)

    @property
    def vehicle_class(self) -> str | None:
        line = self.get("", "VehicleClassSetting")
        return line.value.strip('"') if line else None

    # ---- alteração ----------------------------------------------------------
    def set_index(
        self, section: str, key: str, index: int, label: str | None = None
    ) -> None:
        """Troca o índice de um ajuste que já existe no arquivo.

        ``label`` é o texto depois de ``//``. Sem rótulo conhecido a linha é
        gravada sem ele, em vez de manter um rótulo que já não vale.
        """
        line = self._index[(section, key)]
        line.value = str(int(index))
        line.label = label
        line.rebuild()

    def set_notes(self, text: str) -> None:
        line = self._index[("GENERAL", "Notes")]
        clean = text.replace('"', "'").replace("\r", " ").replace("\n", " ")
        line.value = f'"{clean}"'
        line.label = None
        line.rebuild()
