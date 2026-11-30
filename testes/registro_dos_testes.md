# Registro dos testes

Este arquivo guarda o histórico de como o sistema foi testado e corrigido, rodada por rodada (abaixo).

## Os testes que existem hoje

| Teste | Comando | O que confere |
|---|---|---|
| **Teste 1 — motor de regras** | `python -m testes.teste_motor` | todas as contas por SQL independente (153 conferências) + as regras e as telas (`test_sistema.py`) |
| **Teste 2 — perguntas e respostas** | `python -m testes.teste_perguntas` (com IA) ou `--sem-ia` | 221 perguntas escritas por outra IA a partir do banco de demonstração e do guia do sistema |

## Números das avaliações antigas (os arquivos foram removidos na limpeza de outubro de 2026)

Antes do Teste 2, a IA era avaliada com conjuntos escritos por nós, comparando o pedido entendido com um
gabarito (intenção, campos, mensagens 100% certas). Os arquivos (mensagens_*.csv, avaliar_ia.py, o catálogo e
os scripts de repetição) saíram para deixar a pasta de testes enxuta; os resultados ficam aqui.

| Conjunto | Mensagens | Intenção | Mensagens 100% certas | F1 dos campos | Observação |
|---|---|---|---|---|---|
| validação (exemplos de ajuste) | 96–118 | 97,8% → 99,0% | 87,5% → 90,6% | 0,96 | usado para ajustar o prompt: otimista |
| conversas reais (3 conversas da dupla, 11 por voz) | 46 | 98,1% | 82,6% | 0,94–0,96 | usadas também para corrigir o sistema |
| teste antigo (nunca usado para ajustar) | 70 | 95,9% | 74,3% | 0,94 | parte da queda era gabarito sem forma de pagamento |
| 52 perguntas da dupla | 52 | 100% (v2) → 90,4% → corrigido | 88,5% | 1,00 | a queda revelou que previsões deixaram de ser recusadas |
| catálogo pelo sistema inteiro | 89 → 101 | — | 89/89 e 101/101 responderam | — | "respondeu" não era "respondeu certo" |
| contraste das cores (navegador) | 5 temas × 5 páginas | — | 0 textos abaixo de 4,5:1 | — | medição WCAG no Chromium |

---

## Registro das rodadas de teste com conversas reais

Cada rodada: uma conversa no app (texto ou voz), exportada pelo menu lateral, analisada e corrigida.
Os erros são classificados pela camada onde está a correção: **IA** (prompt), **motor** (regras e contas)
ou **tela** (como a resposta aparece). As mensagens corrigidas entram em `mensagens_conversa.csv`
(gabarito) e são repetidas com `python -m testes.repetir_conversa <arquivo>`.

| Rodada | Arquivo | Mensagens da dona | Com problema | IA | Motor / falta recurso | Tela | Depois da correção |
|---|---|---|---|---|---|---|---|
| 1 | conversa_2026-09-23_1421.md | 20 | 11 | 7 | 6 | 2 | IA entendeu 19 de 19 na repetição |
| 2 | conversa_2026-09-23_2247.md | 13 (11 por voz) | 7 | 5 | 5 | 2 | a repetir |
| 3 | catálogo (o_que_perguntar_ao_chat.xlsx) | 89 frases, automático | 2 não souberam responder | 2 | 0 | 0 | 89 de 89 responderam |
| 4 | conversa_2026-09-29_0138.md | 16 | 7 | 3 | 3 | 4 | repetição: 12 de 13; as 2 diferenças eram frases ambíguas |

## Rodada 1 (23/09, 14h21)
Principais erros: a IA "grudava" na consulta anterior (serviço virava produto); "registrou em 4x?" virou
nome de cliente; pergunta hipotética respondida com o número real; listas, simulação e comparação não
existiam; "caixa" mostrava dinheiro + estoque. Correções: contexto só em continuações, validação de nome,
listas, simulação, comparação, glossário, combos, parcelamento, tamanho de embalagem.

## Rodada 2 (23/09, 22h47) — primeira rodada com voz
Anotação da dupla: "confunde procedimento/serviço com produto"; "não considera serviços de pacotes pagos
de uma vez e feitos depois"; "confundiu lucro com faturamento e não simulou quanto vender para lucrar 7 mil".
Erros: ranking de clientes sem separar serviços e produtos; "produto que mais dá lucro" virou ranking de
procedimentos; "vendi algum combo?" mostrou todas as vendas; "quem pagou parcelado?" procurou parcelas
futuras; simulação ignorou as sessões de combo, somou as despesas informadas à média e saiu duplicada;
"quanto vender para lucrar 7 mil" tratou 7 mil como venda; "1 atendimentos".
Correções: clientes por serviços ou produtos, lista de combos, filtro de vendas no crédito, sessões de
combo e despesas do mês na simulação, meta de lucro, ações repetidas respondidas uma vez, plural.
A voz transcreveu bem as 11 mensagens faladas.

