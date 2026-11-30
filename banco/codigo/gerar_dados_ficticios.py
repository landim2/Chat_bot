"""
gerar_dados_ficticios.py - Preenche o banco com dados inventados.

Simula 12 meses de funcionamento do estúdio: clientes que voltam de tempos
em tempos, vendas dos 6 procedimentos, consumo de produtos (com a lógica de
potes), compras de reposição, perdas e despesas mensais.

Tudo é gravado PELO MOTOR DE REGRAS (regras_e_calculos.py), exatamente como
se a dona tivesse mandado as mensagens. Assim os dados seguem as mesmas regras
do sistema de verdade.

Grava no banco de DEMONSTRAÇÃO (banco/arquivos/estetica_demo.db). O banco real
do estúdio (banco/arquivos/estetica.db) nunca é tocado por este arquivo.

ATENÇÃO: toda vez que roda, APAGA o banco de demonstração e cria tudo de novo.
E as datas são contadas a partir de HOJE: rodando em outro dia, os números
mudam. O banco usado nas validações já está pronto em banco/arquivos/;
só rode este arquivo se quiser dados novos de propósito.

Para rodar, na pasta principal do projeto:
    python -m banco.codigo.gerar_dados_ficticios
"""

import random
from datetime import date, timedelta

from banco.codigo.banco_de_dados import CAMINHO_DEMO, carregar_catalogo, conectar, criar_banco, normalizar
from aplicativo.regras_e_calculos import Motor

# Semente fixa: os dados sorteados saem sempre iguais a cada execução
random.seed(42)

DATA_FIM = date(2026, 9, 23)      # fixo: rodar de novo gera exatamente os mesmos dados
DATA_INICIO = DATA_FIM - timedelta(days=365)
QUANTIDADE_CLIENTES = 40
MAXIMO_ATENDIMENTOS_POR_DIA = 6


# ---------------------------------------------------------------
# Catálogo do estúdio (preços SIMULADOS)
# ---------------------------------------------------------------

# nome, unidade base, embalagem, tamanho, controle, apelidos
PRODUTOS = [
    ("Gel de limpeza facial", "ml", "frasco", 500, "pote", ["gel", "gel de limpeza", "sabonete facial", "sabonete"]),
    ("Esfoliante facial", "g", "pote", 250, "pote", ["esfoliante"]),
    ("Emoliente desincrustante", "ml", "frasco", 500, "pote", ["emoliente", "desincrustante"]),
    ("Loção tônica", "ml", "frasco", 500, "pote", ["tonico", "locao"]),
    ("Máscara de argila", "g", "pote", 500, "pote", ["argila", "mascara"]),
    ("Protetor solar FPS 50", "g", "bisnaga", 200, "pote", ["protetor", "protetor solar", "filtro", "filtro solar", "fps"]),
    ("Sabonete LHA microbolhas", "ml", "frasco", 100, "pote", ["sabonete lha", "microbolhas", "sabonete"]),
    ("Solução peeling LHA", "ml", "frasco", 30, "pote", ["lha", "solucao do peeling", "solucao lha", "acido do peeling"]),
    ("Sérum ácido hialurônico", "ml", "frasco", 30, "pote", ["serum", "hialuronico", "serum hialuronico"]),
    ("Toxina botulínica", "U", "frasco", 100, "pote", ["toxina", "botox", "btx", "bt"]),
    ("Anestésico tópico", "g", "bisnaga", 30, "pote", ["anestesico", "pomada anestesica"]),
    ("Antisséptico clorexidina", "ml", "frasco", 1000, "pote", ["clorexidina", "antisseptico"]),
    ("Creme hidratante facial", "g", "pote", 250, "pote", ["hidratante", "creme"]),
    ("Seringa de insulina", "un", "caixa", 100, "pote", ["seringa"]),
    ("Luvas de procedimento", "un", "caixa", 100, "pote", ["luva", "luvas"]),
    ("Gaze", "un", "pacote", 500, "pote", ["gaze", "gase"]),
    ("Lanceta para extração", "un", "caixa", 100, "pote", ["lanceta", "agulhinha"]),
    ("Lâmina de bisturi nº 10", "un", "caixa", 100, "pote", ["lamina", "bisturi", "lamina de bisturi"]),
    ("Cartucho de dermapen", "un", "caixa", 10, "pote", ["cartucho", "ponteira", "agulha da caneta"]),
    ("Ampola de ativo", "un", "caixa", 10, "pote", ["ampola", "ativo", "vitamina c"]),
]

