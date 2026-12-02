"""Voz da Clair: segure um botão do volante, fale, solte; ele responde falando.

Tudo roda no PC, sem internet depois de baixado o modelo de voz. Gasto mínimo: fora do botão não há
gravação nem reconhecimento (só a leitura do botão, ~25 vezes por segundo). Como não dá para olhar a
tela durante a prova, o retorno é por som (bipes e voz) e fica um registro em ``voz.log``.

Os pacotes de áudio (vosk, sounddevice, pyttsx3) são importados só na hora de usar, para o app abrir
mesmo se algum estiver faltando.
"""
from __future__ import annotations

import io
import json
import queue
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Protocol

SAMPLE_RATE = 16000
MIN_AUDIO_S = 0.35  # gravações menores que isso são toque sem querer
MAX_AUDIO_S = 8.0  # limite de uma pergunta (e de memória)
POLL_S = 0.04  # leitura do botão
MODEL_NAME = "vosk-model-small-pt-0.3"
MODEL_URL = f"https://alphacephei.com/vosk/models/{MODEL_NAME}.zip"
JOY_BUTTONS = 32  # a API clássica do Windows enxerga até 32 botões por dispositivo


class VoiceError(Exception):
    pass


def audio_level(pcm: bytes) -> float:
    """Volume (RMS) de 0 a 1 de um áudio PCM 16 bits. ~0 = microfone mudo; fala normal fica perto de 0,02 a 0,2."""
    import array
    import math

    if len(pcm) < 2:
        return 0.0
    samples = array.array("h", pcm[: len(pcm) // 2 * 2])
    return math.sqrt(sum(x * x for x in samples) / len(samples)) / 32768.0


MAX_GAIN = 40.0
TARGET_PEAK = 0.7


def boost(pcm: bytes) -> bytes:
    """Sobe o volume do áudio (pico até 70%). Microfone de headset costuma gravar baixo (~0,005) e o
    reconhecimento erra muito assim. Áudio mudo não é amplificado (viraria só chiado)."""
    import array

    if len(pcm) < 2:
        return pcm
    samples = array.array("h", pcm[: len(pcm) // 2 * 2])
    peak = max(max(samples), -min(samples))
    if peak < 60 or audio_level(pcm) < 0.0008:
        return pcm
    gain = min(MAX_GAIN, TARGET_PEAK * 32767 / peak)
    if gain <= 1.05:
        return pcm
    return array.array("h", (max(-32768, min(32767, int(x * gain))) for x in samples)).tobytes()


def missing_packages() -> list[str]:
    """Pacotes de voz que não estão instalados (a instalação deles é opcional)."""
    import importlib.util

    return [name for name in ("vosk", "sounddevice", "pyttsx3") if importlib.util.find_spec(name) is None]


# ---- botão do volante --------------------------------------------------------------------------
class ButtonSource(Protocol):
    def pressed(self) -> set[int] | None:
        """Botões apertados agora, ou None se o dispositivo não responde."""


class JoystickButtons:
    """Lê os botões de um controle/volante pela API winmm do Windows (sem instalar nada)."""

    def __init__(self, joy_id: int = 0) -> None:
        if sys.platform != "win32":
            raise VoiceError("o botão do volante só funciona no Windows")
        import ctypes
        from ctypes import wintypes

        class JOYINFOEX(ctypes.Structure):
            _fields_ = [(n, wintypes.DWORD) for n in (
                "dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos", "dwVpos",
                "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1", "dwReserved2")]

        self._info = JOYINFOEX()
        self._info.dwSize = ctypes.sizeof(JOYINFOEX)
        self._info.dwFlags = 0x80  # JOY_RETURNBUTTONS
        self._joy_id = joy_id
        self._call = ctypes.windll.winmm.joyGetPosEx
        self._ref = ctypes.byref(self._info)

    def pressed(self) -> set[int] | None:
        if self._call(self._joy_id, self._ref) != 0:  # 0 = JOYERR_NOERROR
            return None
        bits = self._info.dwButtons
        return {b for b in range(JOY_BUTTONS) if bits & (1 << b)}


def learn_any(sources: dict[int, ButtonSource], timeout: float = 10.0, sleep=time.sleep, clock=time.monotonic):
    """Como learn_button, mas olha vários dispositivos (o volante pode não ser o número 0). Devolve (id, botão)."""
    end = clock() + timeout
    start = {i: (src.pressed() or set()) for i, src in sources.items()}
    while clock() < end:
        for i, src in sources.items():
            now = src.pressed()
            if now:
                fresh = now - start[i]
                if fresh:
                    return i, min(fresh)
        sleep(POLL_S)
    return None


def learn_button(source: ButtonSource, timeout: float = 10.0, sleep=time.sleep, clock=time.monotonic) -> int | None:
    """Espera o piloto apertar um botão (que não estava apertado) e devolve o número dele."""
    end = clock() + timeout
    start = source.pressed() or set()
    while clock() < end:
        now = source.pressed()
        if now:
            fresh = now - start
            if fresh:
                return min(fresh)
        sleep(POLL_S)
    return None


# ---- gravação, reconhecimento e fala --------------------------------------------------------------
class Recorder:
    """Grava do microfone enquanto o botão está apertado (abre o áudio só nesse momento)."""

    def __init__(self, device: str | int | None = None) -> None:
        self.device = device
        self._chunks: list[bytes] = []
        self._stream = None

    def start(self) -> None:
        import sounddevice as sd

        self._chunks = []
        self._stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="int16", device=self.device,
            callback=lambda data, frames, t, status: self._chunks.append(bytes(data)),
        )
        self._stream.start()

    def stop(self) -> bytes:
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()
            stream.close()
        audio = b"".join(self._chunks)
        self._chunks = []
        return audio[: int(MAX_AUDIO_S * SAMPLE_RATE) * 2]


MODEL_MARKERS = ("am", "conf", "graph", "ivector")


def find_model_dir(root: Path, depth: int = 2) -> Path | None:
    """Pasta que realmente contém o modelo Vosk (acha mesmo se o zip trouxe uma pasta a mais)."""
    root = Path(root)
    if not root.is_dir():
        return None
    if any((root / m).is_dir() for m in MODEL_MARKERS):
        return root
    if depth > 0:
        for child in sorted(root.iterdir()):
            if child.is_dir():
                found = find_model_dir(child, depth - 1)
                if found:
                    return found
    return None


def describe_dir(root: Path) -> str:
    """O que há dentro da pasta do modelo (para o app dizer o que achou quando não reconhece)."""
    try:
        names = sorted(p.name + ("/" if p.is_dir() else "") for p in Path(root).iterdir())
    except OSError as exc:
        return f"não consegui abrir a pasta ({exc})"
    return ", ".join(names[:12]) if names else "pasta vazia"


class VoskRecognizer:
    """Reconhecimento offline em português. Com ``phrases`` só entende essas frases (bem mais preciso)."""

    def __init__(self, model_dir: Path, phrases: list[str] | None = None) -> None:
        self.model_dir = Path(model_dir)
        self.phrases = phrases
        self._model = None

    def available(self) -> bool:
        return find_model_dir(self.model_dir) is not None

    def _load(self):
        if self._model is None:
            if not self.available():
                raise VoiceError("modelo de voz não instalado (engrenagem > Voz > Baixar modelo)")
            try:
                from vosk import Model, SetLogLevel
            except ImportError as exc:
                raise VoiceError("falta o pacote vosk (rode o INSTALAR.bat de novo)") from exc
            SetLogLevel(-1)
            self._model = Model(str(find_model_dir(self.model_dir)))
        return self._model

    def transcribe(self, pcm: bytes, restricted: bool = True) -> str:
        """``restricted=False`` ignora a lista de frases (usado no diagnóstico para ver o que o modelo ouviu)."""
        from vosk import KaldiRecognizer

        model = self._load()
        grammar = json.dumps(self.phrases + ["[unk]"], ensure_ascii=False) if (self.phrases and restricted) else None
        rec = KaldiRecognizer(model, SAMPLE_RATE, grammar) if grammar else KaldiRecognizer(model, SAMPLE_RATE)
        rec.AcceptWaveform(pcm)
        text = json.loads(rec.FinalResult()).get("text", "")
        return text.replace("[unk]", "").strip()


class Speaker:
    """Fala e apita numa thread própria (a voz do Windows exige sempre a mesma thread)."""

    def __init__(self, on_error: Callable[[str], None] | None = None) -> None:
        self.on_error = on_error
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._engine = None
        self.error = ""
        self.voice_name = ""  # voz que o Windows está usando (para o teste mostrar)
        self.engine_used = ""  # "powershell" ou "pyttsx3"
        self.preferred = ""  # voz escolhida pelo usuário (nome exato da lista do Windows)
        self._proc = None
        self._cut = False
        self._ps_ok = sys.platform == "win32"

    def _ensure(self) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="clair-voz-saida", daemon=True)
                self._thread.start()

    def say(self, text: str, wait: bool = False, timeout: float = 25.0) -> str:
        """Fala. Com ``wait`` espera acabar e devolve o erro (vazio se deu certo): usado no botão de teste."""
        self._ensure()
        done = threading.Event() if wait else None
        self._q.put(("say", text, done))
        if done is None:
            return ""
        if not done.wait(timeout):
            return "a voz do Windows não respondeu a tempo"
        return self.error

    def clear(self) -> None:
        """Descarta o que está na fila e corta a fala em andamento (para o bipe de 'ouvindo' não atrasar)."""
        try:
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                self._cut = True
                proc.terminate()  # corta a fala em andamento
            except Exception:
                pass
        engine = self._engine
        if engine is not None:
            try:
                engine.stop()
            except Exception:
                pass

    def _speak_powershell(self, text: str) -> str:
        """Fala pela voz do Windows (System.Speech) num processo à parte, sem janela. Devolve o erro ou ''."""
        import base64
        import subprocess

        script = (
            "[Console]::InputEncoding=[Text.Encoding]::UTF8;"
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;$n='';"
            "$in=[Console]::In.ReadToEnd();$i=$in.IndexOf([char]10);$pref=$in.Substring(0,$i).Trim();$t=$in.Substring($i+1);"
            "if($pref){try{$s.SelectVoice($pref);$n=$pref}catch{}};"
            "if(-not $n){foreach($v in $s.GetInstalledVoices()){if($v.Enabled -and $v.VoiceInfo.Culture.Name -like 'pt*')"
            "{$s.SelectVoice($v.VoiceInfo.Name);$n=$v.VoiceInfo.Name;break}}};"
            "$s.Volume=100;[Console]::Out.WriteLine($n);$s.Speak($t)"
        )
        encoded = base64.b64encode(script.encode("utf-16-le")).decode()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._cut = False
        try:
            self._proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags,
            )
            out, err = self._proc.communicate(f"{self.preferred.strip()}\n{text}".encode("utf-8"), timeout=40)
        except (OSError, subprocess.SubprocessError) as exc:
            try:
                if self._proc is not None:
                    self._proc.kill()  # não deixa a fala presa para trás
            except Exception:
                pass
            return f"{type(exc).__name__}: {exc}"
        if self._cut:  # cortada de propósito pelo clear(): não é erro
            return ""
        if self._proc.returncode != 0:
            return (err.decode("utf-8", "replace").strip() or f"código {self._proc.returncode}")[:300]
        lines = out.decode("utf-8", "replace").strip().splitlines()
        self.voice_name = lines[0].strip() if lines else ""
        self.engine_used = "powershell"
        return ""

    def beep(self, kind: str = "start") -> None:
        self._ensure()
        self._q.put(("beep", kind, None))

    def _run(self) -> None:
        engine = None
        while True:
            kind, arg, done = self._q.get()
            self.error = ""
            try:
                if kind == "beep":
                    import winsound

                    winsound.Beep({"start": 1000, "stop": 700, "think": 1400}.get(arg, 700), 70)
                else:
                    if self._ps_ok:
                        ps_error = self._speak_powershell(arg)
                        if not ps_error:
                            if done is not None:
                                done.set()
                            continue
                        self._ps_ok = False  # não insiste: cai para o pyttsx3
                        if self.on_error:
                            self.on_error(f"voz pelo PowerShell falhou ({ps_error}); usando pyttsx3")
                    if engine is None:
                        import pyttsx3

                        engine = pyttsx3.init()
                        self.voice_name = self._pick_portuguese(engine)
                        self._engine = engine
                    engine.say(arg)
                    engine.runAndWait()
                    self.engine_used = "pyttsx3"
            except Exception as exc:  # falar não pode derrubar o app
                self.error = f"{type(exc).__name__}: {exc}"
                if self.on_error:
                    try:
                        self.on_error(f"ERRO na saída de som/voz ({kind}): {self.error}")
                    except Exception:
                        pass
            finally:
                if done is not None:
                    done.set()

    @staticmethod
    def _pick_portuguese(engine) -> str:
        """Escolhe uma voz em português; devolve o nome dela ("" se não achou nenhuma)."""
        for voice in engine.getProperty("voices"):
            blob = f"{voice.id} {voice.name}".lower()
            if "pt-br" in blob or "portugu" in blob or "maria" in blob or "daniel" in blob or "pt_br" in blob:
                engine.setProperty("voice", voice.id)
                return str(voice.name)
        return ""


def download_model(dest_dir: Path, progress: Callable[[str], None] | None = None, opener=urllib.request.urlopen) -> Path:
    """Baixa e descompacta o modelo de voz em português (31 MB, uma vez só).

    Descompacta numa pasta temporária e só troca pelo modelo antigo no final, então uma falha no meio
    nunca estraga um modelo que já funcionava.
    """
    import http.client
    import shutil

    dest_dir = Path(dest_dir)
    dest_dir.parent.mkdir(parents=True, exist_ok=True)
    say = progress or (lambda _t: None)
    tmp = dest_dir.parent / (dest_dir.name + ".tmp")
    old = dest_dir.parent / (dest_dir.name + ".old")
    say("Baixando o modelo de voz (31 MB)…")
    try:
        with opener(MODEL_URL, timeout=60) as response:
            data = response.read()
    except (OSError, http.client.HTTPException) as exc:
        raise VoiceError(f"não consegui baixar o modelo (internet?): {exc}") from exc
    say("Instalando…")
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = zf.namelist()
            root = names[0].split("/")[0] if names else ""
            zf.extractall(tmp)
        inner = tmp / root
        if not inner.is_dir() or find_model_dir(inner) is None:
            raise VoiceError("o arquivo baixado não tem o modelo de voz (conteúdo: " + ", ".join(names[:5]) + ")")
        shutil.rmtree(old, ignore_errors=True)
        if dest_dir.exists():
            dest_dir.rename(old)
        try:
            inner.rename(dest_dir)
        except OSError:
            if old.exists() and not dest_dir.exists():
                old.rename(dest_dir)  # volta o modelo antigo
            raise
        shutil.rmtree(old, ignore_errors=True)
    except zipfile.BadZipFile as exc:
        raise VoiceError("o arquivo baixado veio corrompido; tente de novo") from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return dest_dir


def list_voices() -> list[str]:
    """Vozes instaladas no Windows (nome | idioma). Vazio fora do Windows ou se o PowerShell falhar."""
    import base64
    import subprocess

    if sys.platform != "win32":
        return []
    script = ("Add-Type -AssemblyName System.Speech;"
              "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices()|"
              "%{if($_.Enabled){$_.VoiceInfo.Name+'|'+$_.VoiceInfo.Culture.Name}}")
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
             base64.b64encode(script.encode("utf-16-le")).decode()],
            capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in done.stdout.decode("utf-8", "replace").splitlines() if "|" in line]