## Rodada 3 — catálogo inteiro, automático (testar_catalogo.py)
89 frases de exemplo da planilha, uma a uma, com a IA de verdade: 87 tiveram resposta, pergunta ou
confirmação (98%). As 2 que falharam eram perguntas sobre UMA cliente ("quanto a Renata já gastou?",
"atendi a Camila no mês passado?"): a IA mandou para o ranking de clientes (métrica inválida) ou para
fora do escopo. Correção: a validação troca consulta de clientes com nome de cliente para
faturamento/atendimentos daquela cliente, e o prompt ganhou uma regra e dois exemplos (com outras
palavras). Pendente: conferir, na planilha de resultado, se as 87 respostas estão CERTAS.

## Rodada 4 (29/09, 01h38)
A IA entendeu quase tudo; os problemas eram de recurso ou de texto. "O igor veio?" (cliente que não
existe) respondia "0 atendimentos"; "quais produtos / quais serviços vendi" mostravam a lista com tudo;
"média de perdas por mês" mostrava o total; "quanto preciso vender AINDA para lucrar 5k" ignorava o que
já tinha sido feito no mês; "quantos combos" respondia "Sim: ..."; o "Entendi" das sessões dizia
"(quem mais)"; clientes com R$ 0 (sessões de combo) apareciam sem explicação.
Correções: aviso de cliente não encontrada (com sugestão de nome parecido), lista de vendas só de
serviços ou só de produtos, média por mês para qualquer consulta de número, meta que ainda falta no
mês, e os ajustes de texto.

Repetição da rodada 4: a IA acertou 12 de 13 mensagens com gabarito. "Quem é minha melhor cliente?" deu
lucro na conversa original e valor na repetição; "quanto tem de parcelamento ainda?" deu a pagar e depois
a receber. Não são erros claros: as frases são ambíguas e o modelo varia entre execuções. Decisão:
"melhor cliente" sem critério = lucro; "parcelamento" sem dizer pagar/receber = mostra as duas coisas.

Avaliação campo a campo das conversas (46 mensagens): 98,1% de intenção, 78,3% de mensagens 100% certas,
F1 0,93. Os erros eram de três tipos. (1) IA: não marcou o "ainda" da meta; pôs "curso de 1000" como
despesa do mês em vez de despesa a mais; confundiu "cliente que mais comprou produtos" com ranking de
produtos; repetiu a mesma simulação. Correção: regras de segurança no código ("ainda/falta" e
"curso/a mais" corrigem o JSON mesmo que a IA erre), regra e exemplo no prompt. (2) Avaliador rigoroso
demais: itens com outras palavras ("limpezas"/"limpeza") e "crédito parcelado" = "crédito" contavam
como erro; ações repetidas contavam duas vezes. Correção: comparar os itens pelo que o motor entende.
(3) Gabarito: duas mensagens em que o sistema DEVE perguntar estavam marcadas como "não deve".
Achado real no caminho: o motor não reconhecia "piling" como Peeling. Correção: a busca de nomes
compara também pela pronúncia ("piling" = "peeling").

## Auditoria das contas (testes/auditoria_contas.py)
Cada consulta calculada de dois jeitos, pelo motor e por SQL escrito do zero, no banco de demonstração:
108 conferências, 108 iguais (dinheiro em 4 períodos, caixa, ativo, patrimônio, parcelas, listas, combos,
lucro de cada procedimento, prejuízo, rankings de clientes, estoque de cada produto, rendimento, dias até
acabar, simulação e meta). Ressalva: a auditoria prova que o código segue as regras; não prova que as
regras estão bem definidas (isso depende do julgamento da dona e do piloto).
Achado de apresentação: lucro negativo aparecia sem explicação, e "− R$ -327,66 de produtos usados"
(frasco que rendeu mais e devolveu custo) confundia. Correção: resposta explica o motivo do negativo e
mostra a devolução como "+ R$ ... de correção dos frascos".

## Inventário completo (atualizar o estoque de uma vez)
Pergunta da dupla: a dona precisa avisar 100% do que acaba e do que quebra? Não: vendas, compras e
despesas precisam ser registradas sempre; o resto é estimado e se corrige. Para corrigir tudo de uma vez,
foi criada a tela "Atualizar estoque" (também pelo chat: "vou atualizar o estoque"): ela preenche só o que
mudou, vê as diferenças e confirma. A diferença entra como "correção de inventário", separada dos
produtos usados, para não parecer custo do mês; os frascos corrigidos saem do histórico usado para ML.
Lembrete nos primeiros 7 dias do mês. Auditoria das contas: continua 108 de 108.

