# Clair: engenheira de voz

## Fluxo
1. `JoystickButtons` lê o botão configurado (Windows, sem PowerToys). Bipe ao apertar e ao soltar (mais agudo = pediu ajuda à IA).
2. `Recorder` grava 16 kHz int16. `boost()` aplica ganho automático (até 40x, pico em 70%); microfone mudo não é amplificado.
3. `VoskRecognizer` transcreve com **gramática restrita** às frases de `clair.phrases()` (mais o nome da Clair como prefixo opcional).
4. `clair.detect(texto)` acha a intenção: palavras-chave (`INTENTS`), palavra solta (`SINGLE`), regras de pré-processamento (gap, pneu/freio, desgaste) e por último `_closest` (frase mais parecida, comparando só palavras com sentido, limiar 0,75).
5. `clair.answer` calcula a resposta com `race/calc.py` e `race/diagnosis.py`. Se não entendeu: IA (`ai/router.py`).
6. `Speaker` fala por PowerShell + System.Speech (voz escolhida), com pyttsx3 de reserva. `clear()` corta a fala anterior.
7. Tudo vai para `voz.log`.

Se a IA falha, ela diz "IA sem resposta. Repita."; se não entendeu, "Não entendi. Repita."

## Intenções locais
`radio`, `abastecer`, `autonomia`, `voltas`, `clima`, `tempo`, `sessao`, `posicao`, `gap`, `gap_tras`, `gap_frente`, `desgaste`, `pneus`, `freios`, `consumo`, `volta` (ritmo), mais os comandos de controle abaixo.

Regras de resposta: curtas; sem siglas; "carro de trás" responde só o de trás; posição só cita a classe se houver mais de uma; **treino, aquecimento e classificação sem limite de voltas** dizem "Treino: sem limite de voltas." (abastecer e autonomia não inventam fim de prova).

## Comandos de controle (só locais, nunca vão à IA)
| Comando | Efeito |
| --- | --- |
| "Repete", "não ouvi", "o que você disse" | Fala de novo a última resposta, sem recalcular |
| "Marque", "agora", "marque esse ponto", "anote" | Marca volta e distância na volta |
| "Qual o evento um", "quantos eventos", "lista os eventos" | Consulta marcações. Sem número ("qual o evento"): lê a lista |
| "Esta é a curva cinco" | Ensina o mapa de curvas da pista (`curvas.json`, raio de 120 m) |
| "O que está faltando" | Diz quais dados o app não lê (`COVERAGE`) |
| "Nova corrida" + "confirmar" (20 s) | Zera diário e marcações em memória |

## Marcações (`race/marks.py`)
Cada marca: `n`, `volta`, `dist_m`, `pista`, `len`. Grava `marcacoes.json` e `marcacoes.txt` (`Evento;Curva;Volta;Distancia_m;Pista`). A lista em memória zera com `Tracker.reset`; o arquivo só é reescrito na próxima marca, então "quantos eventos" responde "Da sessão anterior: ..." depois de uma sessão nova. O LMU não informa o número da curva, por isso `CornerMap` guarda o que o piloto ensinou.

## Diário (`race/diary.py`)
Eventos (início, box/stints, melhor volta, chuva, amarelas, posição, composto) e as últimas 8 perguntas/respostas. Resumo (até 25 eventos e 6 stints) vai a cada chamada da IA como `historico_da_corrida`. Salvo em `corrida_atual.json` e restaurado se pista, carro e tipo de sessão forem os mesmos.

## Diagnóstico local (`race/diagnosis.py`)
`tires`, `brakes`, `wear` com constantes no topo (`OK_BAND_C`, `HOT_C`, `COLD_C`, `AXLE_GAP_C`, `BRAKE_AXLE_RATIO`). Frases curtas: "Todos frios.", "Dianteiros quentes, até 12 acima. Entre mais devagar nas curvas.".

## Detecção de jogo fechado
Memória compartilhada congela quando o jogo fecha. `LiveFeed._check_game_closed`: relógio parado por 30 s **e** nenhum processo cujo nome contenha "le mans", "lemans" ou "lmu.exe" -> `Tracker.reset`. O nome real do processo não foi confirmado.

## Voz
`voice.diagnose(...)` roda o "4. Diagnóstico completo" (pacotes, volante, microfone, modelo, 4 s de fala). `list_voices()` lista vozes SAPI. `Speaker.preferred` é o nome da voz escolhida (config `voice_tts`).
