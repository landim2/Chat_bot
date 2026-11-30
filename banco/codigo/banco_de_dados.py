"""
banco_de_dados.py - Cria o banco e faz a conexão com ele.

São dois bancos separados, na pasta banco/arquivos/:
  estetica_demo.db  -> dados fictícios, para testes e apresentação
                       (criado pelo gerar_dados_ficticios.py)
  estetica.db       -> uso real do estúdio; começa vazio e é preenchido
                       pela configuração inicial do app

Para criar o banco real vazio, na pasta principal do projeto:
    python -m banco.codigo.banco_de_dados
"""

import sqlite3
from pathlib import Path

PASTA_BANCOS = Path(__file__).resolve().parent.parent / "arquivos"
CAMINHO_BANCO = PASTA_BANCOS / "estetica.db"        # uso real
CAMINHO_DEMO = PASTA_BANCOS / "estetica_demo.db"    # dados fictícios

# Unidade base de cada produto: ml, g, U (toxina) ou un.
# Todo custo de estoque é guardado em R$ por unidade base.
SCHEMA = """
-- Schema do banco (SQLite)
-- Unidade base de cada produto: ml, g, U (toxina) ou un.
-- Todo custo de estoque é guardado em R$ por unidade base.

CREATE TABLE IF NOT EXISTS clientes (
    id            INTEGER PRIMARY KEY,
    nome          TEXT NOT NULL,
    nome_norm     TEXT NOT NULL,
    data_cadastro TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS produtos (
    id                    INTEGER PRIMARY KEY,
    nome                  TEXT NOT NULL UNIQUE,
    unidade               TEXT NOT NULL,              -- unidade base: ml, g, U, un
    tipo_embalagem        TEXT NOT NULL,              -- frasco, pote, caixa, pacote, bisnaga
    tamanho_embalagem     REAL NOT NULL,              -- em unidades base (ex.: 500 ml)
    controle              TEXT NOT NULL CHECK (controle IN ('pote', 'unidade')),
    custo_medio_unit      REAL NOT NULL DEFAULT 0,    -- R$ por unidade base (média ponderada)
    quantidade_em_estoque REAL NOT NULL DEFAULT 0,    -- só controle 'unidade', em unidades base
    embalagens_fechadas   INTEGER NOT NULL DEFAULT 0, -- só controle 'pote'
    fechadas_diferentes   TEXT  -- JSON: tamanhos das fechadas que NÃO são do tamanho padrão (ex.: [50, 50])
);

CREATE TABLE IF NOT EXISTS procedimentos (
    id               INTEGER PRIMARY KEY,
    nome             TEXT NOT NULL UNIQUE,
    preco_padrao     REAL NOT NULL,
    exige_quantidade INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS receita_procedimento (
    id              INTEGER PRIMARY KEY,
    procedimento_id INTEGER NOT NULL REFERENCES procedimentos(id),
    produto_id      INTEGER NOT NULL REFERENCES produtos(id),
    quantidade      REAL NOT NULL,           -- em unidades base
    variavel        INTEGER NOT NULL DEFAULT 0  -- 1 = quantidade vem da mensagem (ex.: toxina)
);

CREATE TABLE IF NOT EXISTS apelidos (
    id            INTEGER PRIMARY KEY,
    termo_norm    TEXT NOT NULL,
    tipo          TEXT NOT NULL CHECK (tipo IN ('procedimento', 'produto')),
    referencia_id INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS vendas (
    id              INTEGER PRIMARY KEY,
    cliente_id      INTEGER NOT NULL REFERENCES clientes(id),
    procedimento_id INTEGER NOT NULL REFERENCES procedimentos(id),
    valor           REAL NOT NULL,
    data            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS potes (
    id                      INTEGER PRIMARY KEY,
    produto_id              INTEGER NOT NULL REFERENCES produtos(id),
    capacidade              REAL NOT NULL,
    consumo_estimado        REAL NOT NULL DEFAULT 0,
    qtd_procedimentos       INTEGER NOT NULL DEFAULT 0,
    limite_proxima_pergunta REAL NOT NULL,
    aguardando_resposta     INTEGER NOT NULL DEFAULT 0,
    status                  TEXT NOT NULL CHECK (status IN ('aberto', 'finalizado')),
    motivo_fim              TEXT,              -- 'uso' ou 'perda'
    fator_rendimento        REAL,              -- capacidade / consumo_estimado
    usado_em_calibracao     INTEGER NOT NULL DEFAULT 0,
    data_abertura           TEXT NOT NULL,
    data_fim                TEXT
);

-- Combo: a cliente paga várias sessões (e às vezes produtos) de uma vez e faz as sessões ao longo do tempo.
-- O valor inteiro entra no faturamento na data da venda; cada sessão feita depois é registrada com R$ 0.
CREATE TABLE IF NOT EXISTS combos (
    id              INTEGER PRIMARY KEY,
    cliente_id      INTEGER NOT NULL REFERENCES clientes(id),
    descricao       TEXT,
    valor           REAL NOT NULL,      -- o que a cliente pagou pelo combo inteiro
    valor_servicos  REAL NOT NULL,      -- a parte do valor que é das sessões (o resto é dos produtos)
    data            TEXT NOT NULL,
    parcelas        INTEGER NOT NULL DEFAULT 1,
    forma_pagamento TEXT
);

CREATE TABLE IF NOT EXISTS combo_itens (
    id               INTEGER PRIMARY KEY,
    combo_id         INTEGER NOT NULL REFERENCES combos(id),
    procedimento_id  INTEGER NOT NULL REFERENCES procedimentos(id),
    quantidade       INTEGER NOT NULL,           -- sessões compradas
    usados           INTEGER NOT NULL DEFAULT 0, -- sessões já feitas
    valor_por_sessao REAL NOT NULL               -- parte do valor do combo que cabe a cada sessão
);

-- Devolução de dinheiro à cliente (estorno): reduz o faturamento e sai do caixa na data dela
CREATE TABLE IF NOT EXISTS estornos (
    id          INTEGER PRIMARY KEY,
    origem      TEXT NOT NULL,      -- vendas, vendas_produtos, combos
    origem_id   INTEGER NOT NULL,
    cliente_id  INTEGER REFERENCES clientes(id),
    descricao   TEXT,
    valor       REAL NOT NULL CHECK (valor > 0),
    data        TEXT NOT NULL
);

-- Histórico de correções: toda edição, cancelamento ou estorno guarda como era e como ficou
CREATE TABLE IF NOT EXISTS alteracoes (
    id          INTEGER PRIMARY KEY,
    momento     TEXT NOT NULL,
    acao        TEXT NOT NULL,      -- editar, cancelar, estornar
    tabela      TEXT NOT NULL,
    registro_id INTEGER NOT NULL,
    antes       TEXT,               -- JSON
    depois      TEXT                -- JSON
);

-- Formas de pagamento das vendas e a taxa da maquininha de cada uma (a dona cadastra e pode mudar pelo chat).
-- Cada venda guarda a taxa que valia no dia: mudar a taxa não mexe no lucro de vendas antigas.
CREATE TABLE IF NOT EXISTS formas_pagamento (
    forma  TEXT PRIMARY KEY,     -- pix, dinheiro, debito, credito, credito_parcelado
    nome   TEXT NOT NULL,
    taxa   REAL NOT NULL DEFAULT 0 CHECK (taxa >= 0 AND taxa < 1),   -- 0.049 = 4,9%
    ordem  INTEGER NOT NULL DEFAULT 0
);

-- Agenda: horários marcados (manual, sem robô). status: agendado, realizado (veio), faltou, cancelado
CREATE TABLE IF NOT EXISTS agendamentos (
    id               INTEGER PRIMARY KEY,
    cliente_id       INTEGER NOT NULL REFERENCES clientes(id),
    procedimento_id  INTEGER REFERENCES procedimentos(id),
    data             TEXT NOT NULL,
    hora             TEXT,                 -- 'HH:MM' (ou vazio: sem horário)
    observacao       TEXT,
    status           TEXT NOT NULL DEFAULT 'agendado'
                     CHECK (status IN ('agendado', 'realizado', 'faltou', 'cancelado')),
    venda_id         INTEGER REFERENCES vendas(id),
    criado_em        TEXT
);

-- Perfil e preferências (nome da dona, do estabelecimento, cores, chaves) e imagens (foto e logomarca)
CREATE TABLE IF NOT EXISTS preferencias (
    chave  TEXT PRIMARY KEY,
    valor  TEXT
);
CREATE TABLE IF NOT EXISTS imagens (
    nome      TEXT PRIMARY KEY,     -- 'foto' (da dona) ou 'logo' (do estabelecimento)
    conteudo  BLOB NOT NULL,
    tipo      TEXT
);

-- Despesas fixas (aluguel todo dia 5...): no dia, o sistema PERGUNTA se já foi paga antes de lançar
CREATE TABLE IF NOT EXISTS despesas_fixas (
    id              INTEGER PRIMARY KEY,
    descricao       TEXT NOT NULL,
    valor           REAL NOT NULL CHECK (valor > 0),
    dia             INTEGER NOT NULL CHECK (dia BETWEEN 1 AND 31),
    forma_pagamento TEXT,
    ativa           INTEGER NOT NULL DEFAULT 1,
    ultimo_mes      TEXT,               -- 'AAAA-MM' do último mês já lançado
    perguntar_de    TEXT                -- "ainda não": só pergunta de novo a partir desta data
);

-- Maquininhas de cartão: cada uma com as suas taxas (a dona pode ter mais de uma)
CREATE TABLE IF NOT EXISTS maquininhas (
    id      INTEGER PRIMARY KEY,
    nome    TEXT NOT NULL UNIQUE,
    padrao  INTEGER NOT NULL DEFAULT 0      -- a usada quando ela não diz qual
);

-- Taxas de cada maquininha: débito, crédito à vista (1x) e faixas do parcelado (ex.: 2 a 6x, 7 a 12x)
CREATE TABLE IF NOT EXISTS taxas_maquininha (
    id             INTEGER PRIMARY KEY,
    maquininha_id  INTEGER NOT NULL REFERENCES maquininhas(id),
    forma          TEXT NOT NULL CHECK (forma IN ('debito', 'credito')),
    parcelas_min   INTEGER NOT NULL DEFAULT 1,
    parcelas_max   INTEGER NOT NULL DEFAULT 1,
    taxa           REAL NOT NULL DEFAULT 0 CHECK (taxa >= 0 AND taxa < 1)
);

-- Venda paga de mais de um jeito ("metade no pix, metade no cartão", "200 de entrada e o resto em 3x"):
-- uma linha por parte. A venda fica com forma_pagamento = 'dividido'.
CREATE TABLE IF NOT EXISTS pagamentos (
    id             INTEGER PRIMARY KEY,
    origem         TEXT NOT NULL,
    origem_id      INTEGER NOT NULL,
    forma          TEXT NOT NULL,
    parcelas       INTEGER NOT NULL DEFAULT 1,
    valor          REAL NOT NULL,
    maquininha_id  INTEGER REFERENCES maquininhas(id),
    taxa           REAL NOT NULL DEFAULT 0,
    data           TEXT NOT NULL
);

-- Parcelas de compras e vendas no crédito: quando o dinheiro entra ou sai de verdade.
-- O lucro conta o valor inteiro na data da compra/venda; o caixa conta cada parcela na data dela.
CREATE TABLE IF NOT EXISTS parcelas (
    id          INTEGER PRIMARY KEY,
    origem      TEXT NOT NULL,      -- vendas, vendas_produtos, combos, compra, despesas
    origem_id   INTEGER NOT NULL,
    descricao   TEXT,
    sentido     TEXT NOT NULL CHECK (sentido IN ('entrada', 'saida')),
    numero      INTEGER NOT NULL,   -- 1, 2, 3...
    total       INTEGER NOT NULL,   -- de quantas
    valor       REAL NOT NULL,      -- o que entra/sai nessa parcela (já sem a taxa da maquininha)
    data        TEXT NOT NULL,      -- quando o dinheiro entra/sai
    data_origem TEXT NOT NULL       -- quando a compra/venda aconteceu
);

-- Venda de produto para a cliente levar para casa (a venda de serviço fica em 'vendas')
CREATE TABLE IF NOT EXISTS vendas_produtos (
    id          INTEGER PRIMARY KEY,
    cliente_id  INTEGER REFERENCES clientes(id),   -- opcional
    produto_id  INTEGER NOT NULL REFERENCES produtos(id),
    quantidade  REAL NOT NULL,   -- unidades base (ml, g, un...)
    embalagens  REAL NOT NULL,   -- quantas embalagens (bisnagas, frascos...)
    valor       REAL NOT NULL,   -- quanto a cliente pagou
    custo       REAL NOT NULL,   -- custo médio do produto na hora da venda
    data        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS movimentacoes_estoque (
    id         INTEGER PRIMARY KEY,
    produto_id INTEGER NOT NULL REFERENCES produtos(id),
    tipo       TEXT NOT NULL CHECK (tipo IN ('saldo_inicial', 'compra', 'consumo', 'perda', 'ajuste', 'venda')),
    quantidade REAL NOT NULL,   -- unidades base; em 'ajuste' pode ser negativa (estorno)
    valor      REAL NOT NULL,   -- compra: valor pago; demais: custo no momento
    motivo     TEXT,
    venda_id   INTEGER REFERENCES vendas(id),
    pote_id    INTEGER REFERENCES potes(id),
    data       TEXT NOT NULL,
    venda_produto_id INTEGER REFERENCES vendas_produtos(id)
);

CREATE TABLE IF NOT EXISTS despesas (
    id        INTEGER PRIMARY KEY,
    descricao TEXT NOT NULL,
    valor     REAL NOT NULL,
    data      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS configuracao (
    chave TEXT PRIMARY KEY,
    valor REAL NOT NULL
);
"""