# Preço de compra de cada embalagem
PRECO_EMBALAGEM = {
    "Gel de limpeza facial": 58, "Esfoliante facial": 62, "Emoliente desincrustante": 68,
    "Loção tônica": 49, "Máscara de argila": 85, "Protetor solar FPS 50": 89,
    "Sabonete LHA microbolhas": 180, "Solução peeling LHA": 320, "Sérum ácido hialurônico": 95,
    "Toxina botulínica": 1150, "Anestésico tópico": 60, "Antisséptico clorexidina": 25,
    "Creme hidratante facial": 75, "Seringa de insulina": 65, "Luvas de procedimento": 42,
    "Gaze": 32, "Lanceta para extração": 28, "Lâmina de bisturi nº 10": 55,
    "Cartucho de dermapen": 150, "Ampola de ativo": 180,
}

# nome, preço padrão, exige quantidade na mensagem, apelidos
PROCEDIMENTOS = [
    ("Limpeza de pele", 180, False, ["limpeza", "limpeza facial", "lp"]),
    ("Dermaplaning", 150, False, ["dermaplanning", "derma"]),
    ("Peeling", 250, False, ["peeling coreano", "coreano", "lha peel"]),
    ("Microagulhamento", 350, False, ["micro", "micro agulhamento", "dermapen", "derma"]),
    ("Spa facial", 200, False, ["spa", "spazinho"]),
    ("Botox", 1200, True, ["btx", "bt", "toxina", "botoxzinho", "retoque", "retoque de botox"]),
]

# procedimento, produto, quantidade por atendimento, variável (vem da mensagem)
RECEITAS = [
    ("Limpeza de pele", "Gel de limpeza facial", 5, False),
    ("Limpeza de pele", "Esfoliante facial", 5, False),
    ("Limpeza de pele", "Emoliente desincrustante", 8, False),
    ("Limpeza de pele", "Loção tônica", 5, False),
    ("Limpeza de pele", "Máscara de argila", 15, False),
    ("Limpeza de pele", "Protetor solar FPS 50", 2, False),
    ("Limpeza de pele", "Luvas de procedimento", 2, False),
    ("Limpeza de pele", "Gaze", 10, False),
    ("Limpeza de pele", "Lanceta para extração", 2, False),
    ("Dermaplaning", "Gel de limpeza facial", 5, False),
    ("Dermaplaning", "Lâmina de bisturi nº 10", 1, False),
    ("Dermaplaning", "Loção tônica", 5, False),
    ("Dermaplaning", "Sérum ácido hialurônico", 1, False),
    ("Dermaplaning", "Protetor solar FPS 50", 2, False),
    ("Dermaplaning", "Luvas de procedimento", 2, False),
    ("Dermaplaning", "Gaze", 4, False),
    ("Peeling", "Gel de limpeza facial", 5, False),
    ("Peeling", "Sabonete LHA microbolhas", 4, False),
    ("Peeling", "Solução peeling LHA", 1.5, False),
    ("Peeling", "Sérum ácido hialurônico", 1, False),
    ("Peeling", "Protetor solar FPS 50", 2, False),
    ("Peeling", "Luvas de procedimento", 2, False),
    ("Peeling", "Gaze", 6, False),
    ("Microagulhamento", "Gel de limpeza facial", 5, False),
    ("Microagulhamento", "Anestésico tópico", 5, False),
    ("Microagulhamento", "Antisséptico clorexidina", 10, False),
    ("Microagulhamento", "Cartucho de dermapen", 1, False),
    ("Microagulhamento", "Ampola de ativo", 1, False),
    ("Microagulhamento", "Protetor solar FPS 50", 2, False),
    ("Microagulhamento", "Luvas de procedimento", 4, False),
    ("Microagulhamento", "Gaze", 10, False),
    ("Spa facial", "Gel de limpeza facial", 5, False),
    ("Spa facial", "Esfoliante facial", 5, False),
    ("Spa facial", "Loção tônica", 5, False),
    ("Spa facial", "Máscara de argila", 15, False),
    ("Spa facial", "Sérum ácido hialurônico", 1, False),
    ("Spa facial", "Creme hidratante facial", 3, False),
    ("Spa facial", "Protetor solar FPS 50", 2, False),
    ("Spa facial", "Luvas de procedimento", 2, False),
    ("Spa facial", "Gaze", 6, False),
    ("Botox", "Toxina botulínica", 50, True),   # 50 U = referência; o real vem na mensagem
    ("Botox", "Seringa de insulina", 2, False),
    ("Botox", "Luvas de procedimento", 2, False),
    ("Botox", "Gaze", 4, False),
]

