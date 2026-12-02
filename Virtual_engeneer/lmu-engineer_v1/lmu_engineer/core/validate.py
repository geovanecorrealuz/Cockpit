"""Validação de um .svm contra o catálogo do carro."""
from __future__ import annotations

from dataclasses import dataclass

from .catalog import OTHER_SOURCE, UNKNOWN_KEY, UNOBSERVED, Catalog
from .svm import SvmFile


@dataclass
class Issue:
    level: str  # "error" | "warning"
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.where}: {self.message}"


def validate(svm: SvmFile, catalog: Catalog) -> list[Issue]:
    issues: list[Issue] = []

    if svm.vehicle_class != catalog.vehicle_class:
        issues.append(
            Issue(
                "error",
                "VehicleClassSetting",
                f"o arquivo é de '{svm.vehicle_class}', o catálogo é de "
                f"'{catalog.vehicle_class}'",
            )
        )

    present: set[tuple[str, str]] = set()
    for line in svm.settings():
        if line.section == "":
            continue  # cabeçalho (classe, upgrades)
        where = f"{line.section}.{line.key}"
        present.add((line.section, line.key))
        entry = catalog.entry(line.section, line.key)
        if entry is None:
            issues.append(Issue("error", where, "chave que o catálogo não conhece"))
            continue
        kind = entry["kind"]
        if kind == "text":
            continue
        if kind == "float":
            try:
                float(line.value)
            except ValueError:
                issues.append(Issue("error", where, f"valor não numérico: {line.value}"))
            continue
        try:
            index = int(line.value)
        except ValueError:
            issues.append(Issue("error", where, f"índice não inteiro: {line.value}"))
            continue
        status = catalog.status(line.section, line.key, index)
        if status == OTHER_SOURCE:
            issues.append(
                Issue(
                    "warning",
                    where,
                    f"índice {index} só foi visto em carro relacionado; "
                    "confira no jogo",
                )
            )
        elif status == UNOBSERVED:
            issues.append(
                Issue(
                    "warning",
                    where,
                    f"índice {index} nunca foi visto em nenhum setup do catálogo",
                )
            )
        elif status == UNKNOWN_KEY:  # defensivo; entry já existe aqui
            issues.append(Issue("error", where, "chave desconhecida"))

    for section, key in catalog.keys():
        if (section, key) not in present:
            issues.append(
                Issue("warning", f"{section}.{key}", "ajuste do catálogo ausente no arquivo")
            )
    return issues


def errors(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.level == "error"]
