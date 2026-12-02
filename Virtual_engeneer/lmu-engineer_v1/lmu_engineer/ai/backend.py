"""Cliente da API de IA. Um só ponto de contato com a rede, fácil de trocar por um falso nos testes."""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from typing import Protocol

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-haiku-5-5"
TOOL_NAME = "responder"


# Ajuda de setup não é urgente (o piloto não está na prova): espera até ~4 min por resposta e tenta de novo
# várias vezes quando o provedor está sobrecarregado (503). Para o uso na corrida, passe valores curtos.
DEFAULT_TIMEOUT = 90.0
RETRY_WAITS = (3.0, 8.0, 15.0, 30.0)


def _open(request, timeout, waits=RETRY_WAITS):
    """urlopen com novas tentativas em 503 (modelo sobrecarregado), que costuma passar em segundos."""
    for wait in (*waits, None):
        try:
            return urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code not in (503, 529) or wait is None:
                raise
            time.sleep(wait)


class AiError(Exception):
    pass


# O controlador liga isto ao voz.log: cada falha da IA fica registrada com modelo e código (base para achar o problema).
log_hook = None


def _log(text: str) -> None:
    if log_hook:
        try:
            log_hook(text)
        except Exception:
            pass


class Backend(Protocol):
    def complete(self, system: str, payload: dict, schema: dict) -> dict:
        """Devolve o JSON estruturado (já no formato de ``schema``)."""