# Chance de ser o procedimento favorito de uma cliente
POPULARIDADE = {"Limpeza de pele": 25, "Dermaplaning": 15, "Peeling": 12,
                "Microagulhamento": 10, "Spa facial": 18, "Botox": 20}

# De quantos em quantos dias a cliente costuma voltar, por procedimento
INTERVALO_TIPICO = {"Limpeza de pele": (30, 50), "Dermaplaning": (25, 40), "Peeling": (30, 60),
                    "Microagulhamento": (30, 45), "Spa facial": (20, 40), "Botox": (120, 180)}

# Quanto cada produto REALMENTE rende em relação à receita (o sistema não sabe disso).
# 1.15 = na prática ela gasta 15% a mais do que a receita diz.
GASTO_REAL = {"Gel de limpeza facial": 1.15, "Máscara de argila": 0.90, "Anestésico tópico": 1.25,
              "Protetor solar FPS 50": 1.10, "Toxina botulínica": 1.03}

PRIMEIROS_NOMES = [
    "Ana", "Maria", "Juliana", "Fernanda", "Camila", "Beatriz", "Larissa", "Mariana", "Patrícia",
    "Aline", "Gabriela", "Letícia", "Bruna", "Vanessa", "Carolina", "Amanda", "Renata", "Tatiane",
    "Débora", "Paula", "Sabrina", "Isabela", "Luana", "Rafaela", "Natália", "Carla", "Priscila",
    "Lucas", "Pedro", "Rafael",
]
SOBRENOMES = [
    "Silva", "Santos", "Oliveira", "Souza", "Lima", "Pereira", "Costa", "Rodrigues", "Almeida",
    "Nascimento", "Carvalho", "Ribeiro", "Gomes", "Martins", "Rocha", "Barbosa", "Dias", "Moreira",
]

MOTIVOS_PERDA = ["frasco caiu e quebrou", "produto venceu", "embalagem vazou", "derramou durante o atendimento"]


# ---------------------------------------------------------------
# Ações da "dona" (tudo passa pelo motor, como no sistema real)
# ---------------------------------------------------------------

