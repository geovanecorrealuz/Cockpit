# Engenheiro de Setup LMU

> **Para contribuir:** leia `CLAUDE.md` e `docs/`. Resumo das funções para o usuário: `FUNCIONALIDADES.txt`. A engenheira de voz se chama **Clair** (antes "Jeff").

Leitor, validador e gravador de `.svm`; catálogo do Oreca 07 LMP2 (WEC); gerador de setup
(sempre corrida + qualy); leitura e gravação direto na pasta de setups do LMU; e o
Módulo 2, que transforma o sintoma que você sente no carro em uma mudança de setup.
Agora com interface.

## Instalar e abrir (Windows)

1. Descompacte a pasta onde quiser e dê duplo clique em **`INSTALAR.bat`**.
   Ele procura o Python 3.10+ (se não achar, tenta instalar pelo winget), cria um ambiente
   isolado na pasta `.venv`, instala o `customtkinter` e cria o atalho **Engenheiro de Setup LMU**
   na área de trabalho, com ícone próprio. Precisa de internet só nessa hora.
2. Abra pelo atalho (ou pelo `ABRIR.bat`). Não abre janela preta.
3. Clique na engrenagem (canto superior direito) e informe só a pasta de setups do LMU (a que contém as pastas das pistas). O app descobre a pasta de cada pista pelo nome e cria a que faltar.
4. Se mover a pasta do app, rode o `INSTALAR.bat` de novo (ele recria o ambiente).

Para fixar na barra de tarefas, clique com o botão direito **no atalho da área de trabalho**
> Fixar na barra de tarefas (e não na janela aberta, que mostraria o ícone do Python).

A configuração fica em `%APPDATA%\EngenheiroSetupLMU\config.json`, então trocar a pasta do app por
uma versão nova não apaga nada. Se o app fechar por erro, os detalhes ficam em
`%APPDATA%\EngenheiroSetupLMU\erro.log`.

**Na janela:** a aba **Gerar setup** escolhe categoria, carro, pista e condição e grava corrida e qualy na pasta da pista, sem precisar de setup base (o app parte do setup de referência do carro). A aba **Diagnóstico**
**Diagnóstico** recebe o sintoma, mostra as sugestões em cartões e o botão *Aplicar* grava corrida e
lista os setups da pasta da pista, reconhece o carro pelo cabeçalho do próprio setup, mostra as sugestões e aplica uma delas gerando corrida e qualy. Carros sem setup de referência mostram "Ensinar com um setup meu". A **engrenagem** abre a pasta e o padrão de
nome com prévia. O sentido dos ajustes (freio, TC) já vem embutido; não se pergunta ao usuário.

## Linha de comando (opcional, sem dependências)

Tudo o que a janela faz também roda por comando, só com o Python. Os exemplos abaixo.

## 1. Configurar a pasta do LMU (uma vez)

Informe só a pasta de setups do jogo. O app acha a subpasta de cada pista pelo nome (ou cria com o nome oficial do circuito se ainda não existir).
Se ele errar uma pasta, use `config --track-folder pista="subpasta"` na linha de comando.

```
python -m lmu_engineer config --settings-dir "C:\Users\VOCE\Documents\Le Mans Ultimate\UserData\player\Settings"
python -m lmu_engineer config --track-folder lemans="Le Mans"
python -m lmu_engineer list --track lemans
```

(O caminho acima é só um exemplo: use o que for o seu.) O app só lê e grava nessa pasta,
nunca cria a pasta da pista e nunca sobrescreve: se o nome já existe, grava `_v2`, `_v3`...
Os seus setups originais não são tocados.

## 2. Gerar um setup (Módulo 1, versão inicial)

```
python -m lmu_engineer generate --car ferrari_499p --track bahrain --condition dry
```

Sem `--base`, parte do setup de referência do carro e grava na pasta da pista. Com `--base-name Meu_Seco` lê esse setup da pasta. `--base` aceita um
arquivo de qualquer lugar e `--out` grava em outra pasta. Condições: `dry`, `wet`. Pista: `lemans`.

## 3. Diagnóstico por sintoma (Módulo 2)

```
python -m lmu_engineer diagnose --list
python -m lmu_engineer diagnose --symptom "sai de frente na entrada" --track lemans --condition wet --base-name Meu_Seco
python -m lmu_engineer diagnose --symptom "sai de frente na entrada" --track lemans --condition wet --base-name Meu_Seco --apply 2
```

