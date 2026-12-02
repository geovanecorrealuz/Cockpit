# IA

## Cliente (`ai/backend.py`)
- `GeminiBackend` (padrão, modelo `gemini-3.8-flash`) e `AnthropicBackend`. `make_backend(provider, key, model, **kw)`.
- Esquema de resposta via `responseJsonSchema`; em erro 400 tenta variantes do campo e do nível de raciocínio.
- Timeout padrão 90 s. Erro 503: novas tentativas em 3, 8, 15 e 30 s (`RETRY_WAITS`). Voz: 6 s, sem espera.
- **Modelo de reserva** `GEMINI_FALLBACK_MODEL` (`gemini-3.5-flash-lite`): entra em sobrecarga ou timeout. Depois da falha o principal fica de molho por 3 minutos (`_unhealthy`, compartilhado), as chamadas vão direto ao leve. Se a reserva também falha, o erro mostrado é o do modelo escolhido pelo usuário.
- `last_usage`: segundos, tokens de entrada/saída/raciocínio/cache. Registrado no `voz.log`.
- `log_hook`: o controlador liga ao `voz.log`; cada falha registra modelo e código HTTP.
- JSON enviado é compacto (sem espaços). Áudio custa ~32 tokens/s.

## Setup (`ai/advisor.py`)
- `ask(...)`: relato livre -> sintoma conhecido (ou "outro"), fase, gravidade, até 3 propostas.
- `ask_plan(...)`: refina o setup já montado (até 5 propostas, zero é válido).
- Propostas = `grupo` (de `rules/ai_adjustments.json`) + `efeito` (vocabulário `OPPOSITE`) + 1 a 3 `passos`. A IA nunca cita índice nem chave.
- `to_suggestions` -> `evaluate_remedy`: o ajuste existe no carro, o sentido do índice está provado, o valor cabe. O resto vira "Manual", com o motivo.

## Voz (`ai/router.py`)
- Estágio 1 `route(...)`: áudio + resumo compacto (`clair.snapshot`) -> `Routed(transcript, intent, energy, analysis, need)`. A IA escolhe uma intenção de `INTENT_DOCS` ou responde em até 2 frases só com os números dados. Se faltar dado, pede **grupos** (`DATA_GROUPS`: pneus, desgaste, clima, freios, ritmo, combustivel, energia, posicao, tempo).
- Estágio 2 `analyze(...)`: recebe `clair.detail(state, grupos)` com pré-cálculos (médias frente/trás, esquerda/direita, distância do ideal, tendência, autonomia). Espera até 30 s. A Clair diz "Analisando." entre os dois.
- Prompts: respostas faladas, sem siglas, números por extenso, uma ou duas frases curtas, não inventar.

## Aprendizado (`ai/memory.py`)
Guarda pergunta -> grupos que ela precisou em `clair_aprendizado.json`. Numa pergunta parecida, os dados completos já vão na 1ª chamada. O app não reescreve o próprio código. Apagar o arquivo zera.

## Manual (`ai/knowledge.py`, `knowledge/*.md`)
`base.md` sempre; mais os temas dos grupos pedidos e das palavras da pergunta (primeira linha `palavras: ...`). Limite de 5000 caracteres. São critérios gerais, não números do LMU.

## Botão "Testar IA"
`Controller.test_ai`: pergunta mínima ao modelo escolhido e ao de reserva, sem reserva escondendo o problema; mostra tempo ou o motivo exato. Resultado também no `voz.log`.
