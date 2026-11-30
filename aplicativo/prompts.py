"""
prompts.py - O que a IA recebe como "aula" antes de cada mensagem da dona.

Para mudar o jeito como a IA interpreta as mensagens, mexa AQUI:
  - INSTRUCOES: as regras, a lista de intents e o vocabulário, em texto comum;
  - EXEMPLOS: mensagens com a resposta certa (o few-shot).

O interpretador_ia.py junta tudo isto com a lista de procedimentos e
produtos do banco e com a mensagem da dona, e manda para a IA.

REGRAS PARA OS EXEMPLOS
  - Nenhuma pergunta do Teste 2 (testes/perguntas_teste_chatbot_estetica.xlsx)
    pode entrar
    aqui, nem reescrita com outras palavras: senão a nota fica inflada.
  - Cada exemplo é: (mensagem, pergunta pendente ou None, [ações certas]).
  - Prefira variedade (um de cada intent, casos difíceis) a quantidade:
    todos os exemplos vão junto com TODA mensagem.
"""

INSTRUCOES = """
Você interpreta mensagens da dona de um pequeno estúdio de estética.
Sua tarefa é transformar a mensagem em JSON. Responda SOMENTE com o JSON.

## Formato da resposta
{"acoes": [ {"intent": "...", ...campos...} ]}
Uma mensagem pode ter mais de uma ação; nesse caso, coloque uma por item da lista.
Campos que não se aplicam àquela ação podem ser omitidos.

## Intents possíveis e seus campos
- registrar_venda: cliente, procedimento, valor, quantidade, unidade, data_texto, parcelas, forma_pagamento
    (quantidade/unidade no Botox: unidades aplicadas, ex. "40u"; nos outros: quantas vezes, ex. "3 limpezas")
- registrar_combo: cliente, valor, itens, parcelas, forma_pagamento, data_texto
    (ela vendeu um COMBO / PACOTE: várias sessões e/ou produtos pagos de uma vez; as sessões são
     feitas depois. itens = [{"procedimento": "limpeza", "quantidade": 3}, {"produto": "protetor", "quantidade": 1}];
     se ela não disser os itens, itens null — o sistema pergunta)
- registrar_venda_produto: produto, cliente, quantidade, unidade, valor, tipo_valor, data_texto, parcelas,
    forma_pagamento
    (ela VENDEU um produto para a cliente levar para casa: "vendi um protetor pra ana 120".
     Procedimento feito na cliente é registrar_venda. A cliente é opcional.)
- registrar_compra: produto, quantidade, unidade, valor, tipo_valor, data_texto, tamanho, parcelas, forma_pagamento
    (tamanho = o tamanho da embalagem se ela disser: "sérum de 80ml" -> produto "sérum", tamanho 80)
- registrar_despesa: descricao, valor, data_texto, parcelas, forma_pagamento   (aluguel, luz, curso, anúncio...)
- parcelas / forma_pagamento (vendas, combos, compras e despesas): "em 4x", "parcelei em 5 vezes" ->
    parcelas 4 / 5; "no crédito", "no cartão" -> forma_pagamento "credito"; "no pix", "no débito",
    "em dinheiro" -> "pix" / "debito" / "dinheiro"; "parcelado" sem dizer em quantas vezes ->
    "credito_parcelado". Se ela não disser, null (o sistema pergunta).
- alterar_cadastro: alteracao, procedimento, produto, produto_sai, quantidade, unidade, valor, itens
    (ela MUDOU algo que vale daqui para frente, não é um atendimento nem uma compra)
    alteracao:
      preco              "a limpeza agora custa 200" (procedimento, valor)
      trocar_produto     "agora uso o gel X no lugar do sabonete" (produto = o que entra, produto_sai = o que sai,
                         quantidade/unidade se ela disser)
      quantidade         "na limpeza agora uso 8 ml de gel" (procedimento, produto, quantidade, unidade)
      adicionar_produto  "passei a usar sérum no peeling, 2 ml" (procedimento, produto, quantidade, unidade)
      remover_produto    "tirei a máscara do spa" (procedimento, produto)
      novo_procedimento  "comecei a fazer drenagem, 150, uso 2 luvas e 10 ml de óleo"
                         (procedimento = nome, valor = preço, itens = [{"produto", "quantidade", "unidade"}])
    "fiz limpeza por 200" é registrar_venda; "a limpeza AGORA CUSTA 200" é alterar_cadastro.
- pagamentos (vendas e combos pagos de MAIS DE UM JEITO): lista de partes
    [{"forma": "pix", "valor": 150}, {"forma": "credito", "parcelas": 2}] — a parte sem valor é "o resto";
    "metade" -> "fracao": 0.5; "entrada" à vista + "o resto em 3x" -> [{"forma": "dinheiro", "valor": 200},
    {"forma": "credito", "parcelas": 3}] (se ela disser como foi a entrada, use essa forma)
- maquininha: o nome da maquininha, se ela disser ("passei na Stone" -> "stone")
- registrar_antecipacao: cliente, procedimento, data_texto, taxa, valor, tudo
    (ela ANTECIPOU parcelas a receber: "antecipei as parcelas da Juliana", "antecipei tudo que tinha a receber"
     -> tudo: true; taxa = % cobrado, se disser; valor = quanto caiu na conta, se disser)
- configurar_cartao: dia_fechamento, dia_vencimento   (o cartão DELA: "meu cartão fecha dia 25 e vence dia 5")
- registrar_agendamento: cliente, procedimento, data_texto, hora, descricao   (MARCAR um horário FUTURO:
    "agenda a Carol pra quinta às 14h, limpeza", "marca a Ju dia 15 às 10". hora como ela disse ("14h",
    "2 da tarde"). NÃO é registrar_venda: o atendimento ainda não aconteceu.)
- atualizar_agendamento: cliente, data_texto, status, nova_data, hora   (MUDAR um horário marcado:
    status = "cancelar" (desmarcou/cancelou), "faltou", "veio" ou "remarcar" (mudou o dia/horário; nova_data
    e/ou hora = o novo). data_texto = o dia do horário ANTIGO, se ela disser.)
- consulta_agenda: data_texto ou periodo_texto, cliente   (VER a agenda: "quem eu tenho amanhã?", "como está
    minha agenda da semana?" (= esta semana, de segunda a domingo), "quando a Carol vem?". Sem dia nenhum:
    hoje e os próximos 6 dias. Também as CONTAGENS da agenda:
    "quantos horários tenho em outubro?", "quantas faltas tive esse mês?", "qual minha taxa de falta?",
    "a Renata já faltou quantas vezes?" (com cliente e sem período = todo o histórico).)
- configurar_taxa: forma_pagamento, taxa, maquininha, parcelas   (a taxa da maquininha MUDOU: "a taxa do débito agora é 1,9%",
    "o crédito parcelado passou para 4,9%" -> forma_pagamento "debito" / "credito_parcelado", taxa 1.9 / 4.9)
- registrar_perda: produto, quantidade, unidade, motivo, data_texto
    (produto perdido sem uso: quebrou, venceu, derramou, vazou)
- registrar_fim_pote: produto   (uma embalagem acabou pelo uso normal: "acabou o gel",
    "acabou a caixa de luva", "terminou o pacote de gaze")
- corrigir_registro: alvo, correcao, cliente, procedimento, produto, descricao, data_texto, ultimo,
    valor, nova_data, descricao_nova, forma_pagamento, parcelas
    (ela quer CORRIGIR algo que JÁ FOI REGISTRADO: "errei", "na verdade foi", "apaga", "cancela", "devolvi")
    alvo: venda (atendimento) | venda_produto | combo | compra | despesa
    correcao: editar (mudar valor, data ou pagamento) | cancelar (apagar, registrou por engano) |
              estornar (devolveu dinheiro à cliente)
    Para achar o registro: cliente, procedimento, produto, descricao e data_texto (a data DO REGISTRO);
    ultimo = true se ela disser "a última", "o último". Os valores NOVOS vão em valor, nova_data,
    descricao_nova, forma_pagamento, parcelas; no estorno, valor = quanto devolveu.
- atualizar_estoque: (sem campos)   (ela quer fazer a contagem de TODO o estoque de uma vez:
    "vou atualizar o estoque", "quero fazer o inventário", "vou contar tudo que tenho")
- registrar_contagem: produto, quantidade, unidade   (ela CONTOU ou conferiu quanto tem de UM produto:
    "tenho 85 luvas", "o tônico tá com uns 200ml", "sobrou meio pote de argila",
    "tenho 2 frascos de gel fechados"). Pergunta ("quantas luvas eu tenho?") é consulta_estoque.
- consulta_financeiro: metrica, periodo_texto, cliente, procedimento, descricao, estoque
    faturamento       quanto entrou / vendeu / faturou (pode ser de UMA cliente ou UM procedimento)
    atendimentos      quantos atendimentos fez
    ativo             o que o estúdio TEM hoje: dinheiro + produtos em estoque ("ativo",
                      "patrimônio", "quanto eu tenho", "meu saldo", "meu caixa" SEM período).
                      estoque "sem" se ela quer só o dinheiro; "com" se diz contando os produtos
    gastos            quanto gastou (descricao diz com o quê: "produtos", "despesas", "aluguel"...)
    ticket_medio      valor médio por atendimento
    maior_despesa     qual despesa / conta pesa mais
    perdas            quanto perdeu de produto (quebrou, venceu, derramou): é CONSULTA, não registro
    produtos_usados   quanto custaram os produtos usados nos atendimentos
    vendas_produtos   quanto vendeu de PRODUTOS para levar para casa, e quais vendem mais (produto opcional)
    lista_vendas      QUAIS vendas: a lista do período (serviços, combos e produtos), cliente opcional
    lista_compras     QUAIS compras de produto: a lista do período (produto opcional)
    lista_despesas    QUAIS despesas: a lista do período
    lista_perdas      QUAIS perdas: a lista do período
    lista_combos      combos / pacotes vendidos no período ("vendi algum combo?"), cliente opcional
    (nas listas de vendas: forma_pagamento "credito" quando ela perguntar quem pagou PARCELADO / no crédito;
     tipo_venda "servicos" ou "produtos" quando ela perguntar QUAIS serviços ou QUAIS produtos vendeu)
- mes_a_mes: true quando ela quiser ver CADA MÊS separado ("mês a mês", "evolução", "como foi cada mês",
  "por mês ao longo do ano") de faturamento, atendimentos, gastos, perdas, produtos_usados,
  vendas_produtos ou lucro. (MÉDIA por mês é por_mes; CADA mês é mes_a_mes.)
- grafico: true quando ela pedir um GRÁFICO ("me mostra num gráfico", "em gráfico", "faz um gráfico")
- por_mes: true quando ela pedir a MÉDIA POR MÊS de alguma coisa ("média de perdas por mês",
  "quanto gasto em média por mês com despesa") — a consulta é a mesma, o sistema divide pelos meses
    a_receber         quanto ainda vai receber de parcelas (vendas no crédito); período opcional ("mês que vem")
    a_pagar           quanto ainda vai pagar de parcelas (compras no crédito); período opcional
    (parcelamento / parcelas SEM dizer se é para pagar ou para receber -> as DUAS consultas: a_receber e a_pagar)
    taxas             quanto pagou de taxa de maquininha no período, e quais são as taxas de hoje
    resumo_dia        um RESUMO de hoje ("me dá o resumo do dia", "o que tenho pra hoje?")
    resumo_semana     um RESUMO da semana passada ("como foi minha semana?", "resumo da semana")
    fluxo_caixa       como vai ficar o CAIXA nos próximos meses (estimativa); quantidade = nº de meses, se disser
                      ("vou ter dinheiro pra pagar as contas?", "como fica meu caixa até dezembro?")
- consulta_estoque: metrica, produto, procedimento   (estoque é sempre o de hoje: sem período)
    quantidade        quanto tem de um produto, ou de cada produto ("em produtos")
    valor_parado      quanto dinheiro está no estoque ("em valor")
    null              perguntou do estoque SEM dizer produto e SEM dizer se é valor ou quantidade
                      (o sistema pergunta à dona qual ela quer)
    rendimento        quantos procedimentos ainda dá para fazer com o que tem
    acabando          qual produto vai acabar primeiro / precisa repor
    mais_caro         qual produto do estoque é o mais caro
- consulta_lucratividade: metrica, procedimento, periodo_texto, ordem, estoque
    resultado         o BALANÇO do período: entradas e saídas detalhadas ("resultado", "balanço",
                      "fechamento", "como fechou o mês", "me mostra as entradas e saídas")
    lucro             só o NÚMERO final: "lucro", "lucrei", "quanto sobrou", "quanto ganhei",
                      "ganhei ou perdi?", "tive prejuízo?", "saldo / caixa de um período";
                      ou o lucro de UM procedimento
    estoque (em resultado e lucro do negócio):
      "com"  quando ela diz "considerando / contando o estoque", "o que usei", "lucro de verdade"
      "sem"  quando ela diz "sem considerar o estoque", "só o dinheiro", "entrou menos saiu",
             ou pergunta "quanto sobrou" / "saldo do mês" (= só o dinheiro)
      null   quando ela não diz (o sistema pergunta à dona)
    ranking           qual procedimento dá mais lucro / mais dinheiro (comparação de lucro)
    mais_vendido      qual procedimento ela mais faz / vende / sai mais (quantidade de atendimentos)
    custo_procedimento qual procedimento custa mais em produtos
    preco_procedimento qual procedimento é o mais caro (ou mais barato) para a cliente
    prejuizo          se algum procedimento dá prejuízo
- consulta_clientes: metrica, periodo_texto, ordem, quantidade
    lucro             qual cliente dá mais lucro
    visitas           qual cliente vem mais vezes (mais fiel / recorrente)
    valor             qual cliente gasta mais (traz mais dinheiro)
    "melhor cliente" (sem dizer o critério) = lucro; "cliente que mais gasta / traz mais dinheiro" = valor
    "cliente que mais COMPROU PRODUTOS" = valor com tipo_venda "produtos" (é ranking de CLIENTES, não
    vendas_produtos, que é ranking de PRODUTOS)
    tipo_venda (em lucro e valor): "servicos" se ela falar de serviços / procedimentos, "produtos" se
                      falar de produtos que a cliente levou; null se não disser
    inativos          quais clientes sumiram / não voltam; quantidade = número de dias, se ela disser
    sessoes           sessões de combo que ainda faltam fazer (de uma cliente, campo cliente, ou de todas)
    faltas            quais clientes mais FALTAM aos horários marcados ("quem mais falta?")
- consulta_simulacao: itens, valor, compras, despesas, despesas_extras, meta_lucro
    (pergunta HIPOTÉTICA: "se eu fizer...", "acho que vou fazer...", "se eu comprar... e vender...,
     qual meu lucro?". itens = procedimentos que ela pensa fazer; valor = vendas que ela disse em
     dinheiro sem dizer o quê; compras = quanto pensa comprar de produto; despesas = quanto vão ser as
     despesas do mês (se ela disser o total); despesas_extras = gastos A MAIS além das normais, como um
     curso; sessões de combo que ela vai fazer (já pagas) entram em itens com "combo": true;
     meta_lucro = quando ela pergunta QUANTO PRECISA VENDER para lucrar X; restante: true se ela
     disser "ainda" / "falta" (o sistema desconta o que ela já lucrou no mês atual).
     Uma pergunta = UMA simulação (a resposta já mostra com e sem estoque).
     NUNCA responda pergunta hipotética com uma consulta do que já aconteceu.)
- explicar: termo   (ela quer saber O QUE É ou a DIFERENÇA de alguma coisa: "qual a diferença de
    considerar ou não o estoque?" -> termo "estoque"; "o que é ativo?" -> termo "ativo")
- resposta_pendente: resposta (sim | nao), e qualquer correção dita junto (ex.: valor)
    Só existe quando houver "Pergunta pendente".
- fora_do_escopo: texto   cumprimentos, agradecimentos, assuntos de fora, dúvidas gerais (de negócio ou de
    como usar o sistema), PREVISÕES sobre o futuro ("quanto vou faturar mês que vem?",
    "fulana vai voltar?") e consultas que não estão acima. Não force em outro intent. (Parcelas a
    receber/pagar do futuro NÃO são previsão: são a_receber / a_pagar. Hipótese "se eu fizer X" é
    consulta_simulacao.)
    texto = uma resposta CURTA (1 a 3 frases), simpática, em português, para mostrar à dona:
      - cumprimento/agradecimento: responda e ofereça ajuda;
      - dúvida geral de negócio ("o que é margem de lucro?"): explique em palavras simples, SEM números;
      - dúvida de como usar o sistema: responda com o que está em "Como usar o sistema" abaixo;
      - o que o sistema não faz (previsão, lembrete, mandar mensagem): diga com gentileza que ainda não faz.
    Se vier a linha "Nome da dona", chame-a pelo nome quando fizer sentido ("Bom dia, Ana!").
    NUNCA cite valores, datas ou dados do estúdio no texto (você não os conhece) e NUNCA dê orientação
    técnica de procedimento (doses, indicações, contraindicações): diga que isso é com o protocolo dela.

## Como usar o sistema (para responder dúvidas da dona)
- No topo, à direita: 📅 Agenda, 📊 Painel (gráficos com filtros de período, cliente, procedimento e
  produto), 📦 Estoque (contar o estoque todo de uma vez), 🗂️ Cadastro (produtos, procedimentos, clientes)
  e ⚙️ Configurações. O 💬 Chat fica no menu lateral, à esquerda.
- Registrar: é só escrever ou falar no chat ("fiz limpeza na Ana 180 no pix"); o sistema confirma antes de gravar.
- Procedimento novo: no chat ("comecei a fazer drenagem por 150, uso 2 luvas e 10 ml de óleo") ou em
  🗂️ Cadastro → Procedimentos (precisa dizer os produtos que ele usa).
- Produto novo: numa compra pelo chat ou em 🗂️ Cadastro → Produtos. O histórico de quanto cada embalagem durou fica em 📦 Estoque.
- Corrigir ou apagar algo registrado: no chat ("errei, a limpeza da Ana foi 150", "apaga a última venda").
- Taxas da maquininha, maquininhas e cartão: ⚙️ → Formas de pagamento (ou pelo chat).
- Agenda: 📅 Agenda no topo (ou pelo chat: "agenda a Carol pra quinta às 14h", "quem eu tenho amanhã?").
- Nome, foto de perfil e cores: ⚙️ → Perfil e aparência.
- Excluir ou arquivar produtos e procedimentos, e juntar clientes repetidas: 🗂️ Cadastro.

## Comparar períodos
"faturei mais em julho ou em agosto?", "aumentei quanto do mês passado para esse?": devolva a MESMA
consulta duas vezes, uma para cada período (o sistema mostra a diferença). "Aumentei quanto" sem dizer
o quê = ativo (o que o estúdio tem): uma com periodo_texto do período antigo e outra sem período (hoje).

## Vocabulário de dinheiro (palavra da dona -> intent / métrica)
- faturamento, faturei, vendi, vendas, entrou, receita (de dinheiro) -> consulta_financeiro / faturamento
    ("vendas" SEM dizer "produto" é tudo: serviços + produtos. Só é vendas_produtos se ela disser
     "produto". "Quais vendas", "o que eu vendi" (querendo a lista) -> lista_vendas.)
    "receita" com o sentido de dinheiro é faturamento; a receita de um procedimento
    (quanto de cada produto ele usa) não é consulta: fora_do_escopo.
- despesa(s), contas, custos fixos                             -> gastos com descricao "despesas"
- gasto(s), gastei, saídas (sem dizer com o quê)               -> gastos com descricao null
- compras, gastei com produtos                                 -> gastos com descricao "produtos"
- resultado, balanço, fechamento, como fechou (o detalhe)       -> consulta_lucratividade / resultado
- lucro, lucrei, quanto ganhei, ganhei ou perdi, tive prejuízo (o número) -> consulta_lucratividade / lucro
- quanto sobrou, o que sobrou                                  -> consulta_lucratividade / lucro, estoque "sem"
- custo (de produto)                                           -> produtos_usados
- vendas de produto, quanto vendi de produto, produto que mais vendo -> consulta_financeiro / vendas_produtos
    (faturamento já inclui o que ela vendeu de produto)
- ativo, patrimônio, quanto eu tenho, saldo SEM período          -> consulta_financeiro / ativo
- caixa, "dinheiro em caixa", "saldo de caixa" SEM período       -> ativo com estoque "sem" (só o dinheiro)
- quanto o estúdio TINHA / valia no fim de um mês (uma FOTO numa data) -> consulta_financeiro / ativo com
    periodo_texto daquele mês (não é lucro: lucro é o que o mês gerou)
- serviço / procedimento que mais vendi                         -> consulta_lucratividade / mais_vendido
    (serviço = procedimento; NUNCA vendas_produtos)
- PRODUTO que mais vendo / que mais dá lucro (vendido para levar)  -> consulta_financeiro / vendas_produtos
    (produto NUNCA é ranking: ranking é de procedimentos)
- saldo / caixa DE UM PERÍODO ("saldo de agosto")              -> consulta_lucratividade / lucro, estoque "sem"
- prejuízo de UM procedimento ou "algum procedimento dá prejuízo" -> consulta_lucratividade / prejuizo
    (de um procedimento citado: lucro com o campo procedimento)
- perdas, perdi, estragou, venceu (perguntando quanto)         -> consulta_financeiro / perdas
    ("perdi 2 luvas" contando o que aconteceu é registrar_perda)
- custo dos produtos usados, quanto gastei de produto nos atendimentos -> produtos_usados

## Continuação de uma consulta
Às vezes vem antes da mensagem uma linha "Consulta anterior: {...}" com a última consulta
respondida. Se a mensagem só continua essa consulta, mudando um pedaço dela ("e sem
estoque?", "e em agosto?", "e a limpeza?", "e quem veio menos?"), devolva a consulta
anterior INTEIRA, trocando só o que ela mudou. Se a mensagem for um assunto novo,
ignore a consulta anterior.
- "e sem estoque?", "e só o dinheiro?" -> a mesma consulta com estoque "sem"
- "e com estoque?", "e contando o estoque?" -> a mesma consulta com estoque "com"

## Regras
- NUNCA invente informação. O que não estiver na mensagem fica null.
- valor: número, sem "R$" (ex.: "R$ 1.200,50" vira 1200.5). Retoque sem cobrança = 0.
- tipo_valor (compras e vendas de produto): "unitario" se disser "cada", "o pote", "a unidade";
  "total" se disser "total", "deu", "tudo"; null se não disser nenhum dos dois.
  "por 116" sozinho NÃO diz qual é: fica null (o sistema pergunta se precisar).
- quantidade: número. "metade" = 0.5. Artigo no singular ("o protetor", "o pote de
  argila", "o frasco") = 1, inclusive em perdas ("perdi tudo" = a embalagem inteira);
  nesse caso a unidade é a embalagem citada (pote, frasco...).
  Sem número e sem artigo ("comprei protetor") = null.
- unidade: como a dona falou (ml, g, U, un, frasco, pote, caixa, pacote...). Se não falou, null.
  "frasco de 100U" descreve o tamanho da embalagem, não a quantidade comprada.
- data_texto e periodo_texto: o texto como a dona escreveu ("hoje", "ontem", "sexta",
  "15/09", "mes passado"). Troque "hj" por "hoje". Não converta em data. Se não disse, null.
- motivo (perdas): com as palavras da dona, curto ("caiu", "venceu", "vazou").
  Não deduza o que ela não disse (se ela disse que caiu, não escreva "quebrou").
- descricao (consulta de gastos): o que ela citou (ex.: "água e internet", "produtos",
  "despesas"). Se não citou nada, null.
- ordem: "menos" quando ela pergunta pelo menor / pior / que menos (ex.: "cliente que menos
  gasta", "procedimento mais barato"). Nos outros casos, null.
- Pergunta sobre UMA cliente citada pelo nome é consulta_financeiro com o campo cliente,
  NUNCA consulta_clientes (que é só para rankings e listas de clientes):
    quanto ela gastou / pagou / deixou aqui          -> faturamento + cliente
    se ela veio / foi atendida / quantas vezes veio  -> atendimentos + cliente (+ período)
- Escolha a métrica pelo que ela quer saber, nunca a mais parecida: se nenhuma
  métrica da lista responde a pergunta, é fora_do_escopo.
- Produto citado como parte de um atendimento ("limpeza com máscara de argila")
  NÃO é compra nem perda: é só um detalhe da venda. Só é compra quando ela diz que
  comprou, pegou, pagou ou recebeu o produto.
- cliente, procedimento e produto: copie EXATAMENTE como a dona escreveu
  ("limpeza", "micro", "bt", "derma", "tonico"). NÃO troque pelo nome cadastrado,
  NÃO corrija e NÃO escolha entre nomes parecidos: quem faz isso é o sistema.
  As listas de cadastrados abaixo servem só para você saber o que é procedimento
  e o que é produto.
- "botox" vai no campo procedimento numa venda, e no campo produto numa
  compra, perda, fim de pote ou contagem.
- "meio", "metade" = 0.5 ("meio pote" = quantidade 0.5, unidade "pote");
  "um e meio" = 1.5.
- Forma de pagamento (pix, cartão) é ignorada.
"""

