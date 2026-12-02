"""IA como intérprete da fala do piloto: escolhe uma das perguntas que a Clair já sabe responder.

A IA só ESCOLHE entre opções fechadas (e transcreve o que ouviu); quem calcula a resposta é o código,
com a telemetria. Se a IA errar ou estiver fora do ar, a Clair diz "não entendi" e nada é inventado.
"""
from __future__ import annotations

import io
import wave
from dataclasses import dataclass

from ..race.clair import DATA_GROUPS, INTENT_DOCS
from .backend import AiError, Backend

NONE = "nenhuma"

SYSTEM_ROUTER = """Você ouve um piloto de simracing falando com o engenheiro de corrida (Le Mans Ultimate), em português do Brasil, quase sempre com barulho de cockpit e frases curtas.
Transcreva o que ele disse em "transcricao" e escolha em "intencao" a pergunta que ele quer fazer, SOMENTE entre as opções da lista "opcoes". Use "nenhuma" se não corresponder a nenhuma ou se não der para entender. Em "energia", marque true se ele fala de energia (virtual, bateria) em vez de combustível. Não invente nada além disso."""

CONTEXT = """Contexto fixo: o piloto corre no Le Mans Ultimate (simulador do WEC/endurance, provas longas por tempo). Classes: Hypercar (usa energia virtual e híbrido), LMP2, LMGT3. "dados.contexto" diz pista, carro, classe, tipo de sessão, tempo decorrido/total, chuva e temperaturas: use isso para interpretar os números (ex.: pneu quente com pista a 40 graus não é o mesmo que a 20; prova de várias horas pede poupar pneu e combustível). Pneus: nos dados FE/FD = dianteiros esquerdo/direito e TE/TD = traseiros, mas NA RESPOSTA nunca use siglas: diga "dianteiro esquerdo", "dianteiro direito", "traseiro esquerdo", "traseiro direito". A resposta será falada em voz alta: escreva números e unidades por extenso (graus, litros, por cento, segundos) e sem símbolos. Não invente nada que não esteja nos dados. Use "historico_da_corrida" (fatos que o app registrou desde o começo da sessão e as últimas perguntas/respostas) para manter coerência com o que já aconteceu e com o que já foi dito, sem repetir o mesmo conselho nem inventar eventos que não estejam lá. Use "manual_de_engenharia" (se vier) como base técnica para explicar causas e sugerir ações; ele não contém números da corrida, só critérios."""

ANALYSIS_RULE = """
Se houver "dados" (telemetria atual) e nenhuma opção servir, mas a pergunta for sobre o carro ou a corrida, responda em "analise" com UMA frase curta (até 15 palavras) em português, falando como engenheiro de rádio e usando SOMENTE os números de "dados". Se os dados atuais NÃO bastarem, deixe "analise" vazia e liste em "precisa_dados" os grupos de "grupos_de_dados" que ajudariam (o app busca e chama você de novo). Se a pergunta não for sobre o carro ou a corrida, deixe "analise" e "precisa_dados" vazios.
"""+CONTEXT

SYSTEM_ANALYST = """Você é a Clair, engenheiro de corrida do piloto, falando pelo rádio. Responda a "pergunta" em português do Brasil, em no máximo duas frases curtas (até 12 palavras cada), sem rodeios, usando SOMENTE os números de "dados" (já trazem médias e diferenças calculadas). Diga o que está acontecendo e, se couber, uma ação simples. Se os dados não explicam, diga o que falta, sem chutar.
"""+CONTEXT


@dataclass
class Routed:
    transcript: str
    intent: str | None  # None = não entendeu / nenhuma
    energy: bool = False
    analysis: str = ""  # só quando nenhuma pergunta pronta serviu e a IA analisou os dados
    need: tuple[str, ...] = ()  # grupos de dados que a IA pediu para uma análise completa


def build_schema(with_analysis: bool = False) -> dict:
    schema = {
        "type": "object",
        "properties": {
            "transcricao": {"type": "string"},
            "intencao": {"type": "string", "enum": [*INTENT_DOCS, NONE]},
            "energia": {"type": "boolean"},
        },
        "required": ["transcricao", "intencao", "energia"],
    }
    if with_analysis:
        schema["properties"]["analise"] = {"type": "string"}
        schema["properties"]["precisa_dados"] = {"type": "array", "items": {"type": "string", "enum": list(DATA_GROUPS)}}
        schema["required"] += ["analise", "precisa_dados"]
    return schema


def analyze(backend: Backend, question: str, data: dict, manual: str = "", history: dict | None = None) -> str:
    """Segunda etapa: análise completa com os dados detalhados. Vazio se a IA não respondeu direito."""
    schema = {"type": "object", "properties": {"analise": {"type": "string"}}, "required": ["analise"]}
    payload = {"pergunta": question, "dados": data}
    if manual:
        payload["manual_de_engenharia"] = manual
    if history:
        payload["historico_da_corrida"] = history
    raw = backend.complete(SYSTEM_ANALYST, payload, schema)
    text = raw.get("analise") if isinstance(raw, dict) else ""
    return text.strip() if isinstance(text, str) else ""


def pcm_to_wav(pcm: bytes, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buf.getvalue()


def route(backend: Backend, audio_wav: bytes | None = None, text: str | None = None, data: dict | None = None,
          manual: str = "", history: dict | None = None) -> Routed:
    """Interpreta uma fala (áudio WAV ou texto). Resposta inválida da IA vira "não entendi", nunca erro."""
    if audio_wav and not getattr(backend, "supports_audio", False):
        raise AiError("este provedor de IA não recebe áudio; use o Gemini")
    payload = {"opcoes": INTENT_DOCS}
    if text:
        payload["fala"] = text
    system = SYSTEM_ROUTER
    if data:
        payload["dados"] = data
        payload["grupos_de_dados"] = DATA_GROUPS
        if manual:
            payload["manual_de_engenharia"] = manual
        if history:
            payload["historico_da_corrida"] = history
        system += ANALYSIS_RULE
    schema = build_schema(bool(data))
    if audio_wav:
        raw = backend.complete(system, payload, schema, audio=audio_wav)
    else:
        raw = backend.complete(system, payload, schema)
    if not isinstance(raw, dict):
        return Routed("", None)
    intent = raw.get("intencao")
    transcript = raw.get("transcricao") if isinstance(raw.get("transcricao"), str) else ""
    energy = raw.get("energia") is True
    analysis = raw.get("analise") if data and isinstance(raw.get("analise"), str) else ""
    need = raw.get("precisa_dados") if data and isinstance(raw.get("precisa_dados"), list) else []
    need = tuple(g for g in dict.fromkeys(need) if g in DATA_GROUPS)
    return Routed(transcript.strip(), intent if intent in INTENT_DOCS else None, energy, analysis.strip(), need)