class Simulacao:
    def __init__(self, conexao, ids_produtos, ids_procedimentos):
        self.m = Motor(conexao, hoje=DATA_INICIO)
        self.m.definir_cartao(25, 5)          # cartão da dona: fecha dia 25, vence dia 5
        self.ids_produtos = ids_produtos
        self.ids_procedimentos = ids_procedimentos
        self.gasto_real = {}      # pote_id -> quanto já saiu de verdade
        self.contagem = {"perguntas_pote": 0, "respostas_nao": 0, "sugestoes_calibracao": 0}

    def registrar(self, acao):
        prep = self.m.preparar(acao)
        if prep.perguntas:   # não deveria acontecer: a simulação passa tudo já resolvido
            raise RuntimeError(f"Pergunta inesperada: {prep.perguntas[0].texto}")
        return self.m.executar(prep)

    def vender(self, cliente_id, procedimento, valor, unidades=None):
        proc_id = self.ids_procedimentos[procedimento]
        credito = self.m.credito_combo(cliente_id, proc_id)
        forma, parcelas = forma_de_pagamento(valor, procedimento)
        resultado = self.registrar({
            "intent": "registrar_venda", "cliente_id": cliente_id, "procedimento_id": proc_id,
            "valor": valor, "valor_confirmado": True, "quantidade": unidades,
            "usar_combo": credito["id"] if credito else False,          # sessão de combo já pago: R$ 0
            "forma_pagamento": None if credito or not valor else forma, "parcelas": None if credito else parcelas,
        })
        self.acompanhar_potes(procedimento, unidades, resultado)

    def vender_combo(self, cliente_id, procedimento, sessoes, dia):
        """Combo: várias sessões pagas de uma vez (com desconto), muitas vezes parcelado no crédito."""
        preco = dict((p[0], p[1]) for p in PROCEDIMENTOS)[procedimento]
        valor = round(preco * sessoes * random.choice([0.85, 0.9]) / 10) * 10
        parcelas = random.choice([1, 3, 4, 5]) if random.random() < 0.7 else 1
        self.registrar({"intent": "registrar_combo", "cliente_id": cliente_id, "valor": valor,
                        "itens": [{"procedimento": procedimento, "quantidade": sessoes}],
                        "parcelas": parcelas, "forma_pagamento": "credito" if parcelas > 1 else "pix"})

    def vender_produto(self, cliente_id):
        """A cliente leva um produto para casa (se houver embalagem fechada)."""
        nome = random.choice(PRODUTOS_REVENDA)
        prod = self.m.produto(self.ids_produtos[nome])
        if prod["embalagens_fechadas"] < 1:
            return
        custo = prod["custo_medio_unit"] * prod["tamanho_embalagem"]
        valor = round(custo * random.uniform(1.7, 2.1) / 5) * 5
        forma, parcelas = forma_de_pagamento(valor, None)
        self.registrar({"intent": "registrar_venda_produto", "produto_id": prod["id"], "cliente_id": cliente_id,
                        "quantidade": 1, "unidade": prod["tipo_embalagem"], "valor": valor,
                        "forma_pagamento": forma, "parcelas": parcelas})

    def acompanhar_potes(self, procedimento, unidades, resultado):
        """Simula o gasto REAL de cada pote e as respostas da dona."""
        for proc, produto, qtd, variavel in RECEITAS:
            if proc != procedimento or self.m.produto(self.ids_produtos[produto])["controle"] != "pote":
                continue
            pote = self.m.pote_aberto(self.ids_produtos[produto])
            if pote is None:
                continue
            gasto = (unidades if variavel else qtd) * GASTO_REAL.get(produto, 1.0) * random.uniform(0.9, 1.1)
            self.gasto_real[pote["id"]] = self.gasto_real.get(pote["id"], 0) + gasto

        self.tratar_potes(resultado)

    def tratar_potes(self, resultado):
        # O sistema perguntou "acabou?": ela responde conforme a realidade
        for pergunta in resultado.perguntas_pote:
            if pergunta.get("tipo") == "unidade":      # produto por unidade: a simulação repõe por compra
                continue
            self.contagem["perguntas_pote"] += 1
            acabou = self.gasto_real.get(pergunta["pote_id"], 0) >= self.m._um(
                "SELECT capacidade FROM potes WHERE id = ?", pergunta["pote_id"])[0]
            r = self.m.responder_pote(pergunta["pote_id"], "sim" if acabou else "nao")
            if not acabou:
                self.contagem["respostas_nao"] += 1
            self.contagem["sugestoes_calibracao"] += len(r.sugestoes)

        # Pote que acabou de verdade antes da pergunta: ela avisa por conta própria
        for pote in self.m._todos("SELECT p.id, p.capacidade, pr.nome FROM potes p JOIN produtos pr "
                                  "ON pr.id = p.produto_id WHERE p.status = 'aberto'"):
            if self.gasto_real.get(pote["id"], 0) >= pote["capacidade"]:
                r = self.registrar({"intent": "registrar_fim_pote", "produto_id": self.ids_produtos[pote["nome"]]})
                self.contagem["sugestoes_calibracao"] += len(r.sugestoes)

    def comprar(self, produto, embalagens=1):
        preco = PRECO_EMBALAGEM[produto] * random.uniform(0.92, 1.08)   # preço varia ±8%
        prod = self.m.produto(self.ids_produtos[produto])
        acao = {"intent": "registrar_compra", "produto_id": prod["id"], "quantidade": embalagens,
                "unidade": prod["tipo_embalagem"], "tipo_valor": "total", "valor_confirmado": True}
        # a partir de junho o sérum passa a vir em frasco de 50 ml (antes 30 ml)
        if produto == "Sérum ácido hialurônico" and self.m.hoje() >= date(2026, 6, 1) and prod["tamanho_embalagem"] == 30:
            acao.update(tamanho=50, tamanho_padrao=True)
            preco *= 50 / 30
        elif produto == "Sérum ácido hialurônico" and prod["tamanho_embalagem"] == 50:
            preco *= 50 / 30
        acao["valor"] = round(preco * embalagens, 2)
        if produto == "Toxina botulínica" and random.random() < 0.6:     # toxina é cara: parcela no cartão
            acao.update(parcelas=3, forma_pagamento="credito")
        self.registrar(acao)

    def repor_estoque(self):
        """Compra o que está acabando (fim do dia)."""
        for nome in self.ids_produtos:
            p = self.m.produto(self.ids_produtos[nome])
            if p["controle"] == "pote" and p["embalagens_fechadas"] == 0:
                self.comprar(nome, 2 if nome == "Toxina botulínica" else 1)
            elif p["controle"] == "unidade" and p["quantidade_em_estoque"] < 0.3 * p["tamanho_embalagem"]:
                self.comprar(nome, 1)

    def perder(self):
        nome = random.choice(list(self.ids_produtos))
        p = self.m.produto(self.ids_produtos[nome])
        motivo = random.choice(MOTIVOS_PERDA)
        if p["controle"] == "unidade":
            qtd = min(random.randint(2, 10), int(p["quantidade_em_estoque"]))
            acao = {"quantidade": qtd, "unidade": "un"}
        elif self.m.pote_aberto(p["id"]) and random.random() < 0.7:
            acao = {"quantidade": random.choice([0.1, 0.25, 0.5])}          # parte do pote aberto
        elif p["embalagens_fechadas"] > 0:
            acao = {"quantidade": 1, "unidade": p["tipo_embalagem"]}         # embalagem fechada inteira
        else:
            return
        if acao["quantidade"] <= 0:
            return
        pote = self.m.pote_aberto(p["id"])
        r = self.registrar({"intent": "registrar_perda", "produto_id": p["id"], "motivo": motivo, **acao})
        if pote and "unidade" not in acao:   # perda de parte do pote aberto também é gasto real
            self.gasto_real[pote["id"]] = self.gasto_real.get(pote["id"], 0) + acao["quantidade"] * pote["capacidade"]
        self.tratar_potes(r)

    def despesa(self, descricao, valor, parcelas=None):
        self.registrar({"intent": "registrar_despesa", "descricao": descricao, "valor": round(valor, 2),
                        "parcelas": parcelas, "forma_pagamento": "credito" if parcelas else "pix"})