## Melhorias do chat — Etapa 1: corrigir, apagar e estornar registros
"Errei, o peeling da Carla foi 230", "apaga a última despesa", "a Lu desistiu do pacote, devolvi 400",
"a compra de gel foi no dia 10". O sistema acha o registro (pergunta qual, se houver vários), mostra o
antes e o depois e pede confirmação. Apagar desfaz os efeitos (estoque volta, parcelas e taxa somem; se
a embalagem já tinha acabado, o custo fica); devolução reduz o faturamento e sai do caixa; toda correção
fica num histórico de alterações. Compra: mudar o valor refaz a compra (recalcula o custo médio) e só é
possível se o produto ainda estiver no estoque; mudar data ou pagamento é sempre possível.
Auditoria ampliada: aplica correções numa cópia do banco e confere de novo — 114 de 114.

## Conversa mais natural e gráficos
Pedido da dupla: as respostas estavam "robotizadas" (o "🔎 Entendi" em destaque, o mesmo molde sempre)
e os botões com texto longo ficavam espremidos. Mudanças: (1) o "Entendi" virou uma linha pequena embaixo
da resposta (continua na conversa exportada); (2) botões com texto longo ficam um embaixo do outro, na
largura toda; (3) respostas de consulta reescritas pelo LLM de forma natural, com uma TRAVA: a versão
reescrita não pode ter nenhum número que não esteja na resposta do motor, nem perder um valor em R$ —
senão, aparece a resposta original (chave "Respostas naturais" no menu; a original vai na exportação);
(4) gráficos de barras verticais: botão "Ver em gráfico" em rankings, comparações e parcelas; gráfico
direto quando ela pede ou na consulta nova "mês a mês".

## Melhorias do chat — Etapa 2: pagamentos
Cadastro de maquininhas (várias; uma padrão), cada uma com débito, crédito à vista e FAIXAS do parcelado
(ex.: 2–6x, 7–12x); as taxas antigas viraram a maquininha padrão. Pagamento dividido e entrada + parcelas
(cada parte com a sua taxa e parcelas; botão "Dividido" na pergunta de pagamento). Cartão da dona: na
primeira compra no crédito o sistema pergunta fechamento e vencimento; as parcelas caem na fatura certa.
Antecipação: as parcelas futuras entram hoje e a taxa vira despesa, ligada a cada venda.
A auditoria pegou um erro real: apagar uma venda cujas parcelas foram antecipadas deixava a taxa da
antecipação lançada (a taxa era uma despesa única, sem vínculo). Correção: a taxa passou a ser ligada a
cada venda. Auditoria: 114 de 114, com venda dividida, débito com taxa e antecipação no cenário.

## Bateria completa (depois da Etapa 2) — validação
97,8% de intenção, 87,5% de mensagens 100% certas, F1 0,96. Separação dos erros:
- Avaliador rígido: "Perguntas a mais 14/27" contava a pergunta OBRIGATÓRIA de forma de pagamento;
  "metade no pix" (fração) × "R$ 100 no pix" (valor) e "crédito à vista" com/sem parcelas=1 contavam
  como diferentes. Correção: perguntas obrigatórias não contam; pagamentos comparados pelo valor de cada
  parte; parcelas 1 = sem parcelas.
- Erro da IA: "cancela a venda do protetor" ia como venda de procedimento. Regra de segurança: correção de
  "venda" com produto e sem procedimento vira venda de produto.
- Achado real: "vendi 2 séruns" — o motor não reconhecia plurais do português. Correção: a busca de nomes
  tenta o singular ("séruns" → sérum, "loções" → loção, "protetores" → protetor).
As demais perguntas do motor nesses registros eram legítimas (cliente com nome repetido, sessão de combo,
"cada ou total?", "em quantas vezes?").

## Bateria completa (depois da Etapa 2) — conversas, teste antigo e catálogo
- Motor: 183 de 183. Conversas (46): intenção 98,1%, 100% certas 82,6%, F1 0,94.
- Teste antigo (70): intenção 95,9%, 100% certas 74,3%, F1 0,94. Parte da queda era GABARITO VELHO: ele
  foi escrito antes do campo forma_pagamento existir ("limpeza na ju 180 pix"); em 30/09 a forma foi
  acrescentada nas 3 mensagens que a citam (T02, T03, T62) — só atualização de rótulo, o sistema não foi
  ajustado para o teste. Datas: "hoje" em branco passou a contar como certo (o sistema assume hoje).
  Erro real encontrado: "ontem fiz peeling..." podia ir sem a data (gravaria como hoje). Regra de
  segurança: se a frase de um registro diz ontem/anteontem/dia da semana e a IA não trouxe, o sistema preenche.