# Parâmetros do motor de regras (vão para a tabela `configuracao`)
CONFIGURACAO_PADRAO = {
    "margem_pergunta_pote": 0.10,     # após um "não", espera mais 10% da capacidade
    "plausivel_min": 0.5,             # valor/preço de referência abaixo disso → perguntar
    "plausivel_max": 2.0,             # valor/preço de referência acima disso → perguntar
    "similaridade_minima": 0.80,      # para casar termos com erro de digitação
    "calibracao_potes": 3,            # quantos potes finalizados para sugerir calibração
    "calibracao_tolerancia": 0.15,    # desvio médio mínimo (15%) para sugerir
    "exigir_forma_pagamento": 1,      # toda venda precisa dizer como a cliente pagou (senão o sistema pergunta)
    "cartao_fechamento": 0,           # dia em que a fatura do cartão DA DONA fecha (0 = ainda não informado)
    "cartao_vencimento": 0,           # dia em que a fatura vence
}

FORMAS_PADRAO = [("pix", "Pix", 1), ("dinheiro", "Dinheiro", 2), ("debito", "Débito", 3),
                 ("credito", "Crédito à vista", 4), ("credito_parcelado", "Crédito parcelado", 5)]


def conectar(caminho=CAMINHO_BANCO):
    """Abre a conexão. Use ':memory:' para um banco temporário (testes)."""
    if caminho != ":memory:":
        Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    conexao = sqlite3.connect(caminho, check_same_thread=False)   # o Streamlit usa várias threads
    conexao.row_factory = sqlite3.Row
    conexao.execute("PRAGMA foreign_keys = ON")
    return conexao