Sem `--apply` ele só mostra as sugestões, em ordem de prioridade, cada uma com o motivo, a
fonte, a mudança exata de índice e o que conferir na telemetria. Com `--apply N` gera o
par corrida/qualy só com aquela mudança. Uma mudança por vez, em passo pequeno.

Dez sintomas: subesterço e sobresterço na entrada, no meio e na saída; travar a roda dianteira
ou a traseira; bater o fundo no chão; instabilidade em alta velocidade. Aceita o id ou uma frase livre.

**Quando o app aplica sozinho e quando manda você mexer à mão**

Cada ajuste tem um "sentido do índice" (índice maior = mais duro? mais carga?) com um grau de certeza:

| Grau | Significado | O que o app faz |
| --- | --- | --- |
| `label` | o sentido aparece nos rótulos dos seus setups | aplica |
| `documented` | guia publicado, sem contradizer seus setups | aplica |
| `confirmed` | você confirmou no jogo (linha de comando) | aplica |
| `inferred` | suposição razoável, sem prova | só mostra; aplica com "Permitir suposições" |
| `unknown` | não dá para saber | só mostra a instrução |

**IA opcional (botão "Analisar com IA"):** engrenagem > IA, cole a chave de API (ou use a variável de
ambiente `GEMINI_API_KEY` / `ANTHROPIC_API_KEY`). O provedor é escolhido na mesma seção: **Google Gemini** (padrão, modelo `gemini-3.8-flash`) ou Anthropic (Claude). Chave grátis do Gemini: aistudio.google.com > Get API key > Create API key. Você descreve o problema com suas palavras; a IA identifica o sintoma e
propõe até 3 mudanças. Ela só escolhe entre opções fechadas: sintoma conhecido (ou "outro"), grupo de
ajuste de `rules/ai_adjustments.json`, efeito do vocabulário do app e 1 a 3 passos. Nunca cita índice.
Cada proposta passa pelo mesmo avaliador das regras: se o sentido do índice não está provado, ela
aparece como "Manual". Aplicar uma sugestão não chama a IA de novo. Vai para a internet apenas o
relato, o nome do carro e da pista e os valores do setup escolhido. A chamada roda em segundo plano.
Os clientes reais (`ai/backend.py`, Gemini e Anthropic) ainda não foram testados contra a API de verdade: só com resposta simulada.

**Efeitos de pista (`rules/track_effects.json`):** cada pista pode ter mudanças relativas ao setup de
referência (ex.: Sebring = +3 passos de altura e compressão rápida 1 passo mais mole). Só são aplicadas
quando o sentido do índice daquele ajuste está provado; senão o relatório diz "Não apliquei ... fica como
dica". Cada efeito é tudo-ou-nada, para não deixar o carro assimétrico. Hoje: Sebring, COTA, Spa e
Daytona (altura), Monza e Le Mans (asa traseira, que ainda é suposição e por isso só vira dica).

**Ensinar com uma pasta de setups:** na engrenagem, "Ensinar o app com os seus setups". O app lê todos os
`.svm` da pasta (com subpastas) de carros que conhece e soma ao catálogo quais valores cada índice
representa. Quando os setups provam o sentido (ex.: taxa de mola sobe com o índice em cada roda), o
ajuste passa a "label" e é aplicado sem suposição. Cópias ficam em `%APPDATA%\\EngenheiroSetupLMU\\aprendido`;
os arquivos originais não são alterados. Os `.VEH` não servem mais: no LMU 1.6 os dados do carro vêm
empacotados num arquivo `car` de ~245 MB.

Distribuição de freio: o rótulo é frente:trás (ex. `52.3:47.7`) e a parte da frente cai quando o
índice sobe, em todos os carros vistos; logo índice maior = mais freio atrás (`label`).
Mapas de TC: número maior = TC atua mais (`documented`: Coach Dave Academy e setups de chuva com
mapa maior que os de seco). O guia oficial do LMU descreve TC como "quantidade de escorregamento
antes de o TC atuar" e não diz o sentido do número; se o jogo mostrar o contrário, corrija com:

```
python -m lmu_engineer config --confirm-direction TractionControlMapSetting=less_intervention
```

(`more_rear_bias` = índice maior manda mais freio para trás.) Efeitos aceitos: `diagnose` mostra os
nomes; a lista completa está em `lmu_engineer/engine/diagnosis.py` (`OPPOSITE`).

## Estrutura