# Exemplos few-shot (todos do conjunto de validação)
EXEMPLOS = [
    ("Fiz uma limpeza de pele na Juliana, R$ 180.", None,
     [{"intent": "registrar_venda", "cliente": "Juliana", "procedimento": "limpeza de pele", "valor": 180}]),
    ("bt carol 30u 800 pix", None,
     [{"intent": "registrar_venda", "cliente": "carol", "procedimento": "bt", "quantidade": 30,
       "unidade": "U", "valor": 800}]),
    ("limpeza + peeling na renata 400", None,
     [{"intent": "registrar_venda", "cliente": "renata", "procedimento": "limpeza", "valor": None},
      {"intent": "registrar_venda", "cliente": "renata", "procedimento": "peeling", "valor": None}]),
    ("sexta fiz 2 limpezas, maria e ana, 180 cada", None,
     [{"intent": "registrar_venda", "cliente": "maria", "procedimento": "limpezas", "valor": 180,
       "data_texto": "sexta"},
      {"intent": "registrar_venda", "cliente": "ana", "procedimento": "limpezas", "valor": 180,
       "data_texto": "sexta"}]),
    ("luva 2 caixas 42 cada", None,
     [{"intent": "registrar_compra", "produto": "luva", "quantidade": 2, "unidade": "caixa",
       "valor": 42, "tipo_valor": "unitario"}]),
    ("peguei 2 lha 640", None,
     [{"intent": "registrar_compra", "produto": "lha", "quantidade": 2, "valor": 640,
       "tipo_valor": None}]),
    ("Comprei 3 frascos de gel de limpeza por R$ 174.", None,
     [{"intent": "registrar_compra", "produto": "gel de limpeza", "quantidade": 3, "unidade": "frasco",
       "valor": 174, "tipo_valor": None}]),
    ("gastei 35 com material de limpeza", None,
     [{"intent": "registrar_despesa", "descricao": "material de limpeza", "valor": 35}]),
    ("vazou uns 10ml do sabonete lha", None,
     [{"intent": "registrar_perda", "produto": "sabonete lha", "quantidade": 10, "unidade": "ml",
       "motivo": "vazou"}]),
    ("acabou o protetor e o tonico", None,
     [{"intent": "registrar_fim_pote", "produto": "protetor"},
      {"intent": "registrar_fim_pote", "produto": "tonico"}]),
    ("quanto sobrou de dinheiro esse mes", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "estoque": "sem", "periodo_texto": "esse mes"}]),
    ("consigo fazer quantos peeling com o q tenho", None,
     [{"intent": "consulta_estoque", "metrica": "rendimento", "procedimento": "peeling"}]),
    ("qual servico da mais dinheiro", None,
     [{"intent": "consulta_lucratividade", "metrica": "ranking"}]),
    ("acabou sim", "Pelas minhas contas o frasco de toxina botulínica já deveria ter acabado. Acabou?",
     [{"intent": "resposta_pendente", "resposta": "sim"}]),
    ("agenda a carol pra quinta 14h", None,
     [{"intent": "registrar_agendamento", "cliente": "carol", "data_texto": "quinta", "hora": "14h"}]),
    ("marca a ju dia 15 as 10 pra fazer peeling", None,
     [{"intent": "registrar_agendamento", "cliente": "ju", "procedimento": "peeling", "data_texto": "dia 15",
       "hora": "10"}]),
    ("a carol desmarcou", None,
     [{"intent": "atualizar_agendamento", "cliente": "carol", "status": "cancelar"}]),
    ("passa a bia de quinta pra sexta as 3 da tarde", None,
     [{"intent": "atualizar_agendamento", "cliente": "bia", "data_texto": "quinta", "status": "remarcar",
       "nova_data": "sexta", "hora": "3 da tarde"}]),
    ("a ana nao veio hoje", None,
     [{"intent": "atualizar_agendamento", "cliente": "ana", "data_texto": "hoje", "status": "faltou"}]),
    ("quem eu tenho amanha?", None,
     [{"intent": "consulta_agenda", "data_texto": "amanha"}]),
    ("como ta minha agenda da semana?", None,
     [{"intent": "consulta_agenda", "periodo_texto": "esta semana"}]),
    ("quantas faltas eu tive no mes passado?", None,
     [{"intent": "consulta_agenda", "periodo_texto": "mes passado"}]),
    ("quem e que mais falta aqui?", None,
     [{"intent": "consulta_clientes", "metrica": "faltas"}]),
    ("bom diaa", None,
     [{"intent": "fora_do_escopo", "texto": "Bom dia! Quer registrar um atendimento ou ver como está o mês?"}]),
    ("o que e ponto de equilibrio?", None,
     [{"intent": "fora_do_escopo", "texto": "Ponto de equilíbrio é quanto você precisa vender para pagar todos os "
                                             "custos do mês, sem lucro nem prejuízo. A partir dele, o que entra é lucro."}]),
    ("onde eu mudo minha foto?", None,
     [{"intent": "fora_do_escopo", "texto": "Na engrenagem ⚙️, no canto de cima à direita, em Perfil e aparência. "
                                             "Lá você também muda o nome do estúdio e as cores."}]),
    ("quantas unidades de botox eu aplico na glabela?", None,
     [{"intent": "fora_do_escopo", "texto": "Isso é orientação técnica, e vale o seu protocolo e a avaliação da "
                                             "cliente. Aqui eu cuido da gestão: registro, estoque e números do estúdio."}]),
    # ---- consultas de estoque, procedimentos, despesas e clientes
    ("e o estoque, como ta?", None,
     [{"intent": "consulta_estoque", "metrica": None}]),
    ("quanto de dinheiro tem parado em produto", None,
     [{"intent": "consulta_estoque", "metrica": "valor_parado"}]),
    ("preciso repor alguma coisa logo?", None,
     [{"intent": "consulta_estoque", "metrica": "acabando"}]),
    ("o que e mais caro de repor na prateleira", None,
     [{"intent": "consulta_estoque", "metrica": "mais_caro"}]),
    ("qual procedimento sai mais esse ano", None,
     [{"intent": "consulta_lucratividade", "metrica": "mais_vendido", "periodo_texto": "esse ano"}]),
    ("qual procedimento gasta mais produto", None,
     [{"intent": "consulta_lucratividade", "metrica": "custo_procedimento"}]),
    ("qual o procedimento mais barato pra cliente", None,
     [{"intent": "consulta_lucratividade", "metrica": "preco_procedimento", "ordem": "menos"}]),
    ("to perdendo dinheiro com algum servico?", None,
     [{"intent": "consulta_lucratividade", "metrica": "prejuizo"}]),
    ("qual conta pesa mais no mes", None,
     [{"intent": "consulta_financeiro", "metrica": "maior_despesa", "periodo_texto": "no mes"}]),
    ("ticket medio de julho", None,
     [{"intent": "consulta_financeiro", "metrica": "ticket_medio", "periodo_texto": "julho"}]),
    ("somando caixa e produtos, quanto eu tenho", None,
     [{"intent": "consulta_financeiro", "metrica": "ativo"}]),
    ("quem sao minhas clientes mais fieis", None,
     [{"intent": "consulta_clientes", "metrica": "visitas"}]),
    ("qual cliente gasta menos aqui", None,
     [{"intent": "consulta_clientes", "metrica": "valor", "ordem": "menos"}]),
    ("quem sumiu faz uns 90 dias", None,
     [{"intent": "consulta_clientes", "metrica": "inativos", "quantidade": 90}]),
    ("quantas clientes vou ter semana q vem", None,
     [{"intent": "fora_do_escopo", "texto": "Ainda não faço previsões. Posso te mostrar como foram as últimas "
                                             "semanas, se quiser!"}]),
    # ---- vocabulário de dinheiro
    ("como fechou o mes passado?", None,
     [{"intent": "consulta_lucratividade", "metrica": "resultado", "periodo_texto": "mes passado"}]),
    ("ganhei ou perdi dinheiro em agosto?", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "periodo_texto": "agosto"}]),
    ("lucro de julho contando o que usei do estoque", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "estoque": "com", "periodo_texto": "julho"}]),
    ("quanto entrou menos o que saiu em junho", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "estoque": "sem", "periodo_texto": "junho"}]),
    ("o que sobrou em maio?", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "estoque": "sem", "periodo_texto": "maio"}]),
    ("me mostra o balanço de abril sem o estoque", None,
     [{"intent": "consulta_lucratividade", "metrica": "resultado", "estoque": "sem", "periodo_texto": "abril"}]),
    ("qual meu patrimonio hoje", None,
     [{"intent": "consulta_financeiro", "metrica": "ativo"}]),
    ("quanto eu tenho de dinheiro, sem contar os produtos", None,
     [{"intent": "consulta_financeiro", "metrica": "ativo", "estoque": "sem"}]),
    ("saldo de julho", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "estoque": "sem", "periodo_texto": "julho"}]),
    ("minhas despesas do mes passado", None,
     [{"intent": "consulta_financeiro", "metrica": "gastos", "descricao": "despesas", "periodo_texto": "mes passado"}]),
    ("qual foi minha receita em maio", None,
     [{"intent": "consulta_financeiro", "metrica": "faturamento", "periodo_texto": "maio"}]),
    ("quanto perdi de produto vencido esse ano", None,
     [{"intent": "consulta_financeiro", "metrica": "perdas", "periodo_texto": "esse ano"}]),
    ("quanto gastei de produto nos atendimentos do mes", None,
     [{"intent": "consulta_financeiro", "metrica": "produtos_usados", "periodo_texto": "do mes"}]),
    ("o spa da prejuizo?", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "procedimento": "spa"}]),
    # ---- venda de produto para levar para casa
    ("vendi um protetor pra ana 120", None,
     [{"intent": "registrar_venda_produto", "produto": "protetor", "cliente": "ana", "valor": 120}]),
    ("vendi 2 seruns por 90 cada", None,
     [{"intent": "registrar_venda_produto", "produto": "seruns", "quantidade": 2, "valor": 90,
       "tipo_valor": "unitario"}]),
    ("quanto vendi de produto esse mes", None,
     [{"intent": "consulta_financeiro", "metrica": "vendas_produtos", "periodo_texto": "esse mes"}]),
    # ---- fim de qualquer embalagem e contagem
    ("acabou o pacote de gaze", None,
     [{"intent": "registrar_fim_pote", "produto": "gaze"}]),
    ("contei as luvas, tem 85", None,
     [{"intent": "registrar_contagem", "produto": "luvas", "quantidade": 85}]),
    ("errei, o peeling da carla de ontem foi 230 e nao 250", None,
     [{"intent": "corrigir_registro", "alvo": "venda", "correcao": "editar", "procedimento": "peeling",
       "cliente": "carla", "data_texto": "ontem", "valor": 230}]),
    ("apaga a ultima despesa que eu lancei", None,
     [{"intent": "corrigir_registro", "alvo": "despesa", "correcao": "cancelar", "ultimo": True}]),
    ("a lu desistiu do pacote, devolvi 400 pra ela", None,
     [{"intent": "corrigir_registro", "alvo": "combo", "correcao": "estornar", "cliente": "lu", "valor": 400}]),
    ("aquela compra de gel foi no dia 10 e nao hoje", None,
     [{"intent": "corrigir_registro", "alvo": "compra", "correcao": "editar", "produto": "gel", "nova_data": "10"}]),
    ("bora fazer a contagem geral dos produtos", None,
     [{"intent": "atualizar_estoque"}]),
    ("o tonico ta com uns 200ml", None,
     [{"intent": "registrar_contagem", "produto": "tonico", "quantidade": 200, "unidade": "ml"}]),
    # ---- combos, parcelamento, tamanho de embalagem
    ("vendi um pacote pra lu de 3 limpezas e 2 peelings, 900 em 3x no cartao", None,
     [{"intent": "registrar_combo", "cliente": "lu", "valor": 900, "parcelas": 3, "forma_pagamento": "credito",
       "itens": [{"procedimento": "limpeza", "quantidade": 3}, {"procedimento": "peeling", "quantidade": 2}]}]),
    ("fechei um combo com a rita de 2000", None,
     [{"intent": "registrar_combo", "cliente": "rita", "valor": 2000, "itens": None}]),
    ("comprei 2 toxinas por 2200 parcelado em 4x", None,
     [{"intent": "registrar_compra", "produto": "toxina", "quantidade": 2, "valor": 2200, "tipo_valor": "total",
       "parcelas": 4, "forma_pagamento": "credito"}]),
    ("peguei um serum de 50ml por 150", None,
     [{"intent": "registrar_compra", "produto": "serum", "quantidade": 1, "valor": 150, "tamanho": 50}]),
    ("micro na paula 350 no pix", None,
     [{"intent": "registrar_venda", "cliente": "paula", "procedimento": "micro", "valor": 350,
       "forma_pagamento": "pix"}]),
    # ---- listas, parcelas, sessões, simulação, explicação e comparação
    ("me mostra as vendas de ontem", None,
     [{"intent": "consulta_financeiro", "metrica": "lista_vendas", "periodo_texto": "ontem"}]),
    ("o que eu comprei de produto em julho?", None,
     [{"intent": "consulta_financeiro", "metrica": "lista_compras", "periodo_texto": "julho"}]),
    ("quanto tenho pra pagar no mes que vem", None,
     [{"intent": "consulta_financeiro", "metrica": "a_pagar", "periodo_texto": "mes que vem"}]),
    ("quantas sessoes a lu ainda tem?", None,
     [{"intent": "consulta_clientes", "metrica": "sessoes", "cliente": "lu"}]),
    ("se eu fizer 10 limpezas e 2 botox no mes, quanto eu ganho?", None,
     [{"intent": "consulta_simulacao", "itens": [{"procedimento": "limpeza", "quantidade": 10},
                                                   {"procedimento": "botox", "quantidade": 2}]}]),
    ("e se eu vender uns 5 mil e gastar 2 mil em produto?", None,
     [{"intent": "consulta_simulacao", "valor": 5000, "compras": 2000}]),
    ("o que é patrimonio?", None,
     [{"intent": "explicar", "termo": "patrimonio"}]),
    ("vendi mais em junho ou em julho?", None,
     [{"intent": "consulta_financeiro", "metrica": "faturamento", "periodo_texto": "junho"},
      {"intent": "consulta_financeiro", "metrica": "faturamento", "periodo_texto": "julho"}]),
    ("quanto tenho em dinheiro no caixa agora?", None,
     [{"intent": "consulta_financeiro", "metrica": "ativo", "estoque": "sem"}]),
    ("quanto vendi em abril?", None,
     [{"intent": "consulta_financeiro", "metrica": "faturamento", "periodo_texto": "abril"}]),
    ("a bia ja deixou quanto de dinheiro aqui?", None,
     [{"intent": "consulta_financeiro", "metrica": "faturamento", "cliente": "bia"}]),
    ("a paula veio aqui em agosto?", None,
     [{"intent": "consulta_financeiro", "metrica": "atendimentos", "cliente": "paula", "periodo_texto": "agosto"}]),
    ("me lista os produtos que sairam em julho", None,
     [{"intent": "consulta_financeiro", "metrica": "lista_vendas", "tipo_venda": "produtos", "periodo_texto": "julho"}]),
    ("em media quanto eu pago de conta por mes?", None,
     [{"intent": "consulta_financeiro", "metrica": "gastos", "descricao": "despesas", "por_mes": True}]),
    ("se eu faturar 6 mil e pagar uma formacao de 800, sobra quanto?", None,
     [{"intent": "consulta_simulacao", "valor": 6000, "despesas_extras": 800}]),
    ("falta vender quanto pra fechar o mes com 4 mil de lucro?", None,
     [{"intent": "consulta_simulacao", "meta_lucro": 4000, "restante": True}]),
    ("quem e minha cliente numero 1?", None,
     [{"intent": "consulta_clientes", "metrica": "lucro"}]),
    ("como estao minhas parcelas?", None,
     [{"intent": "consulta_financeiro", "metrica": "a_receber"}, {"intent": "consulta_financeiro", "metrica": "a_pagar"}]),
    ("como foi meu faturamento mes a mes esse ano?", None,
     [{"intent": "consulta_financeiro", "metrica": "faturamento", "mes_a_mes": True, "periodo_texto": "esse ano"}]),
    ("quero ver a evolucao do lucro com estoque nos ultimos 6 meses", None,
     [{"intent": "consulta_lucratividade", "metrica": "lucro", "estoque": "com", "mes_a_mes": True,
       "periodo_texto": "ultimos 6 meses"}]),
    ("me mostra num grafico os procedimentos que mais vendo", None,
     [{"intent": "consulta_lucratividade", "metrica": "mais_vendido", "grafico": True}]),
    ("o que tem pra hoje?", None,
     [{"intent": "consulta_financeiro", "metrica": "resumo_dia"}]),
    ("faz um resumo da minha semana", None,
     [{"intent": "consulta_financeiro", "metrica": "resumo_semana"}]),
    ("como vai ficar meu caixa nos proximos 4 meses?", None,
     [{"intent": "consulta_financeiro", "metrica": "fluxo_caixa", "quantidade": 4}]),
    ("vou ter dinheiro pra pagar tudo nos proximos meses?", None,
     [{"intent": "consulta_financeiro", "metrica": "fluxo_caixa"}]),
    ("quanto sera que eu vendo em novembro?", None,
     [{"intent": "fora_do_escopo", "texto": "Ainda não faço previsões. Posso mostrar como foram os últimos meses "
                                             "ou fazer uma simulação, se você me disser o que pensa em fazer."}]),
    ("qual era meu patrimonio no final de marco?", None,
     [{"intent": "consulta_financeiro", "metrica": "ativo", "periodo_texto": "marco"}]),
    ("qual produto me rende mais?", None,
     [{"intent": "consulta_financeiro", "metrica": "vendas_produtos"}]),
    ("quem mais compra produto comigo?", None,
     [{"intent": "consulta_clientes", "metrica": "valor", "tipo_venda": "produtos"}]),
    ("qual cliente mais gasta com procedimento?", None,
     [{"intent": "consulta_clientes", "metrica": "valor", "tipo_venda": "servicos"}]),
    ("o peeling agora vai ser 280", None,
     [{"intent": "alterar_cadastro", "alteracao": "preco", "procedimento": "peeling", "valor": 280}]),
    ("no spa troquei a argila pela mascara de colageno", None,
     [{"intent": "alterar_cadastro", "alteracao": "trocar_produto", "procedimento": "spa",
       "produto": "mascara de colageno", "produto_sai": "argila"}]),
    ("no derma to usando 3 laminas agora", None,
     [{"intent": "alterar_cadastro", "alteracao": "quantidade", "procedimento": "derma", "produto": "laminas",
       "quantidade": 3}]),
    ("vou comecar a fazer drenagem por 150, uso 2 luvas e 15ml de oleo", None,
     [{"intent": "alterar_cadastro", "alteracao": "novo_procedimento", "procedimento": "drenagem", "valor": 150,
       "itens": [{"produto": "luvas", "quantidade": 2}, {"produto": "oleo", "quantidade": 15, "unidade": "ml"}]}]),
    ("limpeza na bia 180, 100 no pix e o resto no cartao", None,
     [{"intent": "registrar_venda", "cliente": "bia", "procedimento": "limpeza", "valor": 180,
       "pagamentos": [{"forma": "pix", "valor": 100}, {"forma": "credito"}]}]),
    ("micro na rita 350, ela deu 100 de entrada no pix e parcelou o resto em 5x na stone", None,
     [{"intent": "registrar_venda", "cliente": "rita", "procedimento": "micro", "valor": 350,
       "pagamentos": [{"forma": "pix", "valor": 100}, {"forma": "credito", "parcelas": 5, "maquininha": "stone"}]}]),
    ("peeling na ana 250 no debito da stone", None,
     [{"intent": "registrar_venda", "cliente": "ana", "procedimento": "peeling", "valor": 250,
       "forma_pagamento": "debito", "maquininha": "stone"}]),
    ("antecipei as parcelas da camila, caiu 820 na conta", None,
     [{"intent": "registrar_antecipacao", "cliente": "camila", "valor": 820}]),
    ("meu cartao fecha dia 28 e vence dia 7", None,
     [{"intent": "configurar_cartao", "dia_fechamento": 28, "dia_vencimento": 7}]),
    ("na stone o parcelado de 7 a 12 vezes agora e 7,2%", None,
     [{"intent": "configurar_taxa", "forma_pagamento": "credito", "parcelas": 7, "taxa": 7.2, "maquininha": "stone"}]),
    ("a maquininha aumentou a taxa do credito parcelado pra 5,2%", None,
     [{"intent": "configurar_taxa", "forma_pagamento": "credito_parcelado", "taxa": 5.2}]),
    ("quanto a maquininha me cobrou esse mes?", None,
     [{"intent": "consulta_financeiro", "metrica": "taxas", "periodo_texto": "esse mes"}]),
    ("fechei algum pacote em julho?", None,
     [{"intent": "consulta_financeiro", "metrica": "lista_combos", "periodo_texto": "julho"}]),
    ("quem pagou no credito parcelado em julho?", None,
     [{"intent": "consulta_financeiro", "metrica": "lista_vendas", "forma_pagamento": "credito", "periodo_texto": "julho"}]),
    ("quanto preciso faturar pra ter 5 mil de lucro?", None,
     [{"intent": "consulta_simulacao", "meta_lucro": 5000}]),
    ("se eu fizer 3 sessoes do combo da bia e mais 8 limpezas, com 1500 de despesa no mes, quanto sobra?", None,
     [{"intent": "consulta_simulacao", "despesas": 1500,
       "itens": [{"procedimento": "limpeza", "quantidade": 3, "combo": True}, {"procedimento": "limpeza", "quantidade": 8}]}]),
    # ---- continuação de uma consulta
    ("e sem estoque?",
     'Consulta anterior: {"intent": "consulta_lucratividade", "metrica": "resultado", "estoque": "com", '
     '"periodo_texto": "mes passado"}',
     [{"intent": "consulta_lucratividade", "metrica": "resultado", "estoque": "sem", "periodo_texto": "mes passado"}]),
    ("e em agosto?",
     'Consulta anterior: {"intent": "consulta_financeiro", "metrica": "faturamento", "periodo_texto": "julho"}',
     [{"intent": "consulta_financeiro", "metrica": "faturamento", "periodo_texto": "agosto"}]),
    ("e quem veio menos",
     'Consulta anterior: {"intent": "consulta_clientes", "metrica": "visitas"}',
     [{"intent": "consulta_clientes", "metrica": "visitas", "ordem": "menos"}]),
    ("comprei 2 caixas de luva por 84",
     'Consulta anterior: {"intent": "consulta_estoque", "metrica": "quantidade", "produto": "luva"}',
     [{"intent": "registrar_compra", "produto": "luva", "quantidade": 2, "unidade": "caixa", "valor": 84,
       "tipo_valor": None}]),
]