def criar_banco(conexao=None):
    """Cria as tabelas (se ainda não existirem) e grava a configuração padrão."""
    fechar = conexao is None
    conexao = conexao or conectar()
    migrar_movimentacoes(conexao)
    conexao.executescript(SCHEMA)
    migrar_colunas(conexao)
    for chave, valor in CONFIGURACAO_PADRAO.items():
        conexao.execute("INSERT OR IGNORE INTO configuracao (chave, valor) VALUES (?, ?)", (chave, valor))
    for forma, nome, ordem in FORMAS_PADRAO:
        conexao.execute("INSERT OR IGNORE INTO formas_pagamento (forma, nome, ordem) VALUES (?, ?, ?)",
                        (forma, nome, ordem))
    migrar_maquininhas(conexao)
    migrar_caixas(conexao)
    conexao.commit()
    if fechar:
        conexao.close()


def normalizar(texto):
    """Minúsculas, sem acento e sem pontuação (usado para comparar nomes)."""
    import re
    import unicodedata
    if texto is None:
        return None
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-z0-9 ]", " ", t.lower())
    return re.sub(r"\s+", " ", t).strip() or None


def carregar_catalogo(conexao, produtos, procedimentos, receitas):
    """Cadastra produtos, procedimentos, receitas e apelidos.

    produtos:      [(nome, unidade, tipo_embalagem, tamanho, controle, [apelidos]), ...]
    procedimentos: [(nome, preco_padrao, exige_quantidade, [apelidos]), ...]
    receitas:      [(procedimento, produto, quantidade, variavel), ...]
    Estoque e custo começam zerados: quem define é o saldo inicial.
    """
    ids_produtos, ids_procedimentos = {}, {}
    for nome, unidade, embalagem, tamanho, controle, apelidos in produtos:
        cursor = conexao.execute(
            "INSERT INTO produtos (nome, unidade, tipo_embalagem, tamanho_embalagem, controle) "
            "VALUES (?, ?, ?, ?, ?)", (nome, unidade, embalagem, tamanho, controle))
        ids_produtos[nome] = cursor.lastrowid
        _gravar_apelidos(conexao, "produto", cursor.lastrowid, [nome, *apelidos])
    for nome, preco, exige, apelidos in procedimentos:
        cursor = conexao.execute(
            "INSERT INTO procedimentos (nome, preco_padrao, exige_quantidade) VALUES (?, ?, ?)",
            (nome, preco, int(exige)))
        ids_procedimentos[nome] = cursor.lastrowid
        _gravar_apelidos(conexao, "procedimento", cursor.lastrowid, [nome, *apelidos])
    for procedimento, produto, quantidade, variavel in receitas:
        conexao.execute(
            "INSERT INTO receita_procedimento (procedimento_id, produto_id, quantidade, variavel) "
            "VALUES (?, ?, ?, ?)",
            (ids_procedimentos[procedimento], ids_produtos[produto], quantidade, int(variavel)))
    conexao.commit()
    return ids_produtos, ids_procedimentos