| Pasta | Conteúdo |
| --- | --- |
| `lmu_engineer/core` | leitor/gravador de `.svm` (ler e gravar sem mudar nada devolve arquivo idêntico), catálogo, validador, config |
| `lmu_engineer/engine` | gerador, padrão de nome, leitura da pasta do LMU, diagnóstico |
| `lmu_engineer/gui` | `controller.py` (toda a lógica da janela, testada) e `app.py` (só widgets) |
| `assets/` | ícone (`tools/make_icon.py` gera de novo) |
| `INSTALAR.bat`, `ABRIR.bat`, `engenheiro_setup.pyw` | instalador, abridor e launcher sem janela de CMD |
| `catalog/` | um arquivo por carro, montado por `tools/build_catalog.py` a partir de setups reais |
| `rules/` | regras por condição, pista e sessão; e `*.symptoms.json` com os sintomas |
| `tests/` | 82 testes, usando os seus setups como entrada |

Testes: `python -m unittest discover -s tests -t .`

## Limites conhecidos

- O catálogo só conhece os índices vistos em setups reais. Índice nunca visto vira **aviso**, não erro,
  e dar um passo para fora do observado (ex.: barra dianteira 1 para 0) pode cair fora da faixa do
  jogo. Com os `.VEH` do carro o app passa a saber a faixa e a bloquear.
- Várias regras de chuva e o conjunto de marchas de Le Mans usam índices vistos só no Oreca do ELMS.
  O gerador avisa cada um; confira no jogo.
- As regras de sintoma são iniciais. As marcadas "guia Coach Dave Academy" seguem o guia; as demais
  são hipóteses de engenharia a testar no jogo. A telemetria (fase 4) é que vai confirmar ou
  desmentir o sintoma.
- O setup base é tratado como o de corrida; o de qualy sai dele com a regra de sessão (hoje só o combustível).
- Em corrida você não consegue mexer em tudo; o catálogo ainda não diz o que pode ser ajustado dentro do carro.
- A janela e o instalador `.bat` foram escritos e testados só por simulação (os testes trocam os widgets por
  versões de mentira), sem rodar num Windows de verdade. Se algo não abrir ou não instalar, mande um print
  ou o `erro.log`.
- Ainda não existe telemetria nem voz.


**Pistas:** além das 15 conhecidas (com perfil e efeitos), toda subpasta da pasta de setups que não case com uma delas vira uma pista (ex.: Long Beach), sem perfil nem efeito de pista.

**Clair (engenheiro de corrida, sem IA):** aba **Engenheiro**. Lê a telemetria do LMU pela memória compartilhada oficial (`race/lmu_data.py`, o mesmo arquivo do Cockpit Pulse) e responde por cálculo, sem internet: quantas voltas faltam (prova por tempo, contando a volta da bandeirada e quando o líder geral cruza a linha, então vale também se você está uma volta atrás; prova por voltas também), quanto abastecer para ir até o fim (meia volta de reserva, avisa se não cabe num tanque), se o combustível dá, tempo restante, consumo e ritmo. Também calcula energia virtual dos hipercarros ("quanta energia...").
A média usa só voltas limpas (sem box, amarela, limitador ou reabastecimento); precisa de 2 para o combustível. Gasto de CPU mínimo: 2 consultas por segundo, só os campos necessários, e quando o jogo está fechado olha de novo a cada 5 s sem criar nada. A telemetria só liga quando você usa a aba. Ainda NÃO testado com o jogo real (só com leituras simuladas); a voz ainda não existe.

**Voz da Clair:** engrenagem > "Voz da Clair". Passo a passo: (1) baixar o modelo de voz em português (Vosk, 31 MB, uma vez; depois funciona offline), (2) "Aprender botão do volante" e apertar o botão que será o "falar" (lido direto pelo Windows, sem PowerToys/Sim Dash), (3) testar a voz no fone, e ligar a chave. Em prova: segura o botão, fala, solta; bipe ao começar e ao parar, resposta falada. Sem segunda tela, o que ela entendeu fica em `voz.log` (pasta de dados do app, `%APPDATA%\EngenheiroSetupLMU`). O reconhecimento é restrito às frases da Clair (`race/clair.py: PHRASES`) para acertar mais, e frases parecidas são aproximadas. Fora do botão não grava nem reconhece nada. NÃO testado com microfone, volante e jogo reais (só com simulações).

**Outras perguntas da Clair (sem IA):** posição (geral e na classe), diferença de tempo para o carro da frente e o de trás, temperatura dos pneus (média das 3 faixas de cada pneu, em °C, com o ideal do jogo) e dos freios. Só usam campos documentados da telemetria. O desgaste do pneu ficou de fora de propósito: não está claro se 1,0 significa pneu novo ou gasto.