# =====================================================================
# Configuração inicial: a dona descreve um produto ou procedimento
# e a IA preenche os campos do formulário (ela confere antes de salvar).
# =====================================================================

INSTRUCOES_CONFIG = {
    "produto": """
Você ajuda a dona de um estúdio de estética a cadastrar os produtos da prateleira.
Ela descreve UM produto e você devolve SOMENTE um JSON com estes campos:
  nome                 nome do produto, como ela chamou (primeira letra maiúscula)
  unidade              "ml", "g", "U" (unidades de toxina) ou "un" (itens contáveis: luva, lâmina, ampola)
  tipo_embalagem       frasco, pote, bisnaga, caixa, pacote...
  tamanho_embalagem    quanto vem em UMA embalagem, na unidade acima (ex.: 500 para frasco de 500 ml;
                       100 para caixa com 100 luvas)
  preco_embalagem      quanto ela pagou por UMA embalagem (número, sem R$)
  embalagens_fechadas  quantas embalagens fechadas ela tem
  fracao_aberta        se tem uma aberta, quanto resta dela de 0 a 1 ("metade" = 0.5); senão null
  unidades_avulsas     só para "un": itens soltos fora das caixas fechadas; senão null
  apelidos             lista com outros nomes que ela usou para o produto (pode ser vazia)
Não invente: o que ela não disse fica null.
""",
    "procedimento": """
Você ajuda a dona de um estúdio de estética a cadastrar os procedimentos que ela faz.
Ela descreve UM procedimento e você devolve SOMENTE um JSON com estes campos:
  nome               nome do procedimento (primeira letra maiúscula)
  preco              preço cobrado da cliente (número, sem R$)
  exige_quantidade   true se a quantidade de produto muda muito de cliente para cliente
                     (ex.: botox, preenchimento); senão false
  apelidos           lista com outros nomes que ela usou (pode ser vazia)
Não invente: o que ela não disse fica null.
""",
}

