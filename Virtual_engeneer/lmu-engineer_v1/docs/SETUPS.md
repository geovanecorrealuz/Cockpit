# Setups (módulos 1 e 2)

## Montagem do setup (módulo 1)
1. Referência do carro e da condição (`seeds/`, via `CarStore.seed_for`).
2. Regras de pista (`rules/track_effects.json`): só se o sentido do índice estiver provado; cada efeito é tudo-ou-nada.
3. Regras de condição e sessão (`rules/<carro>.json`); a qualificação sai da corrida (hoje só muda combustível).
4. Opcional: refinamentos da IA (ver `IA.md`).
Grava `*_Race_claude.svm` e `*_Quali_claude.svm`; nome existente vira `_v2`, `_v3`.

Carros com referência hoje: Cadillac V-Series.R, Ferrari 499P (só seco), Oreca 07 (WEC), Ferrari 296 GT3 ELMS (só seco), de 41 listados. Para os outros: "Ensinar com um setup meu" (`engine/learn.py`) lê `.svm` do usuário, soma ao catálogo e prova sentidos de índice; cópias em `aprendido/`.

## Diagnóstico (módulo 2)
Dez sintomas (`rules/symptoms.json`): subesterço e sobresterço (entrada, meio, saída), travar dianteira/traseira, bater o fundo, instabilidade em alta. Cada sugestão traz motivo, fonte, mudança exata e o que conferir.

Graus de certeza do sentido do índice:
| Grau | Aplica sozinho? |
| --- | --- |
| `label` (rótulos dos setups do usuário) | Sim |
| `documented` (guia publicado) | Sim |
| `confirmed` (usuário confirmou) | Sim |
| `inferred` | Só com "Permitir suposições" |
| `unknown` | Não, só instrução manual |

Freio: rótulo frente:trás; índice maior = mais freio atrás (`label`). TC: número maior atua mais (`documented`); corrija com `config --confirm-direction TractionControlMapSetting=less_intervention` se o jogo mostrar o contrário.

## Limites
Índice nunca visto em setup real vira aviso; um passo fora do observado pode sair da faixa do jogo. Regras de chuva e conjunto de marchas de Le Mans usam índices vistos só no Oreca do ELMS. Regras de sintoma sem a marca "guia Coach Dave Academy" são hipóteses de engenharia a testar.
