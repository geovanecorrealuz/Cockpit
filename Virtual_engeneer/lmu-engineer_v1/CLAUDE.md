# CLAUDE.md: guia para quem for contribuir com este projeto

Este arquivo é lido primeiro por qualquer Claude (ou pessoa) que mexer no código. Leia também `docs/`.

## O que é
**Engenheiro de Setup LMU**: app Windows (customtkinter, Python 3.10+) para o Le Mans Ultimate.
- Módulo 1: gera setups `.svm` de corrida e de classificação.
- Módulo 2: transforma um sintoma ("sai de frente na entrada") em uma mudança de setup.
- **Clair**: engenheira de corrida por voz. O piloto segura um botão do volante (G29), fala, e ouve a resposta no fone.
- IA opcional (Gemini por padrão) como segunda chance, nunca como único caminho.

O dono do projeto é um piloto de simracing que fala português, não necessariamente programador. Interface, mensagens,
comentários e documentação são em **português do Brasil**. Respostas faladas pela Clair são em português, curtas e sem siglas.

## Comandos
```
python -m pytest -q tests          # 382 testes, ~12 s (ou: python -m unittest discover -s tests -t .)
python -m lmu_engineer --help      # linha de comando (config, list, generate, diagnose)
```
- O ambiente de desenvolvimento do Claude **não tem Windows, tkinter, customtkinter, vosk, sounddevice, pyttsx3, rede nem jogo**.
  Por isso os testes usam falsos (tela, rede, microfone, volante, memória do jogo). Código que só roda no Windows
  (janela, `.bat`, PowerShell, memória compartilhada, microfone) **nunca foi executado por Claude**: peça ao dono para testar e leia o `voz.log`.
- Os testes escrevem `voz.log`, `config.json`, `corrida_atual.json`, `clair_aprendizado.json`,
  `curvas.json`, `marcacoes.*` na pasta do projeto. **Apague antes de empacotar** (o dono recebe o projeto em zip).

## Mapa do código
| Caminho | Responsabilidade |
| --- | --- |
| `lmu_engineer/core/` | Leitor/gravador de `.svm` (ler e gravar sem mudar nada devolve arquivo idêntico), catálogo, validador, config |
| `lmu_engineer/engine/` | Gerador, padrão de nome, pasta do LMU, diagnóstico por sintoma, efeitos de pista, ensino (`learn`), carros (`cars`) |
| `lmu_engineer/race/` | Tudo da Clair: `lmu_data` (memória compartilhada), `telemetry` (Tracker, LiveFeed), `clair` (intenções, respostas, frases), `calc`, `diagnosis`, `diary`, `marks`, `voice`, `state` |
| `lmu_engineer/ai/` | `backend` (Gemini/Anthropic), `router` (áudio vira pergunta, análise em 2 etapas), `advisor` (setup), `memory`, `knowledge` |
| `lmu_engineer/gui/` | `controller.py` (TODA a lógica da janela, testada) e `app.py` (só widgets e threads) |
| `rules/`, `catalog/`, `seeds/`, `data/` | Regras de pista/condição/sessão, catálogo por carro, setups de referência, listas de carros e pistas |
| `knowledge/*.md` | Manual de engenharia que a Clair entrega à IA (primeira linha: `palavras: ...`) |
| `tests/` | Testes; `tests/fixtures` tem setups reais |

## Regras de projeto (não quebre)
1. **Local primeiro.** Pergunta calculável é respondida por regra, sem internet. A IA só entra se a regra não entende.
2. **A IA escolhe, o código decide.** Ela escolhe entre listas fechadas; o código valida e calcula. Em setup, todo ajuste proposto passa por `engine/diagnosis.py: evaluate_remedy`.
3. **Comandos que mudam estado são só locais**: repetir, marcar, consultar eventos, zerar, "o que está faltando". Nunca exponha à IA (`INTENT_DOCS`).
4. **Nunca sobrescrever setup do usuário.** Nome existente vira `_v2`, `_v3`. Só grava na pasta de setups configurada.
5. **Tempo importa na corrida.** Voz: timeout de 6 s, sem repetição. Resposta falada curta; texto longo vai ao log ou à tela.
6. **Não sobrecarregar o PC.** Telemetria a 2 Hz, só campos necessários, só ligada quando a aba é usada.
7. **Sem segunda tela**: o feedback é som (bipes, fala) e `voz.log`. Todo erro da IA e todo "ainda não consigo" deve deixar linha no log.
8. **Respostas faladas:** sem siglas (FE/FD...), números e unidades por extenso, vírgula decimal.
9. **Fatos, não palpites.** Campo cuja unidade/sentido não foi confirmado fica marcado como não verificado (lista abaixo).

## Receitas
**Nova pergunta da Clair** (ex.: "pressão dos pneus"):
1. `race/clair.py`: adicione a intenção em `INTENTS` (palavras-chave sem acento), frases em `PHRASES` (gramática do Vosk), descrição em `INTENT_DOCS` (para o roteador de IA) e a resposta em `answer_intent`.
2. Se precisa de dado novo: leia em `race/lmu_data.py`/`telemetry.py`, ponha em `race/state.py`, inclua em `COVERAGE` (para "o que está faltando") e em `DATA_GROUPS`/`detail()` (análise da IA).
3. Teste em `tests/test_race.py` / `tests/test_telemetry.py` e confira `detect()` com frases reais do `voz.log` (o Vosk erra palavras).
4. Atualize `docs/CLAIR.md` e `FUNCIONALIDADES.txt`.

**Novo carro ou ajuste de setup:** `catalog/` (montado por `tools/build_catalog.py` a partir de setups reais), `rules/<carro>.json`, `seeds/` (setup de referência). Sem referência, o app recusa gerar ("Use 'Ensinar com um setup meu'").

**Nova regra de pista:** `rules/track_effects.json`; só é aplicada se o sentido do índice do ajuste estiver provado.

## O que NÃO foi verificado no jogo real
- Nome do processo do LMU em `game_process_running` (usado para zerar ao fechar o jogo).
- Sentido do `mWear` (desgaste), unidade de `mTimeOfDay`, se `mEndET` é a duração total da sessão.
- Nome exato do campo de áudio (`inlineData`) no `generateContent` do Gemini (funciona na prática).
- Existência do modelo de reserva `gemini-3.5-flash-lite` em todas as contas.
- "Quantas voltas faltam" em outras provas além das já testadas.

## Estado e prioridades
Veja `docs/ESTADO_E_PENDENCIAS.md`. Prioridade atual: **fazer "Gerar com IA" e "Analisar com IA" funcionarem de fato** (causa ainda desconhecida; use o botão *Testar IA* e o `voz.log`).

## Estilo de contribuição
- Mude pouco por vez, com teste. Rode a suíte inteira antes de entregar.
- Ao entregar, diga com honestidade o que foi testado só com falsos e o que depende do Windows/jogo.
- Não renomeie arquivos de dados do usuário sem migração (o usuário tem `config.json`, `curvas.json`, `marcacoes.*` em `%APPDATA%\EngenheiroSetupLMU`).