# ---- diagnóstico: testa cada peça e diz onde quebra ------------------------------------------------
def diagnose(
    model_dir: Path, phrases: list[str], joy_id: int, button: int | None, seconds: float = 4.0,
    progress: Callable[[str], None] | None = None, recorder=None, recognizer=None, buttons_factory=None,
    sleep=time.sleep, beep: Callable[[str], None] | None = None,
) -> list[str]:
    """Roda uma checagem de ponta a ponta. Cada linha começa com OK / FALHA / AVISO. Nunca levanta erro."""
    say = progress or (lambda _t: None)
    out: list[str] = []

    def add(level: str, text: str) -> None:
        out.append(f"{level}: {text}")

    try:
        import importlib.metadata as md

        for pkg in ("vosk", "sounddevice", "pyttsx3"):
            try:
                add("OK", f"pacote {pkg} {md.version(pkg)}")
            except md.PackageNotFoundError:
                add("FALHA", f"pacote {pkg} NÃO instalado (rode o INSTALAR.bat com internet)")
    except Exception as exc:
        add("AVISO", f"não consegui listar pacotes: {exc}")

    # volante e botão
    try:
        make = buttons_factory or JoystickButtons
        found = []
        for joy in range(16):
            src = make(joy)
            now = src.pressed()
            if now is not None:
                found.append((joy, sorted(b + 1 for b in now)))
        if not found:
            add("FALHA", "nenhum volante/controle encontrado pelo Windows")
        for joy, pressed in found:
            add("OK", f"dispositivo {joy + 1} responde (botões apertados agora: {pressed or 'nenhum'})")
        if button is None:
            add("FALHA", "nenhum botão aprendido (use '2. Aprender botão do volante')")
        elif not any(j == joy_id for j, _ in found):
            add("FALHA", f"o dispositivo salvo ({joy_id + 1}) não responde; aprenda o botão de novo")
        else:
            add("OK", f"botão salvo: {button + 1} do dispositivo {joy_id + 1}")
    except VoiceError as exc:
        add("FALHA", str(exc))
    except Exception as exc:
        add("FALHA", f"erro lendo o volante: {type(exc).__name__}: {exc}")

    # microfone
    try:
        import sounddevice as sd

        default_in = sd.default.device[0]
        devices = sd.query_devices()
        inputs = [d["name"] for d in devices if d.get("max_input_channels", 0) > 0]
        if not inputs:
            add("FALHA", "o Windows não lista nenhum microfone")
        else:
            name = devices[default_in]["name"] if isinstance(default_in, int) and default_in >= 0 else "(nenhum padrão)"
            add("OK", f"microfone padrão: {name}; {len(inputs)} entrada(s) de áudio no total")
    except Exception as exc:
        add("FALHA", f"erro listando microfones: {type(exc).__name__}: {exc}")

    # modelo
    rec = recognizer or VoskRecognizer(model_dir, phrases)
    try:
        if not rec.available():
            add("FALHA", "modelo de voz não encontrado: " + (describe_dir(model_dir) if Path(model_dir).is_dir() else "pasta não existe"))
        else:
            add("OK", f"modelo de voz em {find_model_dir(model_dir) or model_dir}")
    except Exception as exc:
        add("FALHA", f"erro conferindo o modelo: {exc}")

    # gravação + reconhecimento de verdade
    try:
        recorder = recorder or Recorder()
        say(f"FALE AGORA por {seconds:.0f} segundos: \"quantas voltas faltam\"…")
        if beep:
            beep("start")  # quem está de fone e sem tela ouve quando pode falar
        recorder.start()
        sleep(seconds)
        pcm = recorder.stop()
        if beep:
            beep("stop")
        level = audio_level(pcm)
        add("OK" if level >= 0.0008 else "FALHA",
            f"gravei {len(pcm) / (SAMPLE_RATE * 2):.1f}s, volume {level:.3f}"
            + ("" if level >= 0.0008 else " (MUDO: microfone errado, mudo no Windows ou sem permissão de microfone)"))
        if level >= 0.0008:
            pcm = boost(pcm)
            add("OK", f"volume depois do ganho automático: {audio_level(pcm):.3f}")
            for label, restricted in (("com a lista de frases", True), ("sem lista (livre)", False)):
                try:
                    text = rec.transcribe(pcm, restricted=restricted)
                    add("OK" if text else "AVISO", f"reconheci {label}: {text!r}")
                except TypeError:
                    text = rec.transcribe(pcm)
                    add("OK" if text else "AVISO", f"reconheci: {text!r}")
                    break
    except Exception as exc:
        add("FALHA", f"erro na gravação/reconhecimento: {type(exc).__name__}: {exc}")
    return out