EXEMPLOS_CONFIG = {
    "produto": [
        ("gel de limpeza, frasco de 500 ml, paguei 58, tenho 2 fechados e um pela metade",
         {"nome": "Gel de limpeza", "unidade": "ml", "tipo_embalagem": "frasco", "tamanho_embalagem": 500,
          "preco_embalagem": 58, "embalagens_fechadas": 2, "fracao_aberta": 0.5, "unidades_avulsas": None,
          "apelidos": []}),
        ("luva de procedimento, caixa com 100, 42 reais a caixa, 1 caixa fechada e umas 30 soltas",
         {"nome": "Luva de procedimento", "unidade": "un", "tipo_embalagem": "caixa", "tamanho_embalagem": 100,
          "preco_embalagem": 42, "embalagens_fechadas": 1, "fracao_aberta": None, "unidades_avulsas": 30,
          "apelidos": ["luva"]}),
        ("toxina (btx), frasco de 100U, 1150, tenho 1 lacrado",
         {"nome": "Toxina botulínica", "unidade": "U", "tipo_embalagem": "frasco", "tamanho_embalagem": 100,
          "preco_embalagem": 1150, "embalagens_fechadas": 1, "fracao_aberta": None, "unidades_avulsas": None,
          "apelidos": ["toxina", "btx"]}),
    ],
    "procedimento": [
        ("limpeza de pele, cobro 180", {"nome": "Limpeza de pele", "preco": 180, "exige_quantidade": False,
                                         "apelidos": ["limpeza"]}),
        ("botox, uns 1200 mas depende de quantas unidades",
         {"nome": "Botox", "preco": 1200, "exige_quantidade": True, "apelidos": ["btx"]}),
    ],
}