PRODUTOS_REVENDA = ["Protetor solar FPS 50", "Sérum ácido hialurônico", "Creme hidratante facial",
                    "Sabonete LHA microbolhas"]


def forma_de_pagamento(valor, procedimento):
    """Como a cliente paga: pix, débito, dinheiro ou crédito (os caros às vezes parcelados)."""
    if not valor:
        return None, None
    r = random.random()
    if procedimento in ("Botox", "Microagulhamento") and r < 0.35:
        return "credito", random.choice([2, 3, 4])
    if r < 0.45:
        return "pix", None
    if r < 0.65:
        return "debito", None
    if r < 0.75:
        return "dinheiro", None
    return "credito", None


# ---------------------------------------------------------------
# Etapas da geração
# ---------------------------------------------------------------

def estoque_inicial(sim):
    """Saldo inicial: o que já estava na prateleira quando o sistema começou (não mexe no caixa)."""
    for nome, _, _, tamanho, controle, _ in PRODUTOS:
        if controle == "pote":
            sim.m.registrar_saldo_inicial(nome, PRECO_EMBALAGEM[nome], embalagens_fechadas=1,
                                          fracao_aberta=random.choice([None, 0.5, 0.8]), data=DATA_INICIO)
            pote = sim.m.pote_aberto(sim.ids_produtos[nome])
            if pote:   # o que já tinha saído do pote antes do sistema existir
                sim.gasto_real[pote["id"]] = pote["consumo_estimado"]
        else:
            sim.m.registrar_saldo_inicial(nome, PRECO_EMBALAGEM[nome], quantidade_unidades=tamanho,
                                          data=DATA_INICIO)