def _gravar_apelidos(conexao, tipo, referencia_id, termos):
    for termo in {normalizar(t) for t in termos if normalizar(t)}:
        conexao.execute("INSERT INTO apelidos (termo_norm, tipo, referencia_id) VALUES (?, ?, ?)",
                        (termo, tipo, referencia_id))


def listar_tabelas(conexao=None):
    """Devolve o nome das tabelas existentes, para conferência."""
    conexao = conexao or conectar()
    linhas = conexao.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return [linha["name"] for linha in linhas]


if __name__ == "__main__":
    criar_banco()
    print("Banco criado em:", CAMINHO_BANCO)
    print("Tabelas:", ", ".join(listar_tabelas()))


def migrar_caixas(conexao):
    """Bancos antigos: produto contado por unidade que vem em caixa/pacote (luvas, gaze...) passa a ser
    controlado por embalagem, como os frascos. Assim cada caixa aberta vira um registro de quanto durou.

    O estoque total não muda: as unidades viram caixas fechadas + uma caixa aberta com o que sobra.
    Itens avulsos (embalagem de 1 unidade) continuam contados um a um.
    """
    from datetime import date
    linhas = conexao.execute("SELECT * FROM produtos WHERE controle = 'unidade' AND tamanho_embalagem > 1").fetchall()
    for p in linhas:
        q, tam = max(p["quantidade_em_estoque"], 0), p["tamanho_embalagem"]
        fechadas = int(q // tam)
        resto = q - fechadas * tam
        if resto > 1e-9:
            conexao.execute(
                "INSERT INTO potes (produto_id, capacidade, consumo_estimado, limite_proxima_pergunta, status, "
                "data_abertura, usado_em_calibracao) VALUES (?, ?, ?, ?, 'aberto', ?, 1)",
                (p["id"], tam, tam - resto, tam, date.today().isoformat()))
        if p["quantidade_em_estoque"] < 0:   # conta abaixo de zero: zera com um ajuste, para a conferência fechar
            q0 = p["quantidade_em_estoque"]
            conexao.execute("INSERT INTO movimentacoes_estoque (produto_id, tipo, quantidade, valor, motivo, data) "
                            "VALUES (?, 'ajuste', ?, ?, 'mudança para controle por caixa', ?)",
                            (p["id"], q0, q0 * p["custo_medio_unit"], date.today().isoformat()))
        conexao.execute("UPDATE produtos SET controle = 'pote', embalagens_fechadas = ?, quantidade_em_estoque = 0 "
                        "WHERE id = ?", (fechadas, p["id"]))
    if linhas:
        conexao.commit()


def migrar_movimentacoes(conexao):
    """Bancos antigos: a tabela de movimentações não aceitava o tipo 'venda' (venda de produto).
    O SQLite não deixa mudar essa regra, então a tabela é recriada com os mesmos dados."""
    linha = conexao.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'movimentacoes_estoque'").fetchone()
    if linha is None or "'venda'" in linha[0]:
        return
    conexao.executescript("""
        PRAGMA foreign_keys = OFF;
        BEGIN;
        CREATE TABLE movimentacoes_estoque_nova (
            id         INTEGER PRIMARY KEY,
            produto_id INTEGER NOT NULL REFERENCES produtos(id),
            tipo       TEXT NOT NULL CHECK (tipo IN ('saldo_inicial', 'compra', 'consumo', 'perda', 'ajuste', 'venda')),
            quantidade REAL NOT NULL,
            valor      REAL NOT NULL,
            motivo     TEXT,
            venda_id   INTEGER REFERENCES vendas(id),
            pote_id    INTEGER REFERENCES potes(id),
            data       TEXT NOT NULL,
            venda_produto_id INTEGER REFERENCES vendas_produtos(id)
        );
        INSERT INTO movimentacoes_estoque_nova (id, produto_id, tipo, quantidade, valor, motivo, venda_id, pote_id, data)
            SELECT id, produto_id, tipo, quantidade, valor, motivo, venda_id, pote_id, data FROM movimentacoes_estoque;
        DROP TABLE movimentacoes_estoque;
        ALTER TABLE movimentacoes_estoque_nova RENAME TO movimentacoes_estoque;
        COMMIT;
        PRAGMA foreign_keys = ON;
    """)


def migrar_colunas(conexao):
    """Colunas acrescentadas depois (bancos antigos não têm): ALTER TABLE ADD COLUMN não perde dados."""
    pagamento = [("forma_pagamento", "TEXT"), ("parcelas", "INTEGER NOT NULL DEFAULT 1")]
    novas = {"produtos": [("fechadas_diferentes", "TEXT"), ("ativo", "INTEGER NOT NULL DEFAULT 1")],
             "vendas": [("combo_item_id", "INTEGER REFERENCES combo_itens(id)"), *pagamento, ("taxa_pagamento", "REAL"),
                        ("maquininha_id", "INTEGER")],
             "vendas_produtos": [("combo_id", "INTEGER REFERENCES combos(id)"), *pagamento, ("taxa_pagamento", "REAL"),
                                 ("maquininha_id", "INTEGER")],
             "combos": [("taxa_pagamento", "REAL"), ("maquininha_id", "INTEGER")],
             "procedimentos": [("ativo", "INTEGER NOT NULL DEFAULT 1")],
             "despesas": [*pagamento, ("origem", "TEXT"), ("origem_id", "INTEGER")],
             "movimentacoes_estoque": pagamento}
    for tabela, colunas in novas.items():
        existentes = {r[1] for r in conexao.execute(f"PRAGMA table_info({tabela})")}
        for nome, tipo in colunas:
            if nome not in existentes:
                conexao.execute(f"ALTER TABLE {tabela} ADD COLUMN {nome} {tipo}")
    conexao.commit()


def migrar_maquininhas(conexao):
    """Primeira vez: cria a maquininha padrão com as taxas que estavam nas formas de pagamento
    (débito, crédito à vista e crédito parcelado 2 a 12x). Nada se perde."""
    if conexao.execute("SELECT COUNT(*) FROM maquininhas").fetchone()[0]:
        return
    taxa = {r[0]: r[1] for r in conexao.execute("SELECT forma, taxa FROM formas_pagamento")}
    mid = conexao.execute("INSERT INTO maquininhas (nome, padrao) VALUES ('Maquininha', 1)").lastrowid
    for forma, pmin, pmax, chave in (("debito", 1, 1, "debito"), ("credito", 1, 1, "credito"),
                                     ("credito", 2, 12, "credito_parcelado")):
        conexao.execute("INSERT INTO taxas_maquininha (maquininha_id, forma, parcelas_min, parcelas_max, taxa) "
                        "VALUES (?, ?, ?, ?, ?)", (mid, forma, pmin, pmax, taxa.get(chave, 0) or 0))
    conexao.commit()