- Catálogo (101 frases): todas com resposta. Lendo o "Entendi" de cada uma: "quanto o estúdio tinha no fim
  de julho" ia como lucro (regra + exemplo no prompt: é o ativo naquela data); "quais clientes vieram" ia
  como número de atendimentos (regra de segurança: vira a lista de clientes); o "Entendi" não mostrava o
  filtro de produto nem o "só no crédito" (corrigido).
- 52 perguntas da dupla: não rodou (a confirmação SIM não foi digitada).
Observação: o teste antigo já foi rodado várias vezes; ele não foi usado para ajustar o prompt, mas para
uma medida realmente "nova" o ideal é um conjunto de frases que ninguém viu.

## Bateria completa — 52 perguntas da dupla
Intenção 90,4% (antes, na versão 2: 100%), 100% certas 88,5%; campos perfeitos (F1 1,00) sempre que a
intenção estava certa. Regressão encontrada: perguntas de PREVISÃO ("quanto vou faturar no mês que vem?",
"quantos botox vou fazer em outubro?", "quanta toxina preciso comprar pro próximo mês?") passaram a ser
mandadas para consultas normais em vez de recusadas — efeito colateral de agora existirem consultas
legítimas sobre o futuro (parcelas "do mês que vem"). Risco: responder "R$ 0,00" para um mês que ainda não
aconteceu. Correção: regra de segurança no motor (período inteiramente no futuro, exceto parcelas, vira
um aviso de que é previsão e sugere o mês a mês ou a simulação) e um exemplo de previsão no prompt.
Lição para o relatório: acrescentar recursos novos ao prompt pode piorar o que já funcionava; por isso
cada rodada roda TODOS os conjuntos, não só o do recurso novo.

## Melhorias do chat — Etapa 3: despesas fixas e caixa previsto
Despesas fixas (aluguel, internet, contador...) cadastradas pelo chat ("meu aluguel é 1200 todo dia 5") ou
na aba 6 da Configuração. No dia do vencimento, o chat PERGUNTA antes de lançar (Sim / outro valor / Ainda
não; "ainda não" pergunta de novo no dia seguinte). Se ela lança a despesa por conta própria, a fixa do
mês não pergunta. Achado no teste do app: cadastrar como fixa uma conta que JÁ tinha sido lançada no mês
fazia o sistema perguntar e lançar em dobro — corrigido (ao cadastrar, confere as despesas do mês).
Caixa previsto ("como vai ficar meu caixa nos próximos 3 meses?"): estimativa mês a mês com parcelas a
receber/pagar, despesas fixas (ou a média, se não houver fixas) e a média de vendas à vista e compras dos
últimos 3 meses; tabela, gráfico e alerta quando fica negativo. Auditoria: 118 de 118.

## Melhorias do chat — Etapa 4: resumos
Resumo do dia: ao abrir o chat, uma vez por dia e só se houver novidade (ontem, parcelas que entram ou saem
hoje, produtos que acabam em até 7 dias, clientes atrasadas no próprio ritmo — entre 1,5× e 3× o intervalo
de sempre, com pelo menos 2 visitas; às segundas, as sessões de combo em aberto). Resumo da semana: às
segundas, faturamento, atendimentos e lucro da semana passada comparados com a anterior, o procedimento
mais feito e a cliente que mais veio. Os dois também sob pedido. Chave no menu para desligar.
Ajustes vistos no teste do app: "ontem: R$ 0,00 vendidos" (era sessão de combo) passou a dizer isso;
"a cada 34.5" virou "a cada 34 dias"; "+0%" virou "igual à semana anterior".

## Painel
Pedido da dupla: tirar os gráficos da conversa e ter uma página de painel com filtros. Nova página
"📊 Painel": filtros de período (este mês, mês passado, últimos 3/6/12 meses, este ano, tudo ou datas),
cliente, procedimento e produto; 6 números com a variação em relação ao período anterior (faturamento,
lucro, custo dos produtos, despesas, atendimentos, ticket médio); gráficos de barras (faturamento, lucro,
custo e despesas por mês; faturamento e margem por procedimento; clientes que mais gastaram; produtos que
mais custaram; caixa previsto). Com filtro, as despesas fixas não se dividem: o painel mostra a MARGEM
(receita − custo dos produtos) e avisa. No chat, os gráficos saíram: as respostas que cabem num gráfico
ganham o botão "📊 Ver no painel", que abre a página já com os filtros da pergunta.
Auditoria: o painel sem filtro bate com o faturamento e o lucro por SQL independente.