def criar_clientes(conexao):
    """
    Cria clientes com um 'jeito de ser' escondido, que o banco não guarda
    mas que define o comportamento delas na simulação.
    """
    nomes_usados, clientes = set(), []
    for _ in range(QUANTIDADE_CLIENTES):
        while True:
            nome = f"{random.choice(PRIMEIROS_NOMES)} {random.choice(SOBRENOMES)}"
            if nome not in nomes_usados:
                nomes_usados.add(nome)
                break
        favorito = random.choices(list(POPULARIDADE), weights=list(POPULARIDADE.values()))[0]
        minimo, maximo = INTERVALO_TIPICO[favorito]
        primeira_visita = DATA_INICIO + timedelta(days=random.randint(0, 240))
        data_abandono = None
        if random.random() < 0.25:   # 25% param de vir em algum momento
            data_abandono = primeira_visita + timedelta(days=random.randint(60, 300))
        cursor = conexao.execute("INSERT INTO clientes (nome, nome_norm, data_cadastro) VALUES (?, ?, ?)",
                                 (nome, normalizar(nome), primeira_visita.isoformat()))
        clientes.append({
            "id": cursor.lastrowid,
            "favorito": favorito,
            "intervalo_medio": random.randint(minimo, maximo),
            "proxima_visita": primeira_visita,
            "data_abandono": data_abandono,
            "fiel_ao_preco": random.random() < 0.7,
            "unidades_botox": random.randint(30, 60),   # cada cliente usa uma quantidade parecida
            "retoque_em": None,
        })
    conexao.commit()
    return clientes


def atender(sim, cliente, dia):
    # Retoque de botox (~15 dias depois, sem cobrança)
    if cliente["retoque_em"] and dia >= cliente["retoque_em"]:
        cliente["retoque_em"] = None
        sim.vender(cliente["id"], "Botox", 0, unidades=random.randint(5, 10))
        return

    procedimento = cliente["favorito"] if random.random() < 0.8 else random.choice(list(POPULARIDADE))
    if procedimento == "Botox":
        unidades = cliente["unidades_botox"] + random.randint(-5, 5)
        valor = round(unidades * 24 / 50) * 50          # ~R$ 24 por unidade, múltiplo de 50
        sim.vender(cliente["id"], "Botox", valor, unidades=unidades)
        if random.random() < 0.5:
            cliente["retoque_em"] = dia + timedelta(days=15)
    else:
        preco = dict((p[0], p[1]) for p in PROCEDIMENTOS)[procedimento]
        if not cliente["fiel_ao_preco"] and random.random() < 0.3:
            preco *= random.choice([0.85, 0.9])          # desconto
        # às vezes a cliente fecha um combo das próximas sessões (e faz a primeira hoje)
        proc_id = sim.ids_procedimentos[procedimento]
        if random.random() < 0.06 and not sim.m.credito_combo(cliente["id"], proc_id):
            sim.vender_combo(cliente["id"], procedimento, random.choice([4, 5]), dia)
        sim.vender(cliente["id"], procedimento, round(preco / 5) * 5)
    if random.random() < 0.08:                            # leva um produto para casa
        sim.vender_produto(cliente["id"])

    variacao = cliente["intervalo_medio"] * random.uniform(0.75, 1.25)
    cliente["proxima_visita"] = dia + timedelta(days=round(variacao))


