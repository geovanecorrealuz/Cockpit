# Arquitetura

```
Janela (gui/app.py)            só widgets e threads, sem lógica
   |
Controlador (gui/controller.py)   toda a lógica da janela; testado sem tela
   |-- Setup  (core/, engine/)  -> pasta de setups do LMU (.svm)
   |-- Clair  (race/)           -> jogo (memória compartilhada), volante, microfone, fone
   `-- IA     (ai/)             -> Gemini (única saída para a rede)
```
O controlador é o único elo entre a janela e os módulos. Por isso quase tudo é testável sem abrir a tela. A rede passa só por `ai/backend.py`, que os testes trocam por um falso.

## Módulos
| Pacote | Arquivos | Papel |
| --- | --- | --- |
| `core` | `svm.py`, `catalog.py`, `catalog_build.py`, `validate.py`, `config.py` | Ler/gravar `.svm` sem alterar nada, catálogo de índices por carro, validação, `config.json` |
| `engine` | `generator.py`, `diagnosis.py`, `trackfx.py`, `learn.py`, `cars.py`, `library.py`, `naming.py`, `tracks.py` | Gerar corrida+qualy, diagnóstico por sintoma, efeitos de pista, ensino com setups do usuário, carros, nomes de arquivo, pistas |
| `race` | `lmu_data.py`, `telemetry.py`, `state.py`, `clair.py`, `calc.py`, `diagnosis.py`, `diary.py`, `marks.py`, `voice.py` | Tudo da Clair (ver `CLAIR.md`) |
| `ai` | `backend.py`, `router.py`, `advisor.py`, `memory.py`, `knowledge.py` | Cliente de IA, roteador de voz, consultor de setup, aprendizado, manual de engenharia (ver `IA.md`) |
| `gui` | `controller.py`, `app.py` | Janela |

## Fluxos principais
**Gerar setup:** `Controller.generate` -> `CarStore.seed_for` (referência) -> `generator.generate` aplica regras de pista, condição e sessão -> grava `_Race` e `_Quali` na pasta da pista.
**Gerar com IA:** o mesmo, mas `advisor.ask_plan` pede refinamentos; `advisor.to_suggestions` passa cada um por `engine.diagnosis.evaluate_remedy`; só o que é seguro vira `extra_changes`.
**Diagnóstico:** sintoma -> `engine.diagnosis` (regras) ou `advisor.ask` (IA, relato livre) -> cartões; *Aplicar* reanalisa e grava corrida+qualy com UMA mudança.
**Pergunta por voz:** botão -> `voice.VoiceLoop` grava -> `boost()` -> Vosk (frases de `clair.phrases()`) -> `Controller.clair_ask_voice` -> `clair.detect` + `answer` (local). Sem intenção: `fallback(audio, texto)` -> `router.route` (IA) -> se pedir dados: "Analisando." -> `router.analyze`.

## Persistência (pasta `%APPDATA%\EngenheiroSetupLMU`)
`config.json`, `voz.log`, `erro.log`, `vosk-pt/`, `corrida_atual.json`, `clair_aprendizado.json`, `curvas.json`, `marcacoes.json|txt`, `dados_jogo.json`, `aprendido/`.

## Estado em memória (`race/state.py: RaceState`)
Preenchido por `Tracker` a cada leitura (2 Hz). Campos: pista, carro, classe, tipo de sessão, tempo restante, voltas, combustível e energia (`Resource`), posição, gaps, tempos de volta, temperaturas/pressão/desgaste/composto dos pneus, temperatura dos freios, clima, vento, distância na volta, número de classes.
`Tracker.reset(keep_file=False)` limpa diário e marcações: é chamado em nova sessão (relógio volta), mudança de pista/carro, jogo fechado e "Nova corrida".
