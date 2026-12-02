"""Pistas do LMU e a subpasta de setups de cada uma.

O LMU guarda os setups em ``Settings/<pista>/``. O usuário informa só a pasta ``Settings``; aqui
se descobre qual subpasta é de cada pista: primeiro uma que já exista e combine com o nome da
pista, senão o nome oficial do circuito (a pasta é criada na hora de gravar).
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from ..core.catalog import ROOT


@dataclass(frozen=True)
class Track:
    id: str
    name: str  # usado no nome dos arquivos
    label: str  # mostrado na tela
    folder: str  # nome oficial do circuito
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class FolderResult:
    path: Path
    exists: bool
    how: str  # "existente" | "manual" | "nova"


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def load_tracks(root: Path = ROOT) -> list[Track]:
    data = json.loads((root / "data" / "tracks.json").read_text(encoding="utf-8"))
    return [
        Track(t["id"], t["name"], t["label"], t["folder"], tuple(t["keywords"])) for t in data["tracks"]
    ]


def get_track(track_id: str, root: Path = ROOT) -> Track:
    for t in load_tracks(root):
        if t.id == track_id:
            return t
    raise KeyError(track_id)


def matches(track: Track, folder_name: str) -> bool:
    norm = f" {normalize(folder_name)} "
    return any(f" {normalize(k)} " in norm for k in track.keywords)


def resolve_folder(settings_dir: Path, track: Track, manual: str | None = None) -> FolderResult:
    """Subpasta da pista dentro da pasta de setups do LMU."""
    if manual:
        path = settings_dir / manual
        return FolderResult(path, path.is_dir(), "manual")
    existing = sorted(p.name for p in settings_dir.iterdir() if p.is_dir()) if settings_dir.is_dir() else []
    official = normalize(track.folder)
    for name in existing:
        if normalize(name) == official:
            return FolderResult(settings_dir / name, True, "existente")
    for name in existing:
        if matches(track, name):
            return FolderResult(settings_dir / name, True, "existente")
    return FolderResult(settings_dir / track.folder, False, "nova")


DIR_PREFIX = "dir:"


def folder_tracks(settings_dir: Path | None, known: list[Track] | None = None) -> list[Track]:
    """Pistas descobertas pelas subpastas reais da pasta de setups (as que não são uma pista conhecida).

    O id é ``dir:<nome da pasta>``: assim pistas novas do jogo aparecem sozinhas, sem perfil nem
    efeito de pista (o setup parte da semente do carro).
    """
    if not settings_dir or not Path(settings_dir).is_dir():
        return []
    known = known if known is not None else load_tracks()
    found = []
    for p in sorted(Path(settings_dir).iterdir(), key=lambda q: q.name.lower()):
        if not p.is_dir() or p.name.startswith((".", "_")):
            continue
        if any(matches(t, p.name) or normalize(t.folder) == normalize(p.name) for t in known):
            continue
        name = "".join(w.capitalize() if w.islower() else w for w in normalize(p.name).split()) or p.name
        found.append(Track(DIR_PREFIX + p.name, name, p.name, p.name, (p.name,)))
    return found


def get_track_any(track_id: str, settings_dir: Path | None = None, root: Path = ROOT) -> Track:
    if track_id.startswith(DIR_PREFIX):
        for t in folder_tracks(settings_dir):
            if t.id == track_id:
                return t
        raise KeyError(track_id)
    return get_track(track_id, root)


def load_profiles(root: Path = ROOT) -> dict:
    """Perfis de pista (dicas qualitativas com grau de certeza e fonte). Ver data/track_profiles.json."""
    path = root / "data" / "track_profiles.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("profiles", {})


def profile_lines(track_id: str, root: Path = ROOT) -> list[str]:
    """O perfil da pista como linhas de texto para a tela e o relatório."""
    p = load_profiles(root).get(track_id)
    if not p:
        return []
    mark = {"guia": "guia", "geral": "conhecimento geral, confirme no jogo"}
    lines = [f"Perfil: carga aerodinâmica {p['downforce']}. {p['summary']}"]
    lines += [f"  - {h['text']} ({mark.get(h['confidence'], h['confidence'])})" for h in p.get("hints", [])]
    return lines