def simular_dias(sim, clientes):
    dia = DATA_INICIO
    while dia <= DATA_FIM:
        sim.m._hoje = dia
        if dia == date(2026, 4, 10):                     # curso de atualização, parcelado
            sim.despesa("curso de atualização", 1500, parcelas=3)
        if dia.day == 5:   # despesas fixas todo dia 5
            sim.despesa("aluguel", 1200)
            sim.despesa("energia elétrica", random.uniform(150, 260))
            sim.despesa("água", random.uniform(60, 110))
            sim.despesa("internet", 99.90)
            sim.despesa("imposto MEI", 75.90)
            if random.random() < 0.4:
                sim.despesa("anúncio no Instagram", random.uniform(80, 200))

        if dia.weekday() != 6:   # domingo fechado
            atendimentos = 0
            random.shuffle(clientes)
            for cliente in clientes:
                if cliente["data_abandono"] and dia >= cliente["data_abandono"]:
                    continue
                pronto = dia >= cliente["proxima_visita"] or (cliente["retoque_em"] and dia >= cliente["retoque_em"])
                if not pronto:
                    continue
                if atendimentos >= MAXIMO_ATENDIMENTOS_POR_DIA:
                    cliente["proxima_visita"] = max(cliente["proxima_visita"], dia + timedelta(days=1))
                    continue
                atender(sim, cliente, dia)
                atendimentos += 1

            if random.random() < 0.02:   # perdas ocasionais (~2% dos dias)
                sim.perder()
            sim.repor_estoque()
        dia += timedelta(days=1)


def mostrar_resumo(sim):
    m = sim.m
    print(f"Banco de demonstração: {CAMINHO_DEMO}")

    def contar(sql):
        return m._um(sql)[0]

    potes_finalizados = contar("SELECT COUNT(*) FROM potes WHERE status = 'finalizado'")
    divergencias = m.conferir_estoque()

    print(f"Período simulado: {DATA_INICIO:%d/%m/%Y} a {DATA_FIM:%d/%m/%Y}")
    print(f"Clientes:                 {contar('SELECT COUNT(*) FROM clientes')}")
    print(f"Vendas:                   {contar('SELECT COUNT(*) FROM vendas')}")
    print(f"Movimentações de estoque: {contar('SELECT COUNT(*) FROM movimentacoes_estoque')}")
    print(f"Potes finalizados:        {potes_finalizados}")
    print(f"Perguntas 'acabou?':      {sim.contagem['perguntas_pote']} "
          f"({sim.contagem['respostas_nao']} responderam 'não')")
    print(f"Sugestões de calibração:  {sim.contagem['sugestoes_calibracao']}")
    print(f"Despesas:                 {contar('SELECT COUNT(*) FROM despesas')}")
    print(f"Faturamento total:        R$ {m.faturamento():,.2f}")
    print(f"Lucro do negócio:         R$ {m.lucro_negocio()['lucro']:,.2f}")
    print(f"Conferência de estoque:   {'ok' if not divergencias else divergencias}")


def main():
    # Começa sempre de um banco limpo
    if CAMINHO_DEMO.exists():
        CAMINHO_DEMO.unlink()
    conexao = conectar(CAMINHO_DEMO)
    criar_banco(conexao)
    ids_produtos, ids_procedimentos = carregar_catalogo(conexao, PRODUTOS, PROCEDIMENTOS, RECEITAS)
    sim = Simulacao(conexao, ids_produtos, ids_procedimentos)
    estoque_inicial(sim)
    clientes = criar_clientes(conexao)
    simular_dias(sim, clientes)
    mostrar_resumo(sim)
    # a agenda (horários passados, faltas e os próximos meses), feita a partir dos atendimentos
    from banco.codigo.gerar_agenda_ficticia import gerar_agenda, resumo
    gerar_agenda(conexao)
    resumo(conexao)
    conexao.close()


if __name__ == "__main__":
    main()