class AnthropicBackend:
    """Chamada independente por análise: instrução fixa, dados enxutos, resposta por ferramenta forçada."""

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, timeout: float = DEFAULT_TIMEOUT, retry_waits=RETRY_WAITS) -> None:
        if not api_key:
            raise AiError("falta a chave da API de IA (engrenagem > IA).")
        self.api_key = api_key
        self.model = model or DEFAULT_MODEL
        self.timeout = timeout
        self.retry_waits = tuple(retry_waits)

    def complete(self, system: str, payload: dict, schema: dict) -> dict:
        body = {
            "model": self.model,
            "max_tokens": 1024,
            "system": system,
            "tools": [{
                "name": TOOL_NAME,
                "description": "Entrega a análise no formato pedido.",
                "input_schema": schema,
            }],
            "tool_choice": {"type": "tool", "name": TOOL_NAME},
            "messages": [{"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}],
        }
        request = urllib.request.Request(
            API_URL,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "content-type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": API_VERSION,
            },
            method="POST",
        )
        try:
            with _open(request, self.timeout, self.retry_waits) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise AiError(_http_message(exc)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AiError(_network_message(exc)) from exc
        except ValueError as exc:
            raise AiError("a IA devolveu algo que não é JSON") from exc
        for block in data.get("content", []):
            if block.get("type") == "tool_use" and block.get("name") == TOOL_NAME:
                result = block.get("input")
                if isinstance(result, dict):
                    return result
        raise AiError("a IA não devolveu a resposta no formato pedido")


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_DEFAULT_MODEL = "gemini-3.8-flash"
GEMINI_FALLBACK_MODEL = "gemini-3.5-flash-lite"  # usado só quando o modelo escolhido está sobrecarregado
PROVIDERS = {"gemini": "Google Gemini", "anthropic": "Anthropic (Claude)"}


class GeminiBackend:
    """Gemini pela API REST: mesma ideia (instrução fixa, dados enxutos), resposta em JSON com esquema."""

    def __init__(self, api_key: str, model: str = GEMINI_DEFAULT_MODEL, timeout: float = DEFAULT_TIMEOUT, retry_waits=RETRY_WAITS,
                 fallback_model: str | None = GEMINI_FALLBACK_MODEL) -> None:
        if not api_key:
            raise AiError("falta a chave da API de IA (engrenagem > IA).")
        self.api_key = api_key
        self.model = model or GEMINI_DEFAULT_MODEL
        self.timeout = timeout
        self.retry_waits = tuple(retry_waits)
        self.fallback_model = fallback_model if fallback_model and fallback_model != self.model else None
        self.last_usage: dict = {}  # tempo e tokens da última chamada (vai para o voz.log: base para otimizar)

    supports_audio = True

    def _body(self, system: str, payload: dict, schema: dict, legacy: bool, thinking: bool = True,
              audio: bytes | None = None) -> dict:
        config = (
            {"responseMimeType": "application/json", "responseJsonSchema": schema}
            if legacy else
            {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}}
        )
        if thinking:  # sem isso os modelos Gemini 3 raciocinam em nível alto e demoram muito
            config["thinkingConfig"] = {"thinkingLevel": "low"}
        parts: list[dict] = [{"text": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}]
        if audio:  # WAV em base64 (até 20 MB por pedido; ~32 tokens por segundo de áudio)
            parts.append({"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(audio).decode("ascii")}})
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": config,
        }

    def _post(self, body: dict) -> dict:
        request = urllib.request.Request(
            GEMINI_URL.format(model=self.model),
            data=json.dumps(body).encode("utf-8"),
            headers={"content-type": "application/json", "x-goog-api-key": self.api_key},
            method="POST",
        )
        with _open(request, self.timeout, self.retry_waits) as response:
            return json.loads(response.read().decode("utf-8"))

    _unhealthy: dict[str, float] = {}  # modelo -> até quando evitar (compartilhado entre as chamadas)
    UNHEALTHY_S = 180.0

    def _use(self, model: str, waits: tuple, system, payload, schema, audio):
        keep_model, keep_waits = self.model, self.retry_waits
        self.model, self.retry_waits = model, waits
        try:
            return self._complete(system, payload, schema, audio)
        finally:
            self.model, self.retry_waits = keep_model, keep_waits

    def complete(self, system: str, payload: dict, schema: dict, audio: bytes | None = None) -> dict:
        """Chama o modelo escolhido; se ele estiver sobrecarregado ou lento demais, tenta UMA vez um modelo mais leve.

        Depois de uma falha o modelo principal fica de molho por 3 minutos (a Clair vai direto ao leve, sem
        esperar de novo o tempo limite)."""
        fallback = self.fallback_model
        if fallback and time.monotonic() < self._unhealthy.get(self.model, 0.0):
            try:
                result = self._use(fallback, (), system, payload, schema, audio)
                self.last_usage = {**self.last_usage, "modelo_reserva": fallback}
                return result
            except AiError:
                self._unhealthy.pop(self.model, None)  # a reserva também falhou: volta a tentar o principal
        try:
            return self._complete(system, payload, schema, audio)
        except AiError as first:
            slow = "sobrecarregada" in str(first) or "demorou demais" in str(first)
            if not fallback or not slow:
                raise
            self._unhealthy[self.model] = time.monotonic() + self.UNHEALTHY_S
            try:
                result = self._use(fallback, (3.0,) if self.retry_waits else (), system, payload, schema, audio)
                self.last_usage = {**self.last_usage, "modelo_reserva": fallback}
                return result
            except AiError:
                raise first  # a reserva também falhou: o aviso certo é o do modelo que o usuário escolheu

    def _complete(self, system: str, payload: dict, schema: dict, audio: bytes | None = None) -> dict:
        started = time.monotonic()
        try:
            # a documentação tem dois nomes para o campo do esquema e o modelo pode recusar o nível de
            # raciocínio: em erro 400 tenta a variante seguinte (menos quando o 400 é chave inválida)
            attempts = [(False, True), (True, True), (True, False)]
            for i, (legacy, thinking) in enumerate(attempts):
                try:
                    data = self._post(self._body(system, payload, schema, legacy, thinking, audio))
                    break
                except urllib.error.HTTPError as exc:
                    message = _http_message(exc)
                    _log(f"IA: o modelo {self.model} respondeu erro {exc.code}: {message}")
                    if exc.code != 400 or i == len(attempts) - 1 or "api key" in message.lower():
                        raise AiError(message) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            _log(f"IA: o modelo {self.model} não respondeu: {exc}")
            raise AiError(_network_message(exc)) from exc
        except ValueError as exc:
            _log(f"IA: o modelo {self.model} devolveu algo que não é JSON")
            raise AiError("a IA devolveu algo que não é JSON") from exc
        usage = data.get("usageMetadata") if isinstance(data, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        self.last_usage = {"segundos": round(time.monotonic() - started, 2), "entrada": usage.get("promptTokenCount"),
                           "saida": usage.get("candidatesTokenCount"), "raciocinio": usage.get("thoughtsTokenCount"),
                           "cache": usage.get("cachedContentTokenCount")}
        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            result = json.loads(text)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            _log(f"IA: o modelo {self.model} devolveu resposta sem o formato pedido: {str(data)[:300]}")
            raise AiError("a IA não devolveu a resposta no formato pedido") from exc
        if not isinstance(result, dict):
            raise AiError("a IA não devolveu a resposta no formato pedido")
        return result


def make_backend(provider: str, api_key: str, model: str | None = None, **kw) -> Backend:
    """``kw`` (timeout, retry_waits) deixa o chamador pedir espera curta, como na voz durante a corrida."""
    if provider == "anthropic":
        return AnthropicBackend(api_key, model or "", **kw)
    return GeminiBackend(api_key, model or "", **kw)


def _network_message(exc: Exception) -> str:
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, TimeoutError) or "timed out" in str(reason):
        return "a IA demorou demais para responder. Tente de novo; se repetir, troque o modelo (ex.: gemini-3.5-flash-lite)."
    return f"não consegui falar com a IA (internet?): {exc}"


def _http_message(exc: urllib.error.HTTPError) -> str:
    try:
        detail = json.loads(exc.read().decode("utf-8")).get("error", {}).get("message", "")
    except (ValueError, OSError):
        detail = ""
    if exc.code == 400 and "precondition" in detail.lower():
        return f"o plano gratuito pode não estar disponível no seu país; ative o faturamento no Google AI Studio. {detail}".strip()
    if exc.code in (401, 403):
        return f"a chave de IA foi recusada ({exc.code}). Confira a chave. {detail}".strip()
    if exc.code in (503, 529):
        return "a IA está sobrecarregada no momento (tentei várias vezes). Tente de novo em alguns minutos ou troque o modelo."
    if exc.code == 429:
        return "limite de uso da IA atingido; tente de novo daqui a pouco."
    if exc.code == 404:
        return f"modelo de IA não encontrado. Confira o nome do modelo. {detail}".strip()
    return f"erro da IA ({exc.code}). {detail}".strip()