**Revisão (2026-11-22):** corrigidos: volta nova no box herdava volta "limpa"; tempo de volta lido da volta errada quando o scoring atrasa; combustível/energia contavam a volta em andamento inteira (agora desconta a parte já feita e arredonda o abastecimento para cima); prova por voltas sem tempos de volta; microfone ficava aberto ao desligar a voz; fala em andamento não era cortada; download do modelo de voz cortado/corrompido; chave inválida do Gemini repetia 3 vezes; lista de pistas só atualizava ao reabrir; pacotes de voz agora são opcionais (`requirements-voz.txt`) e não impedem a instalação.

**Entendimento por IA na voz (segunda chance):** a Clair tenta primeiro, localmente e sem internet, entender a frase (inclui palavra solta: "combustível" dá um resumo). Se não entender, e se o provedor de IA for o Gemini com chave, o áudio vai ao Gemini (`ai/router.py`), que transcreve e ESCOLHE uma das perguntas que a Clair sabe; quem calcula é o código. Espera máxima de 6 s e sem repetição (na corrida não pode esperar); se a IA falhar, a Clair diz "não entendi". Bipe mais agudo = pediu ajuda à IA. Áudio custa ~32 tokens por segundo. NÃO verificado: o nome exato do campo de áudio no `generateContent` (a documentação só mostra o endpoint novo). Limitação: o reconhecimento local só aceita as frases da lista; fala fora da lista que o Vosk "encaixa" numa frase errada não aciona a IA.

**Voz, diagnóstico (2026-11-22):** o botão "Testar a voz no fone" agora diz o que aconteceu (qual voz o Windows usou, ou o erro) em vez de ficar mudo; o app acha o modelo Vosk mesmo se o zip trouxe uma pasta a mais, e quando não reconhece a pasta mostra o que há dentro dela.

**Teste de rádio:** "Clair, você está aí?", "teste de rádio", "alô", "me ouve" etc. são respondidos a qualquer momento, até com o jogo fechado ("Clair na escuta. Rádio ok. Ainda sem telemetria: o jogo não está aberto."). Funciona offline (está na lista de frases da voz).

## Diagnóstico da voz (quando o reconhecimento não funciona)
Engrenagem > "Voz da Clair" > **4. Diagnóstico completo**. Ele confere pacotes, volante/botão, microfone, modelo e pede que você fale
por 4 s ("quantas voltas faltam"), mostrando o volume gravado e o que o modelo ouviu (com e sem a lista de frases).
Tudo vai para `%APPDATA%\EngenheiroSetupLMU\voz.log` (junto com cada aperto/solta do botão, duração, volume e texto ouvido).
Se algo falhar, envie o `voz.log` e o `erro.log` dessa pasta.

## Gerar com IA
Na aba "Gerar setup": escreva (opcional) o que você quer e clique **Gerar com IA**. O app monta o setup normal (referência + regras de pista e
condição), a IA propõe até 3 refinamentos, o validador só deixa gravar o que é seguro e grava corrida + qualy. O resto vira dica no texto.
Pode demorar (a espera chega a 240 s com novas tentativas); o botão normal "Gerar corrida + qualy" continua funcionando sem IA.

## Voz baixa / sem resposta falada (correções após o primeiro log real)
- O áudio do microfone agora passa por um ganho automático (até 40x, pico em 70%) antes do reconhecimento; microfone mudo não é amplificado.
  Se ainda ouvir mal: Painel de Som > Gravação > seu microfone > Propriedades > Níveis, e suba o volume/reforço.
- A fala da Clair agora usa a voz do Windows (System.Speech) por um processo PowerShell sem janela; se falhar, cai para o pyttsx3 e registra o erro no voz.log.
  O botão "3. Testar a voz" registra o motor usado e a voz.

## IA analisando a telemetria (passo 3)
Se a Clair não reconhece a pergunta por regra (ex.: "por que meu pneu está esquentando?"), a IA recebe junto com o áudio um resumo dos dados
medidos (combustível, voltas, pneus, freios, posições, gaps) e responde em até 2 frases usando só esses números; se os dados não bastam, ela diz isso.
Só roda com a chave Gemini configurada e o jogo em tempo real. As perguntas calculáveis continuam sendo respondidas pelo app, sem IA.
O que a IA respondeu aparece no `voz.log` ("análise: ...").

