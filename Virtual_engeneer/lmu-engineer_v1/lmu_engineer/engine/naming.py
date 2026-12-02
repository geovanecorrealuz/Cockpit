"""Padrão de nome dos arquivos gravados, editável pelo usuário."""
from __future__ import annotations

import re
import string
from pathlib import Path

from ..core.config import DEFAULT_TEMPLATE  # noqa: F401  (reexportado)

VARIABLES = ("carro", "pista", "condicao", "sessao", "data", "versao")
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
MAX_STEM = 120


class TemplateError(ValueError):
    pass


def check_template(template: str) -> None:
    names = {name for _, name, _, _ in string.Formatter().parse(template) if name}
    unknown = names - set(VARIABLES)
    if unknown:
        raise TemplateError(
            f"variável desconhecida no padrão de nome: {', '.join(sorted(unknown))}. "
            f"Disponíveis: {', '.join(VARIABLES)}"
        )
    if "sessao" not in names:
        # Sem {sessao} o par corrida/qualy teria o mesmo nome.
        raise TemplateError("o padrão de nome precisa conter {sessao}")


def sanitize(name: str) -> str:
    name = _INVALID.sub("_", name).strip(" .")
    return name[:MAX_STEM].rstrip(" .") or "setup"


def render(template: str, values: dict[str, str]) -> str:
    check_template(template)
    return sanitize(template.format(**values))


def unique_path(folder: Path, stem: str, ext: str = ".svm") -> Path:
    """Nunca sobrescreve: se já existe, acrescenta _v2, _v3..."""
    path = folder / f"{stem}{ext}"
    n = 2
    while path.exists():
        path = folder / f"{stem}_v{n}{ext}"
        n += 1
    return path
