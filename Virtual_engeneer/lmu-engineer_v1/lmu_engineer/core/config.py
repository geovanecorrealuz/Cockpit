"""Configuração do usuário: pasta de setups do LMU e padrão de nome.

O usuário informa só a pasta de setups do jogo (a que contém uma subpasta por pista). A subpasta
de cada pista o app descobre sozinho (``engine/tracks.py``). ``track_folders`` é um ajuste manual
opcional, para o caso raro de o app errar o nome de uma subpasta.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import ROOT

DEFAULT_TEMPLATE = "{carro}_{pista}_{condicao}_{sessao}_claude"


class ConfigError(Exception):
    pass


def data_dir() -> Path:
    """Onde ficam a config e o log de erros.

    No Windows é %APPDATA%\\EngenheiroSetupLMU, assim atualizar o app (trocar a pasta) não
    apaga a configuração. Nos outros sistemas, a própria pasta do app.
    """
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home()) / "EngenheiroSetupLMU"
    return ROOT


def config_path() -> Path:
    override = os.environ.get("LMU_ENGINEER_CONFIG")
    return Path(override) if override else data_dir() / "config.json"


@dataclass
class Config:
    name_template: str = DEFAULT_TEMPLATE
    lmu_settings_dir: str | None = None
    track_folders: dict[str, str] = field(default_factory=dict)
    # Sentido de índice confirmado pelo usuário no jogo: {"RearBrakeSetting": "more_rear_bias"}
    semantics_overrides: dict[str, str] = field(default_factory=dict)
    # IA opcional (ver ai/). A chave também pode vir da variável de ambiente ANTHROPIC_API_KEY.
    # ai_api_key / ai_model = Anthropic; ai_gemini_* = Gemini. ai_provider escolhe qual está em uso.
    ai_api_key: str | None = None
    ai_model: str | None = None
    ai_provider: str = "gemini"
    ai_gemini_key: str | None = None
    ai_gemini_model: str | None = None
    # Voz da Clair: botão do volante (aperte e segure para falar)
    voice_enabled: bool = False
    voice_joy_id: int = 0
    voice_button: int | None = None
    voice_tts: str = ""  # nome da voz do Windows para a Clair falar (vazio = a primeira em português)

    def ai_key(self) -> str | None:
        if self.ai_provider == "anthropic":
            return (self.ai_api_key or os.environ.get("ANTHROPIC_API_KEY") or "").strip() or None
        env = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        return (self.ai_gemini_key or env or "").strip() or None

    def ai_model_name(self) -> str | None:
        return (self.ai_model if self.ai_provider == "anthropic" else self.ai_gemini_model) or None

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or config_path()
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            name_template=data.get("name_template") or DEFAULT_TEMPLATE,
            lmu_settings_dir=data.get("lmu_settings_dir") or None,
            track_folders=dict(data.get("track_folders") or {}),
            semantics_overrides=dict(data.get("semantics_overrides") or {}),
            ai_api_key=data.get("ai_api_key") or None,
            ai_model=data.get("ai_model") or None,
            ai_provider=data.get("ai_provider") if data.get("ai_provider") in ("gemini", "anthropic") else "gemini",
            ai_gemini_key=data.get("ai_gemini_key") or None,
            ai_gemini_model=data.get("ai_gemini_model") or None,
            voice_enabled=bool(data.get("voice_enabled", False)),
            voice_joy_id=int(data.get("voice_joy_id") or 0),
            voice_button=data.get("voice_button") if isinstance(data.get("voice_button"), int) else None,
            voice_tts=data.get("voice_tts") if isinstance(data.get("voice_tts"), str) else "",
        )

    def save(self, path: Path | None = None) -> None:
        path = path or config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "name_template": self.name_template,
                    "lmu_settings_dir": self.lmu_settings_dir,
                    "track_folders": self.track_folders,
                    "semantics_overrides": self.semantics_overrides,
                    "ai_api_key": self.ai_api_key,
                    "ai_model": self.ai_model,
                    "ai_provider": self.ai_provider,
                    "ai_gemini_key": self.ai_gemini_key,
                    "ai_gemini_model": self.ai_gemini_model,
                    "voice_enabled": self.voice_enabled,
                    "voice_joy_id": self.voice_joy_id,
                    "voice_button": self.voice_button,
                    "voice_tts": self.voice_tts,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    # ---- pastas -------------------------------------------------------------
    def settings_dir(self) -> Path:
        if not self.lmu_settings_dir:
            raise ConfigError(
                "pasta de setups do LMU não configurada. Use: "
                'python -m lmu_engineer config --settings-dir "<pasta>"'
            )
        folder = Path(self.lmu_settings_dir)
        if not folder.is_dir():
            raise ConfigError(f"a pasta configurada não existe: {folder}")
        return folder

    def subfolders(self) -> list[str]:
        return sorted(p.name for p in self.settings_dir().iterdir() if p.is_dir())

    def track_dir(self, track_id: str, must_exist: bool = True) -> Path:
        """Subpasta de setups da pista, descoberta pelo nome da pista (ver engine/tracks.py).

        Com ``must_exist=False`` devolve o caminho mesmo que a pasta ainda não exista (o LMU só
        cria a pasta de uma pista depois que se salva um setup nela).
        """
        from ..engine.tracks import get_track_any, resolve_folder

        settings = self.settings_dir()
        result = resolve_folder(settings, get_track_any(track_id, settings), self.track_folders.get(track_id))
        if must_exist and not result.exists:
            raise ConfigError(
                f"ainda não existe a pasta dessa pista em {self.settings_dir()} (seria '{result.path.name}')."
            )
        return result.path