## Análise em duas etapas e aprendizado da Clair
1. A IA recebe o áudio e um resumo dos dados. Se der para responder, responde (2 frases). Se faltar dado, ela pede **grupos** (pneus, freios, ritmo, combustível,
   energia, posição, tempo) e a Clair fala "Analisando.".
2. O app manda os grupos pedidos completos, já com pré-cálculos (médias frente/trás, diferença esquerda/direita, distância do ideal, tendência do ritmo,
   voltas de autonomia) e a IA faz a análise (espera até 30 s).
3. **Aprendizado:** a pergunta e os grupos que ela precisou ficam em `%APPDATA%\EngenheiroSetupLMU\clair_aprendizado.json`. Numa pergunta parecida
   os dados completos já vão na 1ª chamada (uma chamada só, mais rápido). Apagar o arquivo zera o que ele aprendeu. O app não reescreve o próprio código.
Só entram dados que o app já lê do jogo. Pressão e desgaste dos pneus, alturas etc. ainda não são lidos (precisa ampliar a leitura da telemetria).

## Contexto que a IA recebe
Toda chamada de análise leva o contexto fixo (Le Mans Ultimate, endurance, classes Hypercar/LMP2/LMGT3, como ler FE/FD/TE/TD) e, lidos do jogo,
`contexto`: pista, carro, classe, tipo de sessão, tempo decorrido e duração total (sessões por tempo; aproximada), limite de voltas, chuva e
temperaturas do ar e da pista. Perguntas prontas (voltas, abastecer...) continuam sem IA.

## Manual de engenharia, desgaste, pressão e clima
- **Manual (`knowledge/*.md`)**: critérios de engenharia (pneus, desgaste, freios, combustível/energia, estratégia, clima, ritmo) que o app entrega à IA
  junto com os dados: sempre o `base.md`, mais os temas dos dados pedidos e os das palavras da pergunta (primeira linha de cada arquivo: `palavras: ...`).
  Edite no Bloco de Notas para ajustar o que a Clair "sabe"; salvar basta. São critérios gerais de corrida, não números do LMU: revise com sua experiência.
- **Novos dados lidos do jogo**: pressão e composto dos pneus; desgaste (o app deduz o sentido do número pela variação desde o pneu novo do stint e estima
  o que resta; é aproximação, o jogo avisa que o desgaste não é proporcional à aderência); clima (chuva, umidade média/máxima da pista, céu, vento,
  aderência da borracha, hora do dia) e a **tendência** medida desde que o app abriu.
- **Previsão do tempo**: o jogo não entrega previsão ao app pela memória compartilhada; a Clair avisa isso e usa a tendência medida.

## Contexto de uma prova longa (diário) e como zerar
- A IA não tem memória entre uma pergunta e outra. Quem lembra é o **app**: um diário da corrida com fatos medidos (início da sessão, paradas no box com stints,
  melhor volta, chuva começou/parou, amarelas, mudanças de posição, troca de composto) e as últimas 8 perguntas/respostas da Clair. Um resumo vai a cada
  chamada da IA, que é instruída a não inventar o que não está ali. Limite de tamanho: 25 eventos e 6 stints por chamada.
- O diário é salvo em `%APPDATA%\EngenheiroSetupLMU\corrida_atual.json`; se o app fechar no meio da prova e você reabrir na **mesma** pista, carro e sessão, ele retoma.
- **Zera sozinho** numa nova sessão: o relógio do jogo volta, ou a pista/o carro mudam (duas corridas curtas seguidas já são tratadas assim).
- **Zerar na mão:** botão "Nova corrida (zerar)" na aba Engenheiro, ou por voz: "Clair, nova corrida" (ela pede "diga confirmar" e vale por 20 s).
  Só o reconhecimento local aciona esse comando; a IA não pode zerar. O que o app aprendeu sobre tipos de pergunta (clair_aprendizado.json) não é apagado.

## Eficiência: o que roda sem IA e o que mede a IA
- **Regras locais primeiro** (`race/diagnosis.py`): temperatura de pneus e freios agora vêm com um diagnóstico em regras (quente/frio, qual eixo força, equilíbrio de freio)
  e há a pergunta "desgaste". "Por que o pneu esquenta?" e "como está o freio?" são respondidos pelo app, na hora, sem IA. Limites ajustáveis no topo do arquivo.
  Perguntas sobre chuva, troca de pneu, pressão ou composto continuam indo para a IA.
- **Medição:** cada chamada da IA registra no `voz.log` o tempo e os tokens (entrada, saída, raciocínio, cache). Com esses números dá para otimizar com dados reais.
- O JSON enviado à IA vai compacto (sem espaços).

