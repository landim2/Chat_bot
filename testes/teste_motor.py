"""
teste_motor.py - TESTE 1: o motor de regras inteiro, num comando só (não usa a IA, é de graça).

    python -m testes.teste_motor

Parte 1 — AS CONTAS: cada número que o sistema calcula é calculado de DOIS jeitos, pelo motor e por SQL
escrito do zero (sem usar nenhuma função do motor), e os resultados são comparados. Dinheiro, caixa, ativo,
parcelas, listas, procedimentos, clientes, estoque, simulação, meta, médias, mês a mês, resumos, painel,
agenda — e de novo depois de correções, venda paga dividida, taxa da maquininha e antecipação.
Parte 2 — AS REGRAS: os testes automáticos de testes/test_sistema.py (o que o sistema pergunta, confirma,
bloqueia; e as telas abrindo sem erro).

Roda numa cópia do banco de demonstração, com hoje = 23/09/2026. No fim, um resumo único.
"""

import shutil
import sqlite3
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

PASTA_PROJETO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PASTA_PROJETO))

from banco.codigo.banco_de_dados import CAMINHO_DEMO, conectar, criar_banco   # noqa: E402
from aplicativo.regras_e_calculos import Motor                               # noqa: E402

HOJE = date(2026, 9, 23)
PERIODOS = {"setembro/26": ("2026-09-01", "2026-09-30"), "agosto/26": ("2026-08-01", "2026-08-31"),
            "mar-ago/26": ("2026-03-01", "2026-08-31"), "tudo": ("0000-01-01", "9999-12-31")}
TEXTO_PERIODO = {"setembro/26": "setembro de 2026", "agosto/26": "agosto de 2026",
                 "mar-ago/26": "de março até agosto de 2026", "tudo": None}

resultados = []


def conferir(nome, motor_valor, sql_valor, tol=0.01):
    """Compara o número do motor com o do SQL independente."""
    if isinstance(sql_valor, (int, float)) and isinstance(motor_valor, (int, float)):
        ok = abs(motor_valor - sql_valor) <= tol
    else:
        ok = motor_valor == sql_valor
    resultados.append((ok, nome, motor_valor, sql_valor))
    fmt = lambda v: f"{v:,.2f}" if isinstance(v, float) else str(v)
    print(f"{'OK  ' if ok else 'ERRO'} {nome:62} motor={fmt(motor_valor):>14}  sql={fmt(sql_valor):>14}")