## Polimento para a versão final e perfil
Saíram do menu lateral as ferramentas de teste ("Testar sem IA", "Consultas novas (sem IA)") e a linha do
modelo de IA; ficaram só os dados (demonstração ou meu estúdio), as páginas (Chat, Painel, Atualizar
estoque, Configuração) e "Limpar conversa". As chaves "Respostas naturais" e "Resumo do dia" foram para a
Configuração e passaram a ser salvas no banco. A exportação da conversa foi para a aba "Suporte".
Perfil e aparência (primeira aba da Configuração): nome da dona (saudação "Boa tarde, Ana!"), nome do
estabelecimento (título do chat, do menu e da aba do navegador), foto da dona (nas mensagens dela e no
menu), logomarca (nas respostas do sistema, no lugar do robô) e cores (Claro, Rosa, Lilás, Verde, Escuro).

## Cores legíveis em todos os temas
Pedido da dupla: algumas combinações de cores deixavam o texto difícil de ler. Medição pela WCAG (mínimo
4,5:1 para texto normal). Antes: botão verde 3,4; botão do Escuro 2,9; legendas 3,5; e o próprio tema
padrão do Streamlit (Claro) falhava (botão vermelho 3,3, legendas 3,5). Mudanças: (1) cores em
aplicativo/temas.py, todas as combinações com contraste ≥ 5,6, e a letra dos botões escolhida
automaticamente (branca ou escura); (2) todo elemento com fundo próprio (botões, avisos, listas, campos,
abas) recebe fundo e cor do tema; (3) gráficos com as cores do tema; (4) o Claro virou tema próprio.
Achados só com o navegador de verdade (fotos e medição automática do contraste de cada texto na tela):
a regra da bolinha marcada pintava o TEXTO da opção; a da chave liga/desliga também; o Streamlit deixa as
legendas 60% transparentes. Resultado final: 0 textos abaixo de 4,5 nos 5 temas, nas 4 páginas.
Ferramentas: teste automático de contraste (test_regras.py) e o medidor no navegador (testes/medir_contraste.py).
Também: os 6 números do painel passaram para 3 por linha (lado a lado ficavam cortados).

## Navegação no topo
A navegação saiu do menu lateral e foi para o topo da página: 💬 Chat, 📊 Painel, 📦 Estoque e 🗂️ Cadastro
(ícone + nome) e ⚙️ (só o ícone, à direita), com a página aberta destacada. A antiga Configuração foi
dividida em Cadastro (produtos, procedimentos, o que cada um usa, histórico das embalagens) e
Configurações (perfil e aparência, formas de pagamento, despesas fixas, suporte). A chave "Respostas
naturais (IA)" saiu: a reescrita fica sempre ligada, com a trava dos números. Na primeira versão da barra
os botões ficavam cortados ("💬 C...") em colunas fixas; passaram a uma linha com botões do tamanho do
texto e um espaço elástico antes da engrenagem. Contraste conferido de novo no navegador: tudo ≥ 4,5.

## Menos risco, menos tokens: a IA conversa só fora do contexto
Decisão da dupla: a reescrita das respostas de consulta pelo LLM saiu (risco de trocar mês ou nome, que a
trava de números não pega, e uma chamada a mais por consulta). No lugar: (1) as frases das consultas mais
comuns foram reescritas à mão num tom mais conversado, com 2 ou 3 variações sorteadas (os números vêm sempre
do motor: zero risco e zero token); (2) a IA responde só as mensagens fora do contexto do estúdio ("bom dia",
"o que é margem de lucro?", "onde mudo minha foto?", "quantas unidades de botox na glabela?") NA MESMA
chamada da interpretação, no campo "texto", com uma trava: se tiver valor, dado do estúdio ou orientação
técnica de procedimento, a resposta é descartada e aparece a mensagem padrão. O prompt ganhou um trecho
curto de "como usar o sistema" para as dúvidas de uso. O avaliador ignora o texto livre (não tem gabarito).

