# Estado e pendências (atualizado em 2026-12-01)

## Funciona (confirmado pelo dono em testes reais)
- Voz ponta a ponta: botão do volante, microfone, resposta no fone.
- Respostas locais: voltas, tempo, combustível, pneus, freios, posição, gaps, desgaste, ritmo, sessão.
- Marcar eventos e consultar quantidade. Escolha de voz do Windows. Modelo de reserva da IA (1,8 a 3 s no log).

## Não testado ainda
- Repetir a última resposta, "o que está faltando", botão *Ver dados lidos*, lista de marcações salva em arquivo (consultar depois da sessão mudar).
- Zerar ao fechar o LMU (depende do nome do processo).
- "Quantas voltas faltam" em outras provas.
- Troca do nome para Clair (reconhecimento do nome pelo Vosk: variantes em `clair.NAMES`).

## Quebrado / prioridade 1
**Gerar com IA, Analisar com IA e ajuste por pergunta não funcionam no PC do dono.** Causa desconhecida.
- O fluxo completo roda com IA simulada e dados reais dos carros (gera e grava).
- Só 4 carros têm setup de referência; para os outros o app para antes da IA com "Use 'Ensinar com um setup meu'". Ferrari 499P e 296 GT3 não têm referência de chuva.
- Falhas reais de IA no log: sobrecarga (503) e timeout do modelo principal; o modelo leve respondeu.
- Próximo passo: o dono roda **Testar IA** (aba Gerar setup) e **Gerar com IA** com um carro que tenha referência, e envia o texto da tela e o `voz.log`. Linhas úteis: "IA: o modelo X respondeu erro N", "Gerar com IA falhou", "teste da IA".

## Ideias não pedidas ainda
- Exportar marcações para CSV por prova; importar lista de curvas por pista.
- Voz offline mais natural (Piper).
- Ensinar mais carros (libera gerar e diagnosticar para eles).

## Histórico resumido
Voz funcionando (ganho automático, PowerShell/System.Speech) -> IA em 2 etapas com aprendizado -> diário e contexto de prova longa -> marcações e mapa de curvas -> respostas curtas, treino sem limite de voltas, cobertura de dados -> renomeada para Clair.