def main():
    copia = Path(tempfile.mkdtemp()) / "demo.db"
    shutil.copy(CAMINHO_DEMO, copia)
    cx = conectar(copia)
    criar_banco(cx)
    m = Motor(cx, hoje=HOJE)
    db = sqlite3.connect(copia)
    s = lambda sql, *a: db.execute(sql, a).fetchone()[0] or 0
    todos = lambda sql, *a: db.execute(sql, a).fetchall()
    q = lambda intent, metrica=None, **k: m.consultar({"intent": intent, "metrica": metrica, **k})
    F, E, L, C = "consulta_financeiro", "consulta_estoque", "consulta_lucratividade", "consulta_clientes"
    fim_caixa = HOJE.isoformat()
    AV = "COALESCE(forma_pagamento,'') NOT IN ('credito', 'dividido')"

    # ---------------------------------------------------------------- funções de SQL independente
    def fat(i, f, cliente=None):
        cv = cc = cp = ""
        a = [i, f]
        if cliente:
            cv = " AND cliente_id = (SELECT id FROM clientes WHERE nome = ?)"
            a = [i, f, cliente]
        return (s(f"SELECT SUM(valor) FROM vendas WHERE data BETWEEN ? AND ?{cv}", *a)
                + s(f"SELECT SUM(valor_servicos) FROM combos WHERE data BETWEEN ? AND ?{cv}", *a)
                + s(f"SELECT SUM(valor) FROM vendas_produtos WHERE data BETWEEN ? AND ?{cv}", *a)
                - s(f"SELECT SUM(valor) FROM estornos WHERE data BETWEEN ? AND ?{cv}", *a))

    def mov(tipo, i, f):
        return s("SELECT SUM(valor) FROM movimentacoes_estoque WHERE tipo = ? AND data BETWEEN ? AND ?", tipo, i, f)

    def desp(i, f, desc=None):
        if desc:
            return s("SELECT SUM(valor) FROM despesas WHERE data BETWEEN ? AND ? AND lower(descricao) = ?", i, f, desc)
        return s("SELECT SUM(valor) FROM despesas WHERE data BETWEEN ? AND ?", i, f)

    def lucro(i, f):
        return fat(i, f) - mov("consumo", i, f) - mov("ajuste", i, f) - mov("venda", i, f) - mov("perda", i, f) - desp(i, f)

    def caixa(i, f):
        fp = min(f, fim_caixa)
        ent = (s(f"SELECT SUM(valor) FROM vendas WHERE {AV} AND data BETWEEN ? AND ?", i, f)
               + s(f"SELECT SUM(valor) FROM vendas_produtos WHERE combo_id IS NULL AND {AV} AND data BETWEEN ? AND ?", i, f)
               + s(f"SELECT SUM(valor) FROM combos WHERE {AV} AND data BETWEEN ? AND ?", i, f)
               + s("SELECT SUM(valor) FROM pagamentos WHERE forma <> 'credito' AND data BETWEEN ? AND ?", i, f)
               + s("SELECT SUM(valor) FROM parcelas WHERE sentido='entrada' AND data BETWEEN ? AND ?", i, fp))
        sai = (s("SELECT SUM(valor) FROM estornos WHERE data BETWEEN ? AND ?", i, f)
               + s(f"SELECT SUM(valor) FROM movimentacoes_estoque WHERE tipo='compra' AND {AV} AND data BETWEEN ? AND ?", i, f)
               + s(f"SELECT SUM(valor) FROM despesas WHERE {AV} AND COALESCE(forma_pagamento,'')<>'retida' "
                   f"AND data BETWEEN ? AND ?", i, f)
               + s("SELECT SUM(valor) FROM parcelas WHERE sentido='saida' AND data BETWEEN ? AND ?", i, fp))
        return ent - sai

    def estoque_produto(pid):
        """Quantidade em estoque: unidades avulsas, ou fechadas (com o tamanho de cada uma) + o que sobra na aberta."""
        p = db.execute("SELECT controle, quantidade_em_estoque, embalagens_fechadas, tamanho_embalagem, "
                       "fechadas_diferentes FROM produtos WHERE id = ?", (pid,)).fetchone()
        if p[0] == "unidade":
            return p[1]
        import json
        dif = json.loads(p[4] or "[]")
        fechadas = sum(dif) + (p[2] - len(dif)) * p[3]
        aberta = s("SELECT SUM(MAX(capacidade - consumo_estimado, 0)) FROM potes WHERE produto_id = ? AND status='aberto'", pid)
        return fechadas + aberta

    print("=" * 110)
    print("DINHEIRO")
    for nome, (i, f) in PERIODOS.items():
        pt = TEXTO_PERIODO[nome]
        r = q(F, "faturamento", periodo_texto=pt)
        conferir(f"faturamento [{nome}]", r["resultado"], fat(i, f))
        conferir(f"atendimentos [{nome}]", q(F, "atendimentos", periodo_texto=pt)["resultado"],
                 s("SELECT COUNT(*) FROM vendas WHERE data BETWEEN ? AND ?", i, f))
        g = q(F, "gastos", periodo_texto=pt)["resultado"]
        conferir(f"gastos: compras [{nome}]", g["compras de produtos"], mov("compra", i, f))
        conferir(f"gastos: despesas [{nome}]", g["despesas"], desp(i, f))
        conferir(f"perdas [{nome}]", q(F, "perdas", periodo_texto=pt)["resultado"]["total"], mov("perda", i, f))
        inv = s("SELECT SUM(valor) FROM movimentacoes_estoque WHERE tipo='ajuste' AND COALESCE(motivo,'') LIKE 'contagem%' "
                "AND data BETWEEN ? AND ?", i, f)
        conferir(f"produtos usados (consumo + correção dos potes) [{nome}]",
                 q(F, "produtos_usados", periodo_texto=pt)["resultado"]["total"],
                 mov("consumo", i, f) + mov("ajuste", i, f) - inv)
        l = q(L, "lucro", estoque="com", periodo_texto=pt)["resultado"]["lucro"]
        conferir(f"lucro considerando o estoque [{nome}]", l, lucro(i, f))
        conferir(f"lucro sem estoque = caixa [{nome}]", q(L, "lucro", estoque="sem", periodo_texto=pt)["resultado"]["lucro"],
                 caixa(i, f))
        det = q(L, "resultado", estoque="com", periodo_texto=pt)["resultado"]
        conferir(f"resultado detalhado: entradas − saídas = lucro [{nome}]", det["total_entradas"] - det["total_saidas"], lucro(i, f))
        vp = q(F, "vendas_produtos", periodo_texto=pt)["resultado"]
        conferir(f"vendas de produto: total [{nome}]", vp["total"],
                 s("SELECT SUM(valor) FROM vendas_produtos WHERE data BETWEEN ? AND ?", i, f))
        conferir(f"vendas de produto: lucro [{nome}]", vp["lucro"],
                 s("SELECT SUM(valor - custo) FROM vendas_produtos WHERE data BETWEEN ? AND ?", i, f))
        tk = q(F, "ticket_medio", periodo_texto=pt)["resultado"]
        n = s("SELECT COUNT(*) FROM vendas WHERE data BETWEEN ? AND ?", i, f)
        serv = s("SELECT SUM(valor) FROM vendas WHERE data BETWEEN ? AND ?", i, f) + \
            s("SELECT SUM(valor_servicos) FROM combos WHERE data BETWEEN ? AND ?", i, f)
        conferir(f"ticket médio [{nome}]", tk["ticket"], serv / n if n else 0)
        md = q(F, "maior_despesa", periodo_texto=pt)["resultado"]
        top = todos("SELECT lower(descricao), SUM(valor) FROM despesas WHERE data BETWEEN ? AND ? GROUP BY 1 ORDER BY 2 DESC",
                    i, f)
        if top:
            conferir(f"maior despesa: valor [{nome}]", md[0]["total"], top[0][1])

    i, f = PERIODOS["tudo"]
    conferir("gastos com aluguel e internet em 2026",
             list(q(F, "gastos", descricao="aluguel e internet", periodo_texto="2026")["resultado"].values())[0],
             desp("2026-01-01", "2026-12-31", "aluguel") + desp("2026-01-01", "2026-12-31", "internet"))
    cli = "Beatriz Moreira"
    conferir(f"faturamento da cliente {cli}", q(F, "faturamento", cliente=cli)["resultado"], fat(i, f, cli))
    conferir(f"atendimentos da cliente {cli}", q(F, "atendimentos", cliente=cli)["resultado"],
             s("SELECT COUNT(*) FROM vendas WHERE cliente_id = (SELECT id FROM clientes WHERE nome = ?)", cli))
    lim = s("SELECT id FROM procedimentos WHERE nome = 'Limpeza de pele'")
    conferir("faturamento da Limpeza de pele (sessão de combo vale a parte dela)",
             q(F, "faturamento", procedimento="Limpeza de pele")["resultado"],
             s("SELECT SUM(v.valor + COALESCE(ci.valor_por_sessao, 0)) FROM vendas v "
               "LEFT JOIN combo_itens ci ON ci.id = v.combo_item_id WHERE v.procedimento_id = ?", lim))

    print("=" * 110)
    print("CAIXA, ATIVO E PARCELAS")
    a_rec = s("SELECT SUM(valor) FROM parcelas WHERE sentido='entrada' AND data > ? AND data_origem <= ?", fim_caixa, fim_caixa)
    a_pag = s("SELECT SUM(valor) FROM parcelas WHERE sentido='saida' AND data > ? AND data_origem <= ?", fim_caixa, fim_caixa)
    conferir("a receber (parcelas futuras)", q(F, "a_receber")["resultado"]["total"], a_rec)
    conferir("a pagar (parcelas futuras)", q(F, "a_pagar")["resultado"]["total"], a_pag)
    val_estoque = sum(estoque_produto(p[0]) * p[1] for p in todos("SELECT id, custo_medio_unit FROM produtos"))
    at = q(F, "ativo")["resultado"]
    conferir("ativo: dinheiro em caixa", at["caixa"], caixa(i, f))
    conferir("ativo: estoque (quantidade × custo médio)", at["estoque"], val_estoque)
    conferir("ativo: total", at["total"], caixa(i, f) + val_estoque + a_rec)
    conferir("patrimônio (ativo − a pagar)", at["patrimonio"], caixa(i, f) + val_estoque + a_rec - a_pag)
    conferir("estoque pelas movimentações = estoque pela prateleira",
             s("SELECT SUM(CASE WHEN tipo IN ('saldo_inicial','compra') THEN valor ELSE -valor END) FROM movimentacoes_estoque"),
             val_estoque, tol=0.05)
    conferir("identidade: lucro = caixa + estoque − estoque inicial + a receber − a pagar (histórico)",
             lucro(i, f), caixa(i, f) + val_estoque - s("SELECT SUM(valor) FROM movimentacoes_estoque WHERE tipo='saldo_inicial'")
             + a_rec - a_pag, tol=0.05)

    print("=" * 110)
    print("LISTAS")
    ia_, fa_ = PERIODOS["agosto/26"]
    lv = q(F, "lista_vendas", periodo_texto="agosto de 2026")["resultado"]
    conferir("lista de vendas de agosto: nº de linhas", len(lv["linhas"]),
             s("SELECT COUNT(*) FROM vendas WHERE data BETWEEN ? AND ?", ia_, fa_)
             + s("SELECT COUNT(*) FROM combos WHERE data BETWEEN ? AND ?", ia_, fa_)
             + s("SELECT COUNT(*) FROM vendas_produtos WHERE data BETWEEN ? AND ?", ia_, fa_))
    conferir("lista de vendas de agosto: total = faturamento", lv["total"], fat(ia_, fa_))
    lp = q(F, "lista_vendas", periodo_texto="agosto de 2026", tipo_venda="produtos")["resultado"]
    conferir("lista só de produtos (agosto): total", lp["total"],
             s("SELECT SUM(valor) FROM vendas_produtos WHERE data BETWEEN ? AND ?", ia_, fa_))
    lc = q(F, "lista_compras", periodo_texto="agosto de 2026")["resultado"]
    conferir("lista de compras de agosto: total", lc["total"], mov("compra", ia_, fa_))
    ld = q(F, "lista_despesas", periodo_texto="agosto de 2026")["resultado"]
    conferir("lista de despesas de agosto: total", ld["total"], desp(ia_, fa_))
    lcb = q(F, "lista_combos", periodo_texto="2026")["resultado"]
    conferir("combos vendidos em 2026: quantos", len(lcb["combos"]),
             s("SELECT COUNT(*) FROM combos WHERE data BETWEEN '2026-01-01' AND '2026-12-31'"))
    conferir("combos vendidos em 2026: valor", lcb["total"],
             s("SELECT SUM(valor) FROM combos WHERE data BETWEEN '2026-01-01' AND '2026-12-31'"))
    cred = q(F, "lista_vendas", periodo_texto="agosto de 2026", forma_pagamento="credito")["resultado"]
    conferir("vendas no crédito em agosto: quantas", len(cred["linhas"]),
             s("SELECT COUNT(*) FROM vendas WHERE forma_pagamento='credito' AND data BETWEEN ? AND ?", ia_, fa_)
             + s("SELECT COUNT(*) FROM combos WHERE forma_pagamento='credito' AND data BETWEEN ? AND ?", ia_, fa_)
             + s("SELECT COUNT(*) FROM vendas_produtos WHERE forma_pagamento='credito' AND data BETWEEN ? AND ?", ia_, fa_))

    print("=" * 110)
    print("PROCEDIMENTOS")
    procs = todos("SELECT id, nome, preco_padrao FROM procedimentos")
    for pid, nome, preco in procs:
        receita = s("SELECT SUM(v.valor + COALESCE(ci.valor_por_sessao, 0)) FROM vendas v "
                    "LEFT JOIN combo_itens ci ON ci.id = v.combo_item_id WHERE v.procedimento_id = ?", pid)
        custo = s("SELECT SUM(m.valor) FROM movimentacoes_estoque m JOIN vendas v ON v.id = m.venda_id "
                  "WHERE m.tipo = 'consumo' AND v.procedimento_id = ?", pid)
        conferir(f"lucro do procedimento {nome}", q(L, "lucro", procedimento=nome)["resultado"]["lucro"], receita - custo)
    mv = q(L, "mais_vendido")["resultado"]
    top = todos("SELECT p.nome, COUNT(*) FROM vendas v JOIN procedimentos p ON p.id = v.procedimento_id "
                "GROUP BY 1 ORDER BY 2 DESC")[0]
    conferir("procedimento mais vendido (atendimentos)", mv[0]["atendimentos"], top[1])
    rk = q(L, "ranking")["resultado"]
    conferir("ranking de lucro: o primeiro é o de maior lucro", rk[0]["lucro"], max(x["lucro"] for x in rk))
    cp = q(L, "custo_procedimento")["resultado"][0]
    pid = s("SELECT id FROM procedimentos WHERE nome = ?", cp["procedimento"])
    pagos = s("SELECT COUNT(*) FROM vendas WHERE procedimento_id = ? AND (valor > 0 OR combo_item_id IS NOT NULL)", pid)
    custo_p = s("SELECT SUM(m.valor) FROM movimentacoes_estoque m JOIN vendas v ON v.id = m.venda_id WHERE m.tipo='consumo' "
                "AND v.procedimento_id = ? AND (v.valor > 0 OR v.combo_item_id IS NOT NULL)", pid)
    conferir(f"custo médio por atendimento pago ({cp['procedimento']})", cp["custo_medio"], custo_p / pagos)
    pp = q(L, "preco_procedimento")["resultado"][0]
    pid = s("SELECT id FROM procedimentos WHERE nome = ?", pp["procedimento"])
    conferir(f"preço médio cobrado ({pp['procedimento']})", pp["preco_medio"],
             s("SELECT AVG(valor) FROM vendas WHERE procedimento_id = ? AND valor > 0", pid))
    pj = q(L, "prejuizo")["resultado"]
    abaixo = todos("SELECT v.id, v.valor, (SELECT SUM(valor) FROM movimentacoes_estoque WHERE venda_id = v.id AND tipo='consumo') "
                   "FROM vendas v WHERE v.combo_item_id IS NULL")
    abaixo = [x for x in abaixo if x[1] < (x[2] or 0)]
    conferir("prejuízo: atendimentos abaixo do custo (fora combos)", sum(a["vezes"] for a in pj["atendimentos"]), len(abaixo))
    conferir("prejuízo: valor", sum(a["prejuizo"] for a in pj["atendimentos"]), sum((x[2] or 0) - x[1] for x in abaixo))

    print("=" * 110)
    print("CLIENTES")
    gasto = {}
    for tab, col in (("vendas", "valor"), ("combos", "valor_servicos"), ("vendas_produtos", "valor")):
        for nome, v in todos(f"SELECT c.nome, SUM(t.{col}) FROM {tab} t JOIN clientes c ON c.id = t.cliente_id GROUP BY 1"):
            gasto[nome] = gasto.get(nome, 0) + v
    top_valor = max(gasto.values())
    conferir("cliente que mais gastou: valor", q(C, "valor")["resultado"][0]["receita"], top_valor)
    visitas = todos("SELECT c.nome, COUNT(*) FROM vendas v JOIN clientes c ON c.id = v.cliente_id GROUP BY 1 ORDER BY 2 DESC")
    conferir("cliente que mais veio: atendimentos", q(C, "visitas")["resultado"][0]["atendimentos"], visitas[0][1])
    custo_cli = {}
    for nome, v in todos("SELECT c.nome, SUM(m.valor) FROM movimentacoes_estoque m JOIN vendas v ON v.id = m.venda_id "
                         "JOIN clientes c ON c.id = v.cliente_id WHERE m.tipo='consumo' GROUP BY 1"):
        custo_cli[nome] = v
    for nome, v in todos("SELECT c.nome, SUM(vp.custo) FROM vendas_produtos vp JOIN clientes c ON c.id = vp.cliente_id GROUP BY 1"):
        custo_cli[nome] = custo_cli.get(nome, 0) + v
    lucro_cli = {n: gasto.get(n, 0) - custo_cli.get(n, 0) for n in set(gasto) | set(custo_cli)}
    conferir("cliente que mais deu lucro: valor", q(C, "lucro")["resultado"][0]["lucro"], max(lucro_cli.values()))
    so_prod = todos("SELECT c.nome, SUM(vp.valor) FROM vendas_produtos vp JOIN clientes c ON c.id = vp.cliente_id "
                    "GROUP BY 1 ORDER BY 2 DESC")
    conferir("cliente que mais comprou produtos: valor", q(C, "valor", tipo_venda="produtos")["resultado"][0]["receita"],
             so_prod[0][1])
    ultimas = todos("SELECT c.nome, MAX(v.data) FROM vendas v JOIN clientes c ON c.id = v.cliente_id GROUP BY 1")
    inat = [n for n, d in ultimas if (HOJE - date.fromisoformat(d)).days > 60]
    conferir("clientes sem vir há mais de 60 dias: quantas", len(q(C, "inativos", quantidade=60)["resultado"]), len(inat))
    conferir("sessões de combo pendentes", sum(x["restam"] for x in q(C, "sessoes")["resultado"]),
             s("SELECT SUM(quantidade - usados) FROM combo_itens"))

    print("=" * 110)
    print("ESTOQUE")
    conferir("valor do estoque", q(E, "valor_parado")["resultado"], val_estoque)
    qtd = q(E, "quantidade")["resultado"]
    erros_qtd = [n for n, (v, _) in qtd.items()
                 if abs(v - estoque_produto(s("SELECT id FROM produtos WHERE nome = ?", n))) > 0.01]
    conferir("quantidade de cada produto (20 produtos)", len(erros_qtd), 0)
    for pid, nome, _ in procs:
        linhas = todos("SELECT produto_id, quantidade FROM receita_procedimento WHERE procedimento_id = ?", pid)
        rend = min(int(max(estoque_produto(p), 0) // qt) for p, qt in linhas)
        conferir(f"quantos {nome} ainda dá para fazer", q(E, "rendimento", procedimento=nome)["resultado"][nome], rend)
    desde = (HOJE - timedelta(days=90)).isoformat()
    for linha in q(E, "acabando")["resultado"][:3]:
        pid = s("SELECT id FROM produtos WHERE nome = ?", linha["produto"])
        usado = s("SELECT SUM(quantidade) FROM movimentacoes_estoque WHERE produto_id = ? AND tipo='consumo' AND data >= ?",
                  pid, desde)
        conferir(f"dias até acabar: {linha['produto']}", linha["dias"],
                 round(max(estoque_produto(pid), 0) / (usado / 90)) if usado else None)
    mc = q(E, "mais_caro")["resultado"][0]
    conferir("item mais caro do estoque (por embalagem)", mc["custo_embalagem"],
             s("SELECT MAX(custo_medio_unit * tamanho_embalagem) FROM produtos"))

    print("=" * 110)
    print("SIMULAÇÃO E META")
    media_desp = sum(desp(f"2026-0{mes}-01", f"2026-0{mes}-31") for mes in (6, 7, 8)) / 3
    itens = [("Botox", 3), ("Peeling", 4), ("Limpeza de pele", 5)]
    receita = sum(s("SELECT preco_padrao FROM procedimentos WHERE nome = ?", n) * k for n, k in itens)
    custo = sum(k * s("SELECT SUM(r.quantidade * p.custo_medio_unit) FROM receita_procedimento r JOIN produtos p ON p.id = r.produto_id "
                      "WHERE r.procedimento_id = (SELECT id FROM procedimentos WHERE nome = ?)", n) for n, k in itens)
    si = q("consulta_simulacao", itens=[{"procedimento": n, "quantidade": k} for n, k in itens])["resultado"]
    conferir("simulação 3 botox + 4 peelings + 5 limpezas: receita", si["receita"], receita)
    conferir("simulação: custo dos produtos", si["custo_produtos"], custo)
    conferir("simulação: despesas (média de jun, jul e ago)", si["despesas_fixas"], media_desp)
    conferir("simulação: lucro considerando o estoque", si["lucro_com_estoque"], receita - custo - media_desp)
    me = q("consulta_simulacao", meta_lucro=5000)["resultado"]
    conferir("meta de 5 mil: venda sem estoque = meta + despesas", me["venda_sem_estoque"], 5000 + media_desp)
    fat3 = fat("2026-06-01", "2026-08-31")
    prop = (mov("consumo", "2026-06-01", "2026-08-31") + mov("ajuste", "2026-06-01", "2026-08-31")
            + mov("venda", "2026-06-01", "2026-08-31") + mov("perda", "2026-06-01", "2026-08-31")) / fat3   # perdas também
    conferir("meta de 5 mil: venda considerando o estoque", me["venda_com_estoque"], (5000 + media_desp) / (1 - prop))

    print("=" * 110)
    print("MÉDIAS, MÊS A MÊS, COMPARAÇÃO E RESUMOS")
    r = q(F, "faturamento", periodo_texto="de junho a agosto de 2026")
    conferir("média por mês: jun–ago são 3 meses exatos", round(r["meses"], 6), 3.0)
    conferir("média por mês do faturamento (jun–ago)", r["resultado"] / r["meses"], fat("2026-06-01", "2026-08-31") / 3)
    r = q(F, "faturamento", periodo_texto="de 01/01/2026 a 23/09/2026")
    conferir("meses de 01/01 a 23/09 (8 completos + 23/30)", round(r["meses"], 4), round(8 + 23 / 30, 4))
    serie = q(F, "faturamento", mes_a_mes=True, periodo_texto="2026")["resultado"]["meses"]
    conferir("mês a mês: soma dos meses = faturamento de 2026", sum(x["valor"] for x in serie), fat("2026-01-01", fim_caixa))
    conferir("mês a mês: julho", next(x["valor"] for x in serie if x["mes"] == "jul/26"), fat("2026-07-01", "2026-07-31"))
    jun, jul = q(F, "faturamento", periodo_texto="junho")["resultado"], q(F, "faturamento", periodo_texto="julho")["resultado"]
    conferir("comparação: julho − junho", jul - jun, fat("2026-07-01", "2026-07-31") - fat("2026-06-01", "2026-06-30"))
    rd = m.resumo_dia()["itens"]
    hoje_txt = next((x["texto"] for x in rd if x["tipo"] == "hoje"), "")
    from aplicativo.regras_e_calculos import brl
    conferir("resumo do dia: o faturamento de hoje aparece", brl(fat(fim_caixa, fim_caixa)) in hoje_txt, True)
    rs = m.resumo_semana()
    conferir("resumo da semana: faturamento (14 a 20/09)", rs["atual"]["faturamento"], fat("2026-09-14", "2026-09-20"))
    conferir("resumo da semana: atendimentos", rs["atual"]["atendimentos"],
             s("SELECT COUNT(*) FROM vendas WHERE data BETWEEN '2026-09-14' AND '2026-09-20'"))
    conferir("resumo da semana: lucro", rs["atual"]["lucro"], lucro("2026-09-14", "2026-09-20"))
    lp = q(F, "lista_perdas", periodo_texto="2026")["resultado"]
    conferir("lista de perdas de 2026: total", lp["total"], mov("perda", "2026-01-01", fim_caixa))
    conferir("lista de perdas de 2026: nº de linhas", len(lp["linhas"]),
             s("SELECT COUNT(*) FROM movimentacoes_estoque WHERE tipo = 'perda' AND data BETWEEN '2026-01-01' AND ?", fim_caixa))

    print("=" * 110)
    print("PAINEL COM FILTRO")
    lim = s("SELECT id FROM procedimentos WHERE nome = 'Limpeza de pele'")
    pn = m.painel(date(2026, 1, 1), HOJE, procedimento_id=lim)
    conferir("painel Limpeza 2026: faturamento (sessão de combo vale a parte dela)", pn["faturamento"],
             s("SELECT SUM(v.valor + COALESCE(ci.valor_por_sessao, 0)) FROM vendas v LEFT JOIN combo_itens ci "
               "ON ci.id = v.combo_item_id WHERE v.procedimento_id = ? AND v.data BETWEEN '2026-01-01' AND ?", lim, fim_caixa))
    conferir("painel Limpeza 2026: atendimentos", pn["atendimentos"],
             s("SELECT COUNT(*) FROM vendas WHERE procedimento_id = ? AND data BETWEEN '2026-01-01' AND ?", lim, fim_caixa))
    cid = s("SELECT id FROM clientes WHERE nome = 'Camila Costa'")
    pc = m.painel(date(2025, 9, 24), HOJE, cliente_id=cid)
    conferir("painel Camila Costa: faturamento", pc["faturamento"], fat("2025-09-24", fim_caixa, "Camila Costa"))
    conferir("painel com filtro não divide despesas", pc["despesas"], 0)

    print("=" * 110)
    print("AGENDA")
    ag = q("consulta_agenda", periodo_texto="2026")["resultado"]
    ref = dict(todos("SELECT status, COUNT(*) FROM agendamentos WHERE data BETWEEN '2026-01-01' AND '2026-12-31' GROUP BY status"))
    for st_ in ("realizado", "faltou", "cancelado", "agendado"):
        conferir(f"agenda 2026: {st_}", ag["contagem"][st_], ref.get(st_, 0))
    conferir("agenda 2026: taxa de falta", round(ag["taxa_falta"], 6),
             round(ref.get("faltou", 0) / (ref.get("faltou", 0) + ref.get("realizado", 0)), 6))
    rk = m.ranking_faltas()
    topo = todos("SELECT c.nome, COUNT(*) n FROM agendamentos a JOIN clientes c ON c.id = a.cliente_id "
                 "WHERE a.status = 'faltou' GROUP BY c.id ORDER BY n DESC LIMIT 1")[0]
    conferir("quem mais falta: nº de faltas da 1ª", rk[0]["faltas"], topo[1])
    conferir("horários marcados em outubro de 2026", len([h for h in m.agenda(date(2026, 10, 1), date(2026, 10, 31))
                                                         if h["status"] == "agendado"]),
             s("SELECT COUNT(*) FROM agendamentos WHERE status = 'agendado' AND data BETWEEN '2026-10-01' AND '2026-10-31'"))

    print("=" * 110)
    print("RITMO DAS CLIENTES")
    from statistics import median
    ina = {x["cliente"]: x for x in m.clientes_inativos(0)}
    for nome in ("Juliana Rodrigues", "Camila Costa"):
        ds = [date.fromisoformat(d[0]) for d in todos("SELECT v.data FROM vendas v JOIN clientes c ON c.id = v.cliente_id "
                                                      "WHERE c.nome = ? ORDER BY v.data", nome)]
        gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 0]
        if nome in ina:
            conferir(f"ritmo de {nome}: dias sem vir", ina[nome]["dias_sem_vir"], (HOJE - ds[-1]).days)
            conferir(f"ritmo de {nome}: intervalo típico (mediana)", round(ina[nome]["intervalo_tipico"]), round(median(gaps)))

    print("=" * 110)
    print("DEPOIS DE: venda paga dividida, venda no débito com taxa, antecipação de todas as parcelas, editar uma venda,\n"
          "apagar outra, devolver dinheiro de um combo e apagar uma compra")
    v = todos("SELECT id FROM vendas WHERE valor > 0 AND combo_item_id IS NULL ORDER BY data DESC LIMIT 2")
    cb = todos("SELECT c.id, c.valor FROM combos c WHERE (SELECT SUM(quantidade - usados) FROM combo_itens WHERE combo_id = c.id) > 0 "
               "ORDER BY c.data DESC LIMIT 1")[0]
    compra = todos("SELECT m.id FROM movimentacoes_estoque m JOIN produtos p ON p.id = m.produto_id WHERE m.tipo = 'compra' "
                   "AND p.embalagens_fechadas >= ROUND(m.quantidade / p.tamanho_embalagem) ORDER BY m.data DESC LIMIT 1")[0][0]
    m.definir_taxa("credito_parcelado", 4.5)
    m.definir_taxa("debito", 1.9)
    novas = [{"intent": "registrar_venda", "cliente": "Beatriz Moreira", "procedimento": "Microagulhamento", "valor": 350,
              "valor_confirmado": True, "pagamentos": [{"forma": "pix", "valor": 150}, {"forma": "credito", "parcelas": 3}]},
             {"intent": "registrar_venda", "cliente": "Beatriz Moreira", "procedimento": "Limpeza de pele", "valor": 180,
              "forma_pagamento": "debito"},
             {"intent": "registrar_antecipacao", "tudo": True, "taxa": 3}]
    for acao in novas:
        prep = m.preparar(acao)
        if prep.perguntas and prep.perguntas[0].campo == "registro":
            prep = m.preparar({**acao, "tudo": True})
        assert prep.pronta, prep.perguntas
        m.executar(prep)
    for acao in ({"alvo": "venda", "correcao": "editar", "registro_id": v[0][0], "valor": 123},
                 {"alvo": "venda", "correcao": "cancelar", "registro_id": v[1][0]},
                 {"alvo": "combo", "correcao": "estornar", "registro_id": cb[0], "valor": round(cb[1] / 2)},
                 {"alvo": "compra", "correcao": "cancelar", "registro_id": compra}):
        prep = m.preparar({"intent": "corrigir_registro", **acao})
        assert prep.pronta, prep.perguntas
        m.executar(prep)
    val_estoque = sum(estoque_produto(p[0]) * p[1] for p in todos("SELECT id, custo_medio_unit FROM produtos"))
    a_rec = s("SELECT SUM(valor) FROM parcelas WHERE sentido='entrada' AND data > ? AND data_origem <= ?", fim_caixa, fim_caixa)
    a_pag = s("SELECT SUM(valor) FROM parcelas WHERE sentido='saida' AND data > ? AND data_origem <= ?", fim_caixa, fim_caixa)
    conferir("faturamento [tudo] depois das correções", q(F, "faturamento")["resultado"], fat(i, f))
    conferir("lucro [tudo] depois das correções", q(L, "lucro", estoque="com")["resultado"]["lucro"], lucro(i, f))
    conferir("caixa [tudo] depois das correções", q(L, "lucro", estoque="sem")["resultado"]["lucro"], caixa(i, f))
    conferir("estoque depois das correções (prateleira = movimentações)", val_estoque,
             s("SELECT SUM(CASE WHEN tipo IN ('saldo_inicial','compra') THEN valor ELSE -valor END) FROM movimentacoes_estoque"),
             tol=0.05)
    conferir("identidade do lucro depois das correções", lucro(i, f),
             caixa(i, f) + val_estoque - s("SELECT SUM(valor) FROM movimentacoes_estoque WHERE tipo='saldo_inicial'")
             + a_rec - a_pag, tol=0.05)
    conferir("conferência de estoque do motor depois das correções", len(m.conferir_estoque()), 0)

    conferir("taxas da maquininha pagas (débito e crédito do cenário)", m.taxas_pagas()["total"]
             if isinstance(m.taxas_pagas(), dict) else m.taxas_pagas(),
             s("SELECT SUM(valor) FROM despesas WHERE descricao LIKE 'taxa da maquininha%'"))
    conferir("antecipação: nada mais a receber depois de antecipar tudo", m.em_aberto("entrada"),
             s("SELECT SUM(valor) FROM parcelas WHERE sentido = 'entrada' AND data > ?", fim_caixa))

    print("=" * 110)
    print("PAINEL (sem filtro, tem que bater com as contas)")
    for nome, (i2, f2) in (("2026", ("2026-01-01", "2026-09-23")), ("agosto/26", ("2026-08-01", "2026-08-31"))):
        pn = m.painel(date.fromisoformat(i2), date.fromisoformat(f2))
        conferir(f"painel: faturamento [{nome}]", pn["faturamento"], fat(i2, f2))
        conferir(f"painel: lucro [{nome}]", pn["lucro"], lucro(i2, f2))
        conferir(f"painel: soma dos meses = total [{nome}]", sum(x["faturamento"] for x in pn["meses"]), pn["faturamento"])

    print("=" * 110)
    print("CAIXA PREVISTO (próximos 6 meses)")
    m.cadastrar_despesa_fixa("aluguel", 1200, 5)
    fl = q(F, "fluxo_caixa", quantidade=6)["resultado"]
    fim_hor = f"{2027 if fl['linhas'][-1]['mes'].endswith('27') else 2026}-{['jan','fev','mar','abr','mai','jun','jul','ago','set','out','nov','dez'].index(fl['linhas'][-1]['mes'][:3]) + 1:02d}-31"
    conferir("caixa previsto: começa no caixa de hoje", fl["caixa_hoje"], caixa("0000-01-01", "9999-12-31"))
    conferir("caixa previsto: parcelas a receber no horizonte", sum(x["parcelas_receber"] for x in fl["linhas"]),
             s("SELECT SUM(valor) FROM parcelas WHERE sentido='entrada' AND data > ? AND data <= ?", fim_caixa, fim_hor))
    conferir("caixa previsto: parcelas a pagar no horizonte", sum(x["parcelas_pagar"] for x in fl["linhas"]),
             s("SELECT SUM(valor) FROM parcelas WHERE sentido='saida' AND data > ? AND data <= ?", fim_caixa, fim_hor))
    saldo_prev = fl["caixa_hoje"]
    ok_saldo = True
    for x in fl["linhas"]:
        saldo_prev += x["entra"] - x["sai"]
        ok_saldo &= abs(saldo_prev - x["saldo"]) < 0.01
    conferir("caixa previsto: cada mês = anterior + entradas − saídas", ok_saldo, True)

    erros = [r for r in resultados if not r[0]]
    print("=" * 110)
    print(f"PARTE 1 — CONTAS: {len(resultados)} conferências: {len(resultados) - len(erros)} OK, {len(erros)} com diferença.")
    for _, nome, a, b in erros:
        print(f"  ERRO  {nome}: motor={a}  sql={b}")
    if "--so-contas" in sys.argv:
        return
    print("\nPARTE 2 — REGRAS E TELAS (testes/test_sistema.py):")
    import pytest
    codigo = pytest.main([str(Path(__file__).resolve().parent / "test_sistema.py"), "-q", "-p", "no:cacheprovider"])
    print("=" * 110)
    print(f"TESTE 1 — contas: {len(resultados) - len(erros)} de {len(resultados)} OK · regras e telas: "
          f"{'todos passaram' if codigo == 0 else 'HÁ FALHAS (veja acima)'}")


if __name__ == "__main__":
    main()