## Ajustes do primeiro teste real
- Diferença: "carro de trás" responde só o de trás, "carro da frente" só o da frente; "diferença" (sem dizer qual) dá os dois.
- Posição: só diz "na geral e na classe" quando há mais de uma classe na pista; com uma classe só, "Você é o 3º."
- Desgaste (e todas as respostas): sem siglas; "dianteiro esquerdo", "traseiro direito" etc. A IA é instruída a falar números e unidades por extenso.
- Clima/previsão: "previsão do tempo", "vai chover", "clima" agora respondem o clima (céu, chuva, pista, temperaturas, tendência) e avisam que o jogo não dá previsão. "Quanto tempo falta" continua sendo o cronômetro.
- Modelo de reserva: se o modelo da Gemini escolhido estiver sobrecarregado (erro 503), o app tenta UMA vez `gemini-3.5-flash-lite` (outra fila) antes de desistir; o `voz.log` avisa quando isso acontece. Troque o nome em `GEMINI_FALLBACK_MODEL` (`ai/backend.py`) se esse modelo não existir na sua conta.

## Repetir e escolher a voz
- **"Repete" / "pode repetir" / "de novo" / "não ouvi" / "o que você disse"**: a Clair fala de novo a última informação (a mesma frase, sem recalcular). Só o reconhecimento local aciona; repetir não troca a "última".
- **Voz da Clair**: em Configurações > Voz da Clair, "Atualizar vozes" lista as vozes instaladas no Windows (português primeiro); ao escolher, a Clair fala uma frase com ela e a escolha fica salva.
  Só aparecem vozes do tipo SAPI (as do Windows em Configurações > Hora e idioma > Fala > Adicionar vozes). As vozes "naturais" do Narrador não aparecem para programas.
- Correções do log real: pneus todos frios agora falam "Todos os pneus estão frios, abaixo do ideal. Aqueça com calma."; "voltas" sem volta limpa sua usa o ritmo do líder (com aviso);
  "qual o carro está trás" (reconhecimento falho) cai no carro de trás; decimais do desgaste com vírgula.

## Marcar pontos da corrida
- Durante a prova: **"Clair, marque"**, **"agora"**, **"marque esse ponto"**, **"marca aí"** ou **"anote"** marcam o ponto (volta e distância na volta). O Clair confirma: "Evento 3 marcado, curva 7."
- Depois (ou durante): **"qual o evento um"** (até o 30 por voz), **"quantos eventos você marcou"**, **"lista os eventos"**. Funciona mesmo sem o jogo em tempo real, desde que o LMU esteja aberto.
- **Número da curva:** o LMU não informa. Você ensina cada pista uma vez: no meio da curva diga **"esta é a curva cinco"**. O app guarda a distância em `curvas.json` (pasta de dados) e passa a reconhecer a curva num raio de 120 m. Sem esse mapa, o evento sai como "volta 5, 1230 metros depois da linha".
- **Zera** em outra corrida/sessão, mudança de pista ou carro, e ao **sair do LMU** (relógio do jogo parado por 30 s e nenhum processo do jogo). O mapa de curvas NÃO zera. As marcações ficam só na memória do app (fechar o app também apaga).
- Comandos locais: a IA não pode marcar nem apagar nada.

## Respostas curtas, treino e dados lidos
- As respostas da Clair são curtas de propósito (ex.: "Faltam 33 voltas.", "Pneus: dianteiros 90 e 91, traseiros 92 e 93. Ideal 92.").
- Treino, aquecimento e classificação sem limite de voltas respondem "Treino: sem limite de voltas." (abastecer e autonomia também não inventam um fim de prova).
- **O que o app lê**: diga "Clair, o que está faltando?" ou clique em **Ver dados lidos** (aba Clair). Aparece cada dado como LIDO / NÃO LIDO e o retrato completo vai para `dados_jogo.json`. Toda vez que a Clair diz "ainda não consigo", o `voz.log` registra quais dados o app não leu naquele momento.
- Se a IA falhar, a Clair diz "IA sem resposta" (em vez de "não entendi"): você sabe que o problema foi a rede/IA, não a sua fala.
- **Marcações**: ficam salvas em `marcacoes.json` e `marcacoes.txt` (Evento;Curva;Volta;Distancia_m;Pista), na pasta de dados do app. A sessão nova zera a lista em memória, mas o arquivo só é reescrito na próxima marcação; enquanto isso "quantos eventos" responde "Da sessão anterior: …".