# ---- o laço: botão -> gravar -> entender -> responder ------------------------------------------------
class VoiceLoop:
    def __init__(
        self, buttons: ButtonSource, button: int, recorder, recognizer, speaker,
        ask: Callable[[str], str | None], log: Callable[[str], None] | None = None,
        fallback: Callable[..., str | None] | None = None,
    ) -> None:
        self.buttons, self.button = buttons, button
        self.recorder, self.recognizer, self.speaker = recorder, recognizer, speaker
        self.ask = ask  # texto -> resposta, ou None se a Clair não entendeu
        self.fallback = fallback  # áudio -> resposta (IA como segunda chance), ou None
        self.log = log or (lambda _t: None)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._down_at: float | None = None
        self.last_heard = ""
        self.error = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="clair-voz", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            self._loop()
        finally:
            if self._down_at is not None:  # parou com o botão apertado: não deixa o microfone aberto
                try:
                    self.recorder.stop()
                except Exception:
                    pass
                self._down_at = None

    def _loop(self) -> None:
        was_down = False
        latched = False  # cortou por tempo máximo: ignora o botão até ele ser solto
        while not self._stop.is_set():
            pressed = self.buttons.pressed()
            down = bool(pressed and self.button in pressed)
            if latched:
                if down:
                    self._stop.wait(POLL_S)
                    continue
                latched = False
            try:
                if down and not was_down:
                    self._on_press()
                elif was_down and not down:
                    self._on_release()
                elif down and self._down_at and time.monotonic() - self._down_at > MAX_AUDIO_S:
                    self._on_release()  # esqueceu o botão apertado: corta e responde
                    down, latched = False, True
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
                self.log(f"ERRO: {self.error}")
                self.speaker.say("Não consegui usar o microfone.")
                self._down_at = None
            was_down = down
            self._stop.wait(POLL_S)

    def _on_press(self) -> None:
        if hasattr(self.speaker, "clear"):
            self.speaker.clear()
        self.speaker.beep("start")
        self._down_at = time.monotonic()
        self.recorder.start()
        self.log("botão apertado: gravando")

    def _on_release(self) -> None:
        held = time.monotonic() - (self._down_at or time.monotonic())
        self._down_at = None
        audio = self.recorder.stop()
        self.speaker.beep("stop")
        seconds = len(audio) / (SAMPLE_RATE * 2)
        level = audio_level(audio)
        self.log(f"botão solto: segurou {held:.1f}s, áudio {seconds:.1f}s, volume {level:.3f}"
                 + (" (MUDO: o microfone não está captando)" if level < 0.002 and seconds > 0.3 else ""))
        if held < MIN_AUDIO_S or len(audio) < MIN_AUDIO_S * SAMPLE_RATE * 2:
            self.log("descartado: toque curto demais")
            return
        audio = boost(audio)
        text = self.recognizer.transcribe(audio)
        self.last_heard = text
        answer = self.ask(text) if text else None
        ai_failed = False
        if answer is None and self.fallback is not None:
            self.speaker.beep("think")  # tom diferente: está pedindo ajuda à IA (espera curta)
            try:
                answer = self.fallback(audio, text)
            except Exception as exc:  # IA fora do ar, sem internet, tempo esgotado...
                ai_failed = True
                self.log(f"IA indisponível: {type(exc).__name__}: {exc}")
        if answer is None:
            self.log(f"ouvi: {text!r} -> (não entendi)" + (" [IA falhou]" if ai_failed else ""))
            self.speaker.say("IA sem resposta. Repita." if ai_failed else "Não entendi. Repita.")
            return
        self.log(f"ouvi: {text!r} -> {answer}")
        self.speaker.say(answer)