## Estoque e cadastro mais simples, tela larga — e uma quebra que os testes não pegavam
Pedidos da dupla: a contagem do estoque não tinha botão de salvar, "o sistema acha" era confuso, a tabela
precisava rolar para o lado, "quanto sobra na aberta" e "itens soltos" ninguém entendia, o cadastro
mostrava "Press Enter to submit form", painel com espaço vazio, ícones das tabelas escuros no fundo escuro.
Mudanças: contagem com Produto · Situação (🔴🟡🟢, quanto tempo dura) · No sistema hoje · Fechadas ·
Aberta (Não tem / Cheia / Mais da metade / Metade / Menos da metade / Quase vazia), todos os produtos sem
rolagem, os que acabam primeiro no topo, e "💾 Salvar contagem" sempre visível; cadastro de produto sem
formulário (embalagem em lista, a embalagem aberta na mesma escala, "unidade avulsa" no lugar de "itens
soltos", campos alinhados); tela larga para Painel/Estoque/Cadastro (o chat continua centralizado);
gráficos maiores; ícones das tabelas com o contraste do tema; exportar conversa de volta ao menu lateral;
venda de pote pelo tamanho real do pote que saiu (potes de tamanhos diferentes na prateleira).
Quebra encontrada nas fotos: ao tirar a reescrita do LLM, um corte no código apagou também 8 funções da
tela (gráficos, botões das perguntas, resumo do dia, pergunta das despesas fixas) — o Painel e o Chat
davam erro, e os 204 testes do motor passavam porque nenhum abria a tela. As funções foram recuperadas de
uma cópia intacta, e foi criado test_telas.py, que abre cada página e falha se der erro (conferido: ele
pega exatamente essa quebra). Contraste conferido de novo: 0 textos abaixo de 4,5.

## Contagem do estoque: a embalagem aberta em três estados
A coluna "Aberta" mostrava "Como está" (não dizia nada). Agora mostra o estado que o sistema estima, numa
escala que dá para ver na prateleira: Quase cheia (80% ou mais; ao escolher, vale 90%), Metade (40% a 60%;
vale 50%), Quase acabando (20% ou menos; vale 10%) e Não tem aberta. Para mostrar a estimativa, cada valor
vai para o estado mais próximo (≥ 70% quase cheia; 30–70% metade; < 30% quase acabando). Só conta como
mudança o que ela trocar. A coluna "No sistema hoje" saiu; entrou "Total hoje" (em ml, g ou un).
O cadastro de produto usa a mesma escala.

## Identidade visual: foto da dona no menu e logo do chatbot
A foto da dona no topo do menu ficou maior (140 px), redonda e centralizada, com o nome do estabelecimento e
a saudação centralizados embaixo. A logo do chatbot passou a ser qualquer imagem (JPG, JPEG, PNG ou WEBP,
qualquer nome; a mais recente) salva na pasta logo/ do projeto: vira a foto do chatbot e o ícone da aba.
Prioridade: logomarca do estúdio da dona (⚙️) > logo do sistema (pasta logo/) > ✨. A caixa de digitar do
chat passou a ter a mesma largura da conversa.

## Fotos e nome da dona
Correção de um mal-entendido: a "logomarca do estabelecimento" enviada pelo ⚙️ tinha prioridade sobre a logo
do sistema. Agora: a foto de perfil da dona (um envio só, em ⚙️) aparece no menu e nas mensagens dela; a foto
do chatbot é SÓ a imagem da pasta logo/ do projeto (aceita também .jfif, como o Windows costuma salvar JPEG).
O ⚙️ mostra qual logo foi encontrada e o caminho exato da pasta. O nome da dona vai para a IA (uma linha a
mais na mensagem), para a conversa livre chamá-la pelo nome, e cerca de 1 em cada 3 respostas de consulta
começa pelo nome ("Ana, você faturou...").

## Ajustes finais de tela
- Título das caixas recolhíveis (ex.: "⭐ Maquininha (padrão)") ficava escuro com letra escura sem o mouse
  em cima, no computador da dupla. Não foi possível reproduzir aqui (navegador em modo escuro, tema "Dark"
  do Streamlit, caixas abertas, fechadas e clicadas: tudo legível), então o ponto foi blindado: o título
  recebe fundo e letra do tema em todos os estados (normal, foco, clicado; com o mouse, a cor do menu).
  Além disso, .streamlit/config.toml fixa o tema-base claro do Streamlit e esconde o menu de opções dele
  (troca de tema e "Deploy"), para que só valham as cores do ⚙️.
- O quadro "Logo do chatbot" saiu do ⚙️ (a logo é parte do programa, na pasta logo/).
- O "Histórico das embalagens" saiu do 🗂️ Cadastro e foi para o 📦 Estoque (abas Contagem e Histórico).

## Agenda, marca e assinatura
Agenda manual (sem robô): marcar ("agenda a Carol pra quinta às 14h, limpeza"), consultar ("quem eu tenho
amanhã?"), desmarcar, remarcar e registrar falta, pelo chat ou pela página 📅 Agenda (✅ Veio · ❌ Faltou ·
🗑️ Desmarcar). As datas olham para a frente ("quinta" = a próxima quinta). Avisa conflito de horário.
O atendimento de uma cliente agendada no dia marca o horário como "veio" sozinho; o resumo do dia mostra a
agenda de hoje e os horários antigos sem resposta. Os horários com veio/faltou são exatamente os dados de
uma das ideias de ML do início do projeto: prever a chance de uma cliente faltar.
O gabarito da pergunta Q39 ("Marca a Juliana pra sexta às 14h") passou de fora_do_escopo para
registrar_agendamento, porque o recurso passou a existir.
Achados nos testes: a normalização de texto tirava a barra de "10/01" e os dois-pontos de "14:00" — as datas
e as horas da agenda passaram a ser lidas do texto original.
Identidade: a logo (pasta logo/) aparece como marca no topo, à esquerda; os botões ficam agrupados à direita;
o chat ficou mais largo; "developed by JVLP" no fim do menu lateral.

## Agenda de demonstração e ajustes de layout
O banco de demonstração ganhou agenda (banco/codigo/gerar_agenda_ficticia.py, também chamado pelo gerador
geral): cada um dos 277 atendimentos virou um horário "veio"; 53 faltas e 15 desmarcações com padrão
realista (clientes novas, muita antecedência, quem já faltou, segunda/sábado); 63 horários para hoje e os
próximos ~2 meses pelo ritmo de cada cliente; 2 horários de ontem sem resposta. Taxa de falta: 16,2%.
A auditoria pegou um erro real: apagar uma venda de cliente agendada falhava (o horário apontava para a
venda). Correção: o horário se desliga da venda e volta a "sem resposta".
Layout: o botão do Chat saiu da barra de cima e foi para o menu lateral (largo, no lugar da assinatura);
"developed by JVLP" foi para o rodapé do menu; a logo ficou ~5x maior (250 px) e mais para cima.

## Simplificações pedidas pela dupla
- Maquininhas: as faixas "de X até Y parcelas" confundiam. Agora: débito, crédito à vista e uma linha por
  número de parcelas (2x a 12x) com a taxa de cada uma (como os apps das maquininhas mostram), mais o atalho
  "mesma taxa para todas". Pelo chat continua valendo "a taxa da Stone em 10x é 7%".
- Despesas fixas saíram (só o aluguel é fixo de verdade; água e luz variam): a aba, a pergunta no topo do
  chat, o cadastro pelo chat e o item do resumo. O caixa previsto usa a média das despesas dos últimos meses.
  Saíram também os 4 testes do recurso e as 2 frases dele na validação.
- A logo grande do topo saiu (a logo fica só como foto do chatbot).
- Assinatura "developed by jvlp" em letra manuscrita (Dancing Script; sem internet, Segoe Script), em
  minúsculas, no pé do menu lateral.

## Excluir cadastros (com cuidado com o histórico)
Antes só dava para remover a foto de perfil. Regra adotada: o que tem histórico não é apagado (o lucro dos
meses passados mudaria) — é ARQUIVADO: some das listas, do chat e da contagem, e o histórico continua.
- Maquininha: exclui (as vendas antigas guardam a taxa que pagaram); não exclui a única; se era a padrão,
  outra vira padrão.
- Produto: sem uso → exclui de vez; com uso → arquiva (o estoque que sobrou sai como correção de inventário
  e ele sai das receitas dos procedimentos); dá para reativar.
- Procedimento: sem atendimentos/combos/horários → exclui; senão, arquiva; dá para reativar.
- Clientes (aba nova no Cadastro): lista com atendimentos, última visita e faltas; renomear; juntar
  repetidas ("Carol" + "Carol Lima": todo o histórico vai para uma); excluir só quem não tem histórico.
Toda exclusão pede confirmação. Achados: (1) uma segunda entrada "produtos" na lista de colunas novas teria
apagado a coluna dos potes de tamanho diferente — juntadas; (2) arquivar apagando os apelidos perdia nomes
como "gel" ao reativar — agora os apelidos ficam e a busca de nomes ignora os arquivados; (3) o ranking de
lucro e o preço por procedimento continuam mostrando arquivados nos períodos em que foram feitos.

## Limpeza da pasta
Descompactar uma versão nova "por cima" substitui os arquivos, mas não apaga os que deixaram de existir.
Inventário da versão atual: todos os arquivos têm uso, exceto testes/perguntas_do_app.xlsx (a planilha
original das 52 perguntas, já transformada em mensagens_teste_perguntas.csv e no catálogo) — saiu.
Novo: limpar_pasta.py compara a pasta com a lista oficial da versão; sem opção só mostra as sobras; com
--mover leva as sobras para _lixeira/<data e hora>/ (reversível) e apaga os caches do Python. Nunca mexe no
banco real, .env, .venv, logo/, conversas exportadas, resultados dos testes e registro de uso.

## Teste 2 — perguntas e respostas geradas por outra IA (221 perguntas)
A outra IA recebeu o guia do sistema (PDF) e o banco de demonstração, e calculou as respostas por script.
Sinal de que entendeu as regras: chegou ao mesmo lucro histórico do sistema (R$ 41.669,47, mesma identidade).
Rodada SEM IA (o pedido certo de cada pergunta + o sistema real), para separar erro de conta de erro de
interpretação: 130 de 166 (78,3%) na primeira rodada → 153 de 166 (92,2%) depois das correções.
Defeitos reais encontrados e corrigidos:
- toda consulta de agenda pelo chat respondia "Não entendi" (a tela recusava consulta sem métrica) — grave;
- "luz" não achava a despesa "energia elétrica" (sinônimos de despesas);
- "a receber em outubro" entendia outubro de 2025 (parcelas olham para a frente);
- média por mês contava meses por dias ÷ 30,44 (jun–ago = 3,02 meses): agora pelo calendário;
- "quanto o estúdio tem sem contar o estoque" esquecia as parcelas a receber;
- o resumo do dia não mostrava o que já foi feito hoje;
- faltavam as contagens da agenda (horários, faltas, taxa de falta, quem mais falta).
Diferenças de regra (o guia não especificava; os dois jeitos são defensáveis): combos no faturamento/lucro
por procedimento (sistema: por sessão feita; outra IA: na venda), média por mês com mês incompleto (8,77 ×
9), resumo da semana (passada × atual), margem usada nas metas (14% × 14,9%).
Limitações do sistema: simulação de botox com nº de unidades; despesas filtradas por forma de pagamento.

## Pasta de testes enxuta: dois testes finais
A pasta testes/ passou de 15 arquivos (e uma subpasta) para 5: teste_motor.py (Teste 1), test_sistema.py
(regras e telas, rodado pelo Teste 1), teste_perguntas.py (Teste 2), a planilha das perguntas da outra IA e
este registro. O Teste 1 ganhou as contas que a auditoria não conferia (médias pelo calendário, mês a mês,
comparação, resumos do dia e da semana, lista de perdas, painel com filtro, agenda e taxa de falta, ritmo das
clientes, taxas da maquininha, antecipação): 124 → 153 conferências, todas OK.
Achado de método: 27 das 221 perguntas do Teste 2 são iguais (10) ou muito parecidas (17) a exemplos do prompt
— o guia em PDF usou frases do prompt como exemplos, e a outra IA aproveitou. Nelas a IA "já viu a resposta".
O Teste 2 marca essas perguntas e mostra também a NOTA LIMPA, sem elas (sem IA: 134 de 147, 91,2%).

## Teste 2 com IA — primeira rodada
TOTAL 187 de 215 (87,0%); NOTA LIMPA 161 de 188 (85,6%). Por categoria: consulta 110/122, lista 15/17,
simulação 8/13, agenda 10/14, ambígua 10/11, fora 9/10, registro 25/28.
Das 28 falhas, 12 falham também sem IA (diferenças de regra e limitações) e 16 só com IA. Corrigido a partir
delas: agenda com nome repetido ("quando a Maria vem?") mostrava a agenda geral em silêncio — agora pergunta
qual (e avisa se o nome não existe); a confirmação do crédito passou a mostrar o valor de cada parcela
("3x de R$ 400,00"); "agenda da semana" = esta semana (seg–dom); o conferidor tratava como "valores do
estúdio" o exemplo em R$ de uma explicação (💡). Erro de interpretação da IA: "tenho 85 luvas" entendido como
pergunta, e não como contagem.

## Correções a partir das falhas "só com IA" do Teste 2
Regras de segurança depois da IA (valem para qualquer frase com o padrão, com testes simulando o erro da IA
e conferindo que não mexem quando a IA acerta): "tenho 85 luvas" = contagem; ano escrito ("agosto de 2025")
entra no período; "de março até agosto" = o período inteiro; "aumentei quanto..." sem dizer o quê =
faturamento; "dura até quando / quando acaba" = quando vai acabar; "o que eu fiz hoje" e "quais despesas/
compras/vendas" = a lista; "e se eu fizer..." numa simulação substitui a anterior; "quando a X vem/volta" e
"a X faltou quantas vezes" = a agenda dela.
ATENÇÃO para o relatório: estas correções foram feitas olhando as perguntas do Teste 2, então a nota OFICIAL
continua sendo a da primeira rodada com IA (nota limpa 85,6%). Uma nova rodada com as mesmas perguntas mediria
o sistema já ajustado a elas; para uma medida honesta depois das correções, é preciso um lote novo de perguntas.

## Duas diferenças de regra resolvidas
- Metas: a parte que "vai em produto" passou a incluir as perdas (e a correção de inventário), como o lucro
  já faz — 13,9% → 14,9%. P149 e P150 passaram a bater com a outra IA.
- "Como foi minha semana?" no meio da semana: mostra a semana atual até agora e a passada completa. P122 bate.
- Mantidas como estão (escolha documentada): combos por procedimento contam por sessão feita; a média por mês
  usa a fração do mês em andamento; "quanto ainda falta" conta as despesas que ainda devem vir no mês.
Sem IA: 153 → 156 de 166 (94,0%); nota limpa 93,2%.
