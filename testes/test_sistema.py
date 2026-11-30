"""
test_sistema.py - As regras do sistema, um teste por regra (roda dentro do Teste 1: python -m testes.teste_motor).

Parte A — o motor de regras: o que ele calcula, pergunta, confirma, bloqueia e grava.
Parte B — as telas: cada página do app abre sem erro, e o chat responde de ponta a ponta.

Também roda sozinho: python -m pytest testes
"""
from datetime import date

import pytest

from banco.codigo.banco_de_dados import carregar_catalogo, conectar, criar_banco
from banco.codigo.gerar_dados_ficticios import PROCEDIMENTOS, PRODUTOS, RECEITAS
from aplicativo.regras_e_calculos import Motor, resolver_data, resolver_periodo


def novo_banco():
    conexao = conectar(":memory:")
    criar_banco(conexao)
    carregar_catalogo(conexao, PRODUTOS, PROCEDIMENTOS, RECEITAS)
    return conexao

HOJE = date(2026, 9, 22)  # terça-feira


@pytest.fixture
def m():
    motor = Motor(novo_banco(), hoje=HOJE)
    motor.conn.execute("UPDATE configuracao SET valor = 0 WHERE chave = 'exigir_forma_pagamento'")
    motor.definir_cartao(30, 22)          # compra em 22/09 cai na fatura de 22/10 (como antes)
    si = motor.registrar_saldo_inicial
    si("Gel de limpeza facial", 58, embalagens_fechadas=2)
    si("Esfoliante facial", 62, embalagens_fechadas=2)
    si("Emoliente desincrustante", 68, embalagens_fechadas=1, fracao_aberta=0.5)
    si("Loção tônica", 30, embalagens_fechadas=3)
    si("Máscara de argila", 85, embalagens_fechadas=2)
    si("Protetor solar FPS 50", 89, embalagens_fechadas=2)
    si("Sabonete LHA microbolhas", 180, embalagens_fechadas=1)
    si("Solução peeling LHA", 320, embalagens_fechadas=1)
    si("Sérum ácido hialurônico", 95, embalagens_fechadas=2)
    si("Toxina botulínica", 1150, embalagens_fechadas=2)
    si("Anestésico tópico", 60, embalagens_fechadas=2)
    si("Antisséptico clorexidina", 25, embalagens_fechadas=1)
    si("Creme hidratante facial", 75, embalagens_fechadas=1)
    for nome, custo, qtd in [("Seringa de insulina", 65, 100), ("Luvas de procedimento", 42, 200),
                             ("Gaze", 32, 500), ("Lanceta para extração", 28, 100),
                             ("Lâmina de bisturi nº 10", 55, 100), ("Cartucho de dermapen", 150, 10),
                             ("Ampola de ativo", 180, 10)]:
        si(nome, custo, quantidade_unidades=qtd)
    return motor


def registrar(m, acao):
    prep = m.preparar(acao)
    assert prep.pronta, [p.texto for p in prep.perguntas]
    return m.executar(prep)


def venda(proc, cliente="maria", valor=None, **k):
    return {"intent": "registrar_venda", "procedimento": proc, "cliente": cliente, "valor": valor, **k}


def prod(m, nome):
    return m._um("SELECT * FROM produtos WHERE nome = ?", nome)


# ---------------------------------------------------------------- saldo inicial e custo médio
def test_saldo_inicial_nao_mexe_no_caixa(m):
    assert m.saldo() == 0
    assert m.valor_parado() > 0


def test_custo_medio_ponderado_exemplo_da_promocao(m):
    # 3 frascos a R$ 30 + 5 a R$ 22 cada → R$ 25 por frasco
    registrar(m, {"intent": "registrar_compra", "produto": "tonico", "quantidade": 5,
                  "valor": 22, "tipo_valor": "unitario"})
    p = prod(m, "Loção tônica")
    assert p["custo_medio_unit"] * p["tamanho_embalagem"] == pytest.approx(25.0)
    assert m.saldo() == pytest.approx(-110)


def test_lucro_historico_nao_muda_quando_custo_medio_muda(m):
    registrar(m, venda("limpeza", valor=180))
    antes = m.lucro_procedimento(1)["lucro"]
    registrar(m, {"intent": "registrar_compra", "produto": "gel", "quantidade": 2, "valor": 300,
                  "tipo_valor": "total", "valor_confirmado": True})
    assert m.lucro_procedimento(1)["lucro"] == pytest.approx(antes)


# ---------------------------------------------------------------- venda e baixa de estoque
def test_venda_baixa_produto_contado_por_caixa(m):
    registrar(m, venda("dermaplaning", valor=150))
    assert m.estoque_base(prod(m, "Lâmina de bisturi nº 10")) == 99
    assert m.estoque_base(prod(m, "Luvas de procedimento")) == 198
    caixa = m.pote_aberto(prod(m, "Luvas de procedimento")["id"])       # abriu uma caixa de luvas
    assert caixa["consumo_estimado"] == 2 and prod(m, "Luvas de procedimento")["embalagens_fechadas"] == 1


def test_venda_abre_pote_quando_nao_ha_aberto(m):
    registrar(m, venda("limpeza", valor=180))
    pote = m.pote_aberto(prod(m, "Gel de limpeza facial")["id"])
    assert pote["consumo_estimado"] == 5 and pote["qtd_procedimentos"] == 1
    assert prod(m, "Gel de limpeza facial")["embalagens_fechadas"] == 1


def test_botox_usa_quantidade_da_mensagem(m):
    registrar(m, venda("btx", valor=1000, quantidade=40, unidade="U"))
    pote = m.pote_aberto(prod(m, "Toxina botulínica")["id"])
    assert pote["consumo_estimado"] == 40


def test_retoque_valor_zero_consome_produto(m):
    registrar(m, venda("retoque", cliente="ana", valor=0, quantidade=10))
    assert m.faturamento() == 0
    assert m.pote_aberto(prod(m, "Toxina botulínica")["id"])["consumo_estimado"] == 10


def test_venda_sem_valor_usa_preco_padrao(m):
    prep = m.preparar(venda("spa", cliente="bia"))
    assert prep.pronta and prep.dados["valor"] == 200 and "preço padrão" in prep.resumo


def test_caixa_que_deveria_ter_acabado_pergunta(m):
    perguntas = []
    for _ in range(10):                                    # caixa com 10 cartuchos, 1 por microagulhamento
        perguntas += registrar(m, venda("micro", valor=350)).perguntas_pote
    assert any("cartucho" in p["texto"].lower() for p in perguntas)
    assert m.estoque_base(prod(m, "Cartucho de dermapen")) == 0
    registrar(m, venda("micro", valor=350))                # vende mesmo assim: registra
    assert m.faturamento() == 350 * 11


# ---------------------------------------------------------------- lógica do pote
def test_pergunta_quando_consumo_atinge_capacidade(m):
    # anestésico: bisnaga de 30 g, 5 g por microagulhamento → pergunta no 6º
    for i in range(5):
        assert registrar(m, venda("micro", valor=350)).perguntas_pote == []
    r = registrar(m, venda("micro", valor=350))
    assert [p["produto"] for p in r.perguntas_pote] == ["Anestésico tópico"]


def test_resposta_nao_espera_mais_10_por_cento(m):
    for _ in range(6):
        r = registrar(m, venda("micro", valor=350))
    pote_id = r.perguntas_pote[0]["pote_id"]
    m.responder_pote(pote_id, "nao")
    assert m._um("SELECT limite_proxima_pergunta FROM potes WHERE id = ?", pote_id)[0] == pytest.approx(33)
    r = registrar(m, venda("micro", valor=350))   # 35 g ≥ 33 g → pergunta de novo
    assert r.perguntas_pote and r.perguntas_pote[0]["pote_id"] == pote_id


def test_resposta_vaga_nao_altera_nada(m):
    for _ in range(6):
        r = registrar(m, venda("micro", valor=350))
    pote_id = r.perguntas_pote[0]["pote_id"]
    res = m.responder_pote(pote_id, "acho que sim")
    assert res.perguntas_pote and "posso considerar" in res.perguntas_pote[0]["texto"]
    assert m._um("SELECT status FROM potes WHERE id = ?", pote_id)[0] == "aberto"


def test_fim_de_pote_antes_do_previsto_lanca_ajuste_e_abre_proximo(m):
    for _ in range(4):   # 20 g estimados de 30 g
        registrar(m, venda("micro", valor=350))
    anest = prod(m, "Anestésico tópico")
    registrar(m, {"intent": "registrar_fim_pote", "produto": "anestesico"})
    ajuste = m._um("SELECT * FROM movimentacoes_estoque WHERE tipo = 'ajuste' AND produto_id = ?", anest["id"])
    assert ajuste["quantidade"] == pytest.approx(10)
    assert ajuste["valor"] == pytest.approx(10 * anest["custo_medio_unit"])
    assert m.pote_aberto(anest["id"])["consumo_estimado"] == 0
    assert prod(m, "Anestésico tópico")["embalagens_fechadas"] == 0


def test_pote_que_rendeu_mais_estorna_custo(m):
    for _ in range(7):   # 35 g estimados em pote de 30 g
        r = registrar(m, venda("micro", valor=350))
        if r.perguntas_pote:
            m.responder_pote(r.perguntas_pote[0]["pote_id"], "nao")
    pote = m.pote_aberto(prod(m, "Anestésico tópico")["id"])
    m.responder_pote(pote["id"], "sim")
    ajuste = m._um("SELECT quantidade FROM movimentacoes_estoque WHERE tipo = 'ajuste' AND pote_id = ?", pote["id"])
    assert ajuste[0] == pytest.approx(-5)


def test_perda_parcial_soma_ao_pote_aberto(m):
    registrar(m, {"intent": "registrar_perda", "produto": "emoliente", "quantidade": 0.5, "motivo": "derramou"})
    pote = m.pote_aberto(prod(m, "Emoliente desincrustante")["id"])
    assert pote["consumo_estimado"] == pytest.approx(500)   # já estava na metade + metade perdida


def test_perda_de_embalagem_fechada(m):
    registrar(m, {"intent": "registrar_perda", "produto": "tonico", "quantidade": 1,
                  "unidade": "frasco", "motivo": "quebrou"})
    assert prod(m, "Loção tônica")["embalagens_fechadas"] == 2
    assert m.saldo() == 0   # perda não mexe no caixa


def test_calibracao_sugerida_apos_tres_potes(m):
    m.registrar_saldo_inicial("Anestésico tópico", 60, embalagens_fechadas=5)
    sugestao = None
    for _ in range(3):   # cada bisnaga "acaba" com 20 g estimados → rende 50% a mais de consumo real
        for _ in range(4):
            registrar(m, venda("micro", valor=350))
        r = registrar(m, {"intent": "registrar_fim_pote", "produto": "anestesico"})
        sugestao = r.sugestoes[0] if r.sugestoes else None
    assert sugestao and sugestao["fator"] == pytest.approx(1.5)
    m.aplicar_calibracao(sugestao)
    q = m._um("SELECT quantidade FROM receita_procedimento WHERE produto_id = ?", prod(m, "Anestésico tópico")["id"])
    assert q[0] == pytest.approx(7.5)


def test_conferencia_de_estoque_fecha(m):
    registrar(m, venda("limpeza", valor=180))
    registrar(m, venda("peeling", valor=250))
    registrar(m, venda("btx", valor=1200, quantidade=50))
    registrar(m, {"intent": "registrar_compra", "produto": "gaze", "quantidade": 1, "unidade": "pacote", "valor": 32})
    registrar(m, {"intent": "registrar_perda", "produto": "emoliente", "quantidade": 0.25})
    for _ in range(6):
        r = registrar(m, venda("micro", valor=350))
    m.responder_pote(r.perguntas_pote[0]["pote_id"], "sim")
    assert m.conferir_estoque() == []


# ---------------------------------------------------------------- verificação de clareza
def test_termo_ambiguo_derma_pergunta(m):
    prep = m.preparar(venda("derma", cliente="ana", valor=150))
    assert not prep.pronta
    assert {o["rotulo"] for o in prep.perguntas[0].opcoes} == {"Dermaplaning", "Microagulhamento"}
    acao = dict(prep.acao, **prep.perguntas[0].opcoes[0]["valor"])
    assert m.preparar(acao).pronta


def test_produto_ambiguo_sabonete_pergunta(m):
    prep = m.preparar({"intent": "registrar_compra", "produto": "sabonete", "quantidade": 2, "valor": 116})
    assert prep.perguntas and prep.perguntas[0].campo == "produto_id"


def test_erro_de_digitacao_resolve(m):
    assert m.candidatos("procedimento", "pelling") == [3]
    assert m.candidatos("procedimento", "limpesa") == [1]


def test_cliente_homonima_pergunta(m):
    registrar(m, venda("limpeza", cliente="Camila Souza", valor=180))
    registrar(m, venda("limpeza", cliente="Camila Rocha", valor=180))
    prep = m.preparar(venda("limpeza", cliente="camila", valor=180))
    assert prep.perguntas[0].campo == "cliente_id" and len(prep.perguntas[0].opcoes) == 3


def test_botox_sem_unidades_pergunta(m):
    prep = m.preparar(venda("botox", cliente="patricia", valor=1300))
    assert [p.campo for p in prep.perguntas] == ["quantidade"]


def test_valor_implausivel_pergunta_e_aceita_confirmacao(m):
    prep = m.preparar(venda("limpeza", valor=18))
    assert prep.perguntas[0].campo == "valor_confirmado"
    assert m.preparar(venda("limpeza", valor=18, valor_confirmado=True)).pronta


def test_compra_sem_marcador_pergunta_se_cada_for_plausivel(m):
    # tônico custa ~R$ 30: "5 por 22" → 22 cada é plausível → perguntar
    prep = m.preparar({"intent": "registrar_compra", "produto": "tonico", "quantidade": 5, "valor": 22})
    assert prep.perguntas[0].campo == "tipo_valor"
    # "2 por 50": 50 cada seria implausível? (50/30 = 1,67 → plausível) → perguntar também
    prep = m.preparar({"intent": "registrar_compra", "produto": "tonico", "quantidade": 2, "valor": 50})
    assert prep.perguntas[0].campo == "tipo_valor"
    # "5 por 150": 150 cada é implausível → assume total
    prep = m.preparar({"intent": "registrar_compra", "produto": "tonico", "quantidade": 5, "valor": 150})
    assert prep.pronta and prep.dados["total"] == 150


def test_nada_e_gravado_com_pergunta_pendente(m):
    prep = m.preparar(venda("derma", valor=150))
    with pytest.raises(ValueError):
        m.executar(prep)
    assert m.faturamento() == 0


def test_despesa_sem_valor_pergunta(m):
    prep = m.preparar({"intent": "registrar_despesa", "descricao": "internet"})
    assert [p.campo for p in prep.perguntas] == ["valor"]


# ---------------------------------------------------------------- consultas
def test_consultas_financeiras(m):
    registrar(m, venda("limpeza", valor=180, data_texto="hoje"))
    registrar(m, venda("peeling", cliente="carol", valor=250, data_texto="15/08"))
    registrar(m, {"intent": "registrar_despesa", "descricao": "aluguel", "valor": 900})
    assert m.consultar({"intent": "consulta_financeiro", "metrica": "faturamento",
                        "periodo_texto": "este mes"})["resultado"] == 180
    assert m.consultar({"intent": "consulta_financeiro", "metrica": "faturamento",
                        "periodo_texto": "agosto"})["resultado"] == 250
    assert m.consultar({"intent": "consulta_financeiro", "metrica": "saldo"})["resultado"] == 180 + 250 - 900
    assert m.consultar({"intent": "consulta_financeiro", "metrica": "faturamento",
                        "cliente": "maria"})["resultado"] == 180


def test_rendimento_e_o_insumo_mais_escasso(m):
    # microagulhamento: cartucho (10 un) e ampola (10 un) limitam antes do anestésico (60 g / 5 g = 12)
    assert m.rendimento(4) == 10


def test_ranking_lucratividade(m):
    registrar(m, venda("limpeza", valor=180))
    registrar(m, venda("btx", valor=1200, quantidade=50))
    r = m.consultar({"intent": "consulta_lucratividade", "metrica": "ranking"})["resultado"]
    assert r[0]["procedimento"] == "Botox"


# ---------------------------------------------------------------- datas
def test_datas():
    assert resolver_data("ontem", HOJE) == date(2026, 9, 21)
    assert resolver_data("sexta", HOJE) == date(2026, 9, 18)
    assert resolver_data("15/08", HOJE) == date(2026, 8, 15)
    assert resolver_data(None, HOJE) == HOJE
    assert resolver_data("sei la", HOJE) is None
    assert resolver_periodo("semana passada", HOJE)[:2] == (date(2026, 9, 14), date(2026, 9, 20))
    assert resolver_periodo("mes passado", HOJE)[:2] == (date(2026, 8, 1), date(2026, 8, 31))
    assert resolver_periodo("dezembro", HOJE)[:2] == (date(2025, 12, 1), date(2025, 12, 31))


# ---------------------------------------------------------------- configuração inicial (cadastro)
@pytest.fixture
def vazio():
    conexao = conectar(":memory:")
    criar_banco(conexao)
    conexao.execute("UPDATE configuracao SET valor = 0 WHERE chave = 'exigir_forma_pagamento'")
    motor = Motor(conexao, hoje=HOJE)
    motor.definir_cartao(30, 22)          # compra em 22/09 cai na fatura de 22/10 (como antes)
    return motor


def test_cadastro_produto_ja_registra_estoque_inicial_sem_mexer_no_caixa(vazio):
    pid = vazio.cadastrar_produto("Gel de limpeza", "ML", "frasco", 500, 58, embalagens_fechadas=2, fracao_aberta=0.5)
    p = vazio.produto(pid)
    assert p["controle"] == "pote" and p["unidade"] == "ml"
    assert vazio.estoque_base(p) == 1250
    assert p["custo_medio_unit"] * 500 == pytest.approx(58)
    assert vazio.saldo() == 0


def test_cadastro_produto_contavel_soma_caixas_e_soltos(vazio):
    pid = vazio.cadastrar_produto("Luva", "unidades", "caixa", 100, 42, embalagens_fechadas=1, unidades_avulsas=30)
    p = vazio.produto(pid)
    assert p["controle"] == "pote" and vazio.estoque_base(p) == 130       # 1 caixa fechada + 30 na aberta
    assert p["embalagens_fechadas"] == 1


def test_produto_cadastrado_depois_entra_com_estoque_zero_e_custo_da_primeira_compra(vazio):
    pid = vazio.cadastrar_produto("Lanceta", "un", "caixa", 100, 0)
    assert vazio.estoque_base(vazio.produto(pid)) == 0
    registrar(vazio, {"intent": "registrar_compra", "produto": "lanceta", "quantidade": 1, "valor": 28})
    p = vazio.produto(pid)
    assert vazio.estoque_base(p) == 100 and p["custo_medio_unit"] == pytest.approx(0.28)


def test_cadastro_recusa_dados_invalidos(vazio):
    vazio.cadastrar_produto("Gel", "ml", "frasco", 500, 58)
    with pytest.raises(ValueError, match="já está cadastrado"):
        vazio.cadastrar_produto("gel", "ml", "frasco", 500, 58)
    with pytest.raises(ValueError, match="unidade"):
        vazio.cadastrar_produto("Creme", "litros", "pote", 1, 10)
    with pytest.raises(ValueError, match="tamanho"):
        vazio.cadastrar_produto("Creme", "g", "pote", 0, 10)


def test_configuracao_so_fica_completa_com_receita_e_apelidos_funcionam(vazio):
    gel = vazio.cadastrar_produto("Gel de limpeza", "ml", "frasco", 500, 58, embalagens_fechadas=1,
                                  apelidos=["gel"])
    proc = vazio.cadastrar_procedimento("Limpeza de pele", 180, apelidos=["limpeza"])
    assert not vazio.configuracao_completa()
    vazio.definir_receita(proc, [(gel, 5, False)])
    assert vazio.configuracao_completa()
    registrar(vazio, venda("limpeza", valor=180))
    assert vazio.pote_aberto(gel)["consumo_estimado"] == 5


# ---------------------------------------------------------------- ajustes da análise de erros
def test_perda_maior_que_estoque_pergunta_a_unidade(m):
    # "perdi umas 20 luvas" entendido como 20 caixas = 2.000 luvas, mas só há 200
    prep = m.preparar({"intent": "registrar_perda", "produto": "luva", "quantidade": 20,
                       "unidade": "caixa", "motivo": "caiu"})
    assert prep.perguntas[0].campo == "quantidade_confirmada"
    assert prep.perguntas[0].opcoes[0]["rotulo"] == "Foram 20 un"
    acao = dict(prep.acao, **prep.perguntas[0].opcoes[0]["valor"])
    prep = m.preparar(acao)
    assert prep.pronta and prep.dados["qtd_base"] == 20


def test_perda_maior_que_estoque_pode_ser_confirmada(m):
    prep = m.preparar({"intent": "registrar_perda", "produto": "tonico", "quantidade": 5,
                       "unidade": "frasco", "motivo": "venceu"})
    assert prep.perguntas and prep.perguntas[0].campo == "quantidade_confirmada"
    prep = m.preparar(dict(prep.acao, quantidade_confirmada=True))
    assert prep.pronta


def test_perda_dentro_do_estoque_nao_pergunta(m):
    prep = m.preparar({"intent": "registrar_perda", "produto": "luva", "quantidade": 20, "motivo": "caiu"})
    assert prep.pronta


def test_nome_com_tamanho_da_embalagem_resolve(m):
    toxina = prod(m, "Toxina botulínica")["id"]
    assert m.candidatos("produto", "toxina de 100U") == [toxina]
    assert m.candidatos("produto", "gel 500ml") == [prod(m, "Gel de limpeza facial")["id"]]


# ---------------------------------------------------------------- períodos (correções da validação)
HOJE_QUARTA = date(2026, 9, 23)


@pytest.mark.parametrize("texto, ini, fim, desc", [
    ("nesse mês", date(2026, 9, 1), date(2026, 9, 30), "setembro de 2026"),
    ("de março até agosto", date(2026, 3, 1), date(2026, 8, 31), "de março a agosto de 2026"),
    ("entre março e agosto", date(2026, 3, 1), date(2026, 8, 31), "de março a agosto de 2026"),
    ("de novembro a fevereiro", date(2025, 11, 1), date(2026, 2, 28), "de novembro de 2025 a fevereiro de 2026"),
    ("últimos quatro meses", date(2026, 5, 1), date(2026, 8, 31), "de maio a agosto de 2026"),
    ("ultimos 3 meses", date(2026, 6, 1), date(2026, 8, 31), "de junho a agosto de 2026"),
    ("no último mês", date(2026, 8, 1), date(2026, 8, 31), "agosto de 2026"),
    ("esse ano", date(2026, 1, 1), date(2026, 12, 31), "2026"),
    ("do dia 1 ao dia 15", date(2026, 9, 1), date(2026, 9, 15), "de 01/09 a 15/09/2026"),
    ("de 01/09 a 15/09", date(2026, 9, 1), date(2026, 9, 15), "de 01/09 a 15/09/2026"),
    ("nos últimos dez dias", date(2026, 9, 14), date(2026, 9, 23), "últimos 10 dias (de 14/09 a 23/09/2026)"),
])
def test_periodos(texto, ini, fim, desc):
    assert resolver_periodo(texto, HOJE_QUARTA) == (ini, fim, desc)


@pytest.mark.parametrize("texto", ["desde o começo", "até hoje", "no total", "desde sempre"])
def test_periodo_todo_historico(texto):
    assert resolver_periodo(texto, HOJE_QUARTA)[:2] == (None, None)


def test_periodo_desde_um_mes_vai_ate_hoje():
    assert resolver_periodo("desde março", HOJE_QUARTA)[:2] == (date(2026, 3, 1), HOJE_QUARTA)
    assert resolver_periodo("de março até hoje", HOJE_QUARTA)[:2] == (date(2026, 3, 1), HOJE_QUARTA)


# ---------------------------------------------------------------- consultas novas
@pytest.fixture
def movimento(m):
    registrar(m, venda("limpeza", valor=180))
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    registrar(m, venda("btx", cliente="ana", valor=1200, quantidade=50))
    registrar(m, venda("btx", cliente="ana", valor=0, quantidade=10))        # retoque gratuito
    registrar(m, {"intent": "registrar_despesa", "descricao": "aluguel", "valor": 1200})
    registrar(m, {"intent": "registrar_despesa", "descricao": "energia elétrica", "valor": 200})
    registrar(m, {"intent": "registrar_compra", "produto": "luva", "quantidade": 1, "unidade": "caixa", "valor": 42})
    return m


def c(m, intent, metrica=None, **k):
    return m.consultar({"intent": intent, "metrica": metrica, **k})


def test_gastos_com_despesas_nao_procura_despesa_chamada_despesas(movimento):
    r = c(movimento, "consulta_financeiro", "gastos", descricao="despesas")["resultado"]
    assert r == {"despesas": 1400}
    r = c(movimento, "consulta_financeiro", "gastos", descricao="energia eletrica")["resultado"]
    assert list(r.values()) == [200]            # acento não atrapalha


def test_faturamento_traz_atendimentos_e_periodo(movimento):
    r = c(movimento, "consulta_financeiro", "faturamento", periodo_texto="esse mês")
    assert (r["resultado"], r["atendimentos"], r["periodo"]) == (1560, 4, "setembro de 2026")


def test_saldo_com_estoque_no_historico_todo_e_igual_ao_lucro(movimento):
    r = c(movimento, "consulta_financeiro", "saldo_com_estoque")["resultado"]
    assert r["saldo"] == pytest.approx(r["caixa"] + r["estoque"])
    assert r["gerado"] == pytest.approx(movimento.lucro_negocio()["lucro"])


def test_compra_nao_muda_saldo_com_estoque(m):
    antes = m.saldo_com_estoque()["saldo"]
    registrar(m, {"intent": "registrar_compra", "produto": "luva", "quantidade": 1, "unidade": "caixa", "valor": 42})
    assert m.saldo() == pytest.approx(-42)                           # o caixa cai...
    assert m.saldo_com_estoque()["saldo"] == pytest.approx(antes)    # ...mas o dinheiro virou produto


def test_ticket_medio_com_e_sem_gratuitos(movimento):
    r = c(movimento, "consulta_financeiro", "ticket_medio")["resultado"]
    assert (r["ticket"], r["ticket_pagos"], r["gratuitos"]) == (390, 520, 1)


def test_maior_despesa(movimento):
    r = c(movimento, "consulta_financeiro", "maior_despesa")["resultado"]
    assert (r[0]["descricao"], r[0]["total"]) == ("aluguel", 1200)


def test_mais_vendido_custo_preco_e_prejuizo(movimento):
    assert c(movimento, "consulta_lucratividade", "mais_vendido")["resultado"][0]["procedimento"] in ("Limpeza de pele", "Botox")
    custo = c(movimento, "consulta_lucratividade", "custo_procedimento")["resultado"]
    assert custo[0]["procedimento"] == "Botox" and custo[0]["atendimentos_pagos"] == 1   # retoque não entra
    preco = c(movimento, "consulta_lucratividade", "preco_procedimento")["resultado"]
    assert (preco[0]["procedimento"], preco[0]["preco_medio"]) == ("Botox", 1200)
    prej = c(movimento, "consulta_lucratividade", "prejuizo")["resultado"]
    assert prej["procedimentos"] == []
    assert [(x["procedimento"], x["tipo"], x["vezes"]) for x in prej["atendimentos"]] == [("Botox", "gratuito", 1)]


def test_ranking_de_clientes(movimento):
    visitas = c(movimento, "consulta_clientes", "visitas")["resultado"]
    assert (visitas[0]["cliente"], visitas[0]["atendimentos"]) == ("Ana", 3)
    menos = c(movimento, "consulta_clientes", "valor", ordem="menos")["resultado"]
    assert menos[0]["cliente"] == "Maria"


def test_clientes_inativos_usa_ritmo_de_cada_uma(m):
    for d in ("01/03", "31/03", "30/04"):                     # vinha a cada 30 dias
        registrar(m, venda("limpeza", cliente="tatiane", valor=180, data_texto=d))
    registrar(m, venda("limpeza", cliente="joana", valor=180, data_texto="20/09"))
    r = c(m, "consulta_clientes", "inativos")["resultado"]
    assert [x["cliente"] for x in r] == ["Tatiane"]
    assert r[0]["intervalo_tipico"] == 30 and r[0]["atraso"] > 4


def test_estoque_sem_metrica_pergunta_valor_ou_produtos(m):
    r = c(m, "consulta_estoque")
    assert [o["valor"]["metrica"] for o in r["opcoes"]] == ["valor_parado", "quantidade"]
    assert "pergunta" not in c(m, "consulta_estoque", produto="luva")      # com produto não é ambíguo


def test_estoque_de_produto_ambiguo_pergunta(m):
    assert "pergunta" in c(m, "consulta_estoque", "quantidade", produto="sabonete")


def test_estoque_de_pote_mostra_fechados_e_aberto(m):
    registrar(m, venda("btx", valor=1200, quantidade=6))
    r = c(m, "consulta_estoque", "quantidade", produto="toxina")
    assert r["detalhes"]["Toxina botulínica"] == "1 frasco fechado + cerca de 94 U no aberto"


def test_dias_ate_acabar_e_mais_caro(m):
    for _ in range(3):
        registrar(m, venda("micro", valor=350))
    r = c(m, "consulta_estoque", "acabando")["resultado"]
    assert r[0]["produto"] in ("Cartucho de dermapen", "Ampola de ativo") and r[0]["dias"] is not None
    assert c(m, "consulta_estoque", "mais_caro")["resultado"][0]["produto"] == "Toxina botulínica"


# ---------------------------------------------------------------- produto novo na compra
def test_compra_de_produto_novo_pergunta_o_minimo_e_cadastra_com_estoque_zero(m):
    acao = {"intent": "registrar_compra", "produto": "shampoo", "quantidade": 1, "valor": 10}
    prep = m.preparar(acao)
    assert prep.perguntas[0].opcoes[0]["valor"] == {"produto_novo": True}
    acao["produto_novo"] = True
    assert m.preparar(acao).perguntas[0].campo == "novo_unidade"
    acao["novo_unidade"] = "ml"
    assert m.preparar(acao).perguntas[0].campo == "novo_embalagem"
    acao["novo_embalagem"] = "frasco de 300 ml"
    prep = m.preparar(acao)
    assert prep.pronta and "Produto novo: Shampoo" in prep.resumo
    assert m._um("SELECT 1 FROM produtos WHERE nome = 'Shampoo'") is None   # nada gravado antes de confirmar
    res = m.executar(prep)
    p = prod(m, "Shampoo")
    assert (p["embalagens_fechadas"], p["custo_medio_unit"] * 300) == (1, pytest.approx(10))
    assert m._um("SELECT COUNT(*) FROM movimentacoes_estoque WHERE produto_id = ? AND tipo = 'saldo_inicial'",
                 p["id"])[0] == 0                                      # não passa pelo saldo inicial
    assert any("nenhum procedimento" in a for a in res.alertas)
    assert m.conferir_estoque() == []


def test_acabou_produto_sem_pote_aberto_da_baixa_de_uma_embalagem(m):
    registrar(m, {"intent": "registrar_compra", "produto": "shampoo", "quantidade": 1, "valor": 10,
                  "produto_novo": True, "novo_unidade": "ml", "novo_embalagem": "frasco de 300 ml"})
    registrar(m, {"intent": "registrar_fim_pote", "produto": "shampoo"})
    assert m.estoque_base(prod(m, "Shampoo")) == 0
    assert m.lucro_negocio()["ajustes"] == pytest.approx(10)          # o custo aparece quando acaba
    assert m.conferir_estoque() == []


def test_quando_acaba_um_produto_so_responde_dele(m):
    for _ in range(2):
        registrar(m, venda("limpeza", valor=180))
    r = c(m, "consulta_estoque", "acabando", produto="gaze")["resultado"]
    assert [x["produto"] for x in r] == ["Gaze"]


def test_validacao_da_ia_aceita_consultas_novas_e_ordem():
    from aplicativo import interpretador_ia as ia
    r = ia.validar({"acoes": [{"intent": "consulta_clientes", "metrica": "visitas", "ordem": "menos"},
                              {"intent": "consulta_clientes", "metrica": "inventada", "ordem": "mais"}]})["acoes"]
    assert (r[0]["metrica"], r[0]["ordem"]) == ("visitas", "menos")
    assert (r[1]["metrica"], r[1]["ordem"]) == (None, None)


def test_saldo_com_estoque_de_um_periodo_e_igual_ao_lucro_do_periodo(movimento):
    # comprar produto não muda o resultado; usar produto muda
    r = c(movimento, "consulta_financeiro", "saldo_com_estoque", periodo_texto="esse mês")["resultado"]
    lucro = movimento.lucro_negocio(date(2026, 9, 1), date(2026, 9, 30))["lucro"]
    assert r["resultado"] == pytest.approx(lucro)
    assert r["resultado"] == pytest.approx(r["caixa"] + r["estoque_fim"] - r["estoque_inicio"])


def test_valor_do_estoque_refeito_pelas_movimentacoes_bate_com_hoje(movimento):
    assert movimento.valor_estoque_em(HOJE) == pytest.approx(movimento.valor_parado())


# ---------------------------------------------------------------- versão 3: lucro com ou sem estoque, perdas
def test_lucro_e_resultado_perguntam_com_ou_sem_estoque(movimento):
    for metrica in ("lucro", "resultado"):
        r = c(movimento, "consulta_lucratividade", metrica, periodo_texto="esse mês")
        assert [o["valor"] for o in r["opcoes"]] == [{"estoque": "com"}, {"estoque": "sem"}]


def test_lucro_com_e_sem_estoque(movimento):
    com = c(movimento, "consulta_lucratividade", "lucro", estoque="com")
    sem = c(movimento, "consulta_lucratividade", "lucro", estoque="sem")
    assert com["resultado"]["lucro"] == pytest.approx(movimento.lucro_negocio()["lucro"])
    assert sem["resultado"]["lucro"] == pytest.approx(movimento.saldo())          # só o dinheiro
    assert com["caixa"] == pytest.approx(sem["resultado"]["lucro"])              # cada um traz o outro
    assert sem["lucro_com_estoque"] == pytest.approx(com["resultado"]["lucro"])


def test_resultado_detalhado_fecha_com_o_lucro(movimento):
    for estoque, esperado in (("com", movimento.lucro_negocio()["lucro"]), ("sem", movimento.saldo())):
        r = c(movimento, "consulta_lucratividade", "resultado", estoque=estoque)["resultado"]
        assert r["lucro"] == pytest.approx(esperado)
        assert r["total_entradas"] - r["total_saidas"] == pytest.approx(esperado)
        nomes = [n for n, _ in r["saidas"]]
        assert "Aluguel" in nomes
        assert ("Produtos usados nos atendimentos" in nomes) == (estoque == "com")
        assert ("Compras de produtos à vista" in nomes) == (estoque == "sem")


def test_ativo_e_caixa_mais_estoque(movimento):
    r = c(movimento, "consulta_financeiro", "ativo")["resultado"]
    assert r["total"] == pytest.approx(movimento.saldo() + movimento.valor_parado())


def test_compra_de_material_de_limpeza_vira_despesa(m):
    acao = {"intent": "registrar_compra", "produto": "álcool 70", "quantidade": 2, "valor": 12, "tipo_valor": "cada"}
    opcoes = m.preparar(acao).perguntas[0].opcoes
    assert opcoes[1]["valor"] == {"virar_despesa": True}
    prep = m.preparar({**acao, "virar_despesa": True})
    assert prep.intent == "registrar_despesa" and prep.pronta
    m.executar(prep)
    assert m.despesas() == pytest.approx(24)
    assert m._um("SELECT 1 FROM produtos WHERE nome LIKE 'álcool%'") is None     # não virou produto


def test_resultado_de_um_procedimento_nao_pergunta(movimento):
    r = c(movimento, "consulta_lucratividade", "resultado", procedimento="limpeza")
    assert "pergunta" not in r and r["resultado"]["atendimentos"] == 2


def test_perdas_e_produtos_usados(m):
    registrar(m, {"intent": "registrar_perda", "produto": "tonico", "quantidade": 1, "unidade": "frasco", "motivo": "caiu"})
    registrar(m, venda("limpeza", valor=180))
    p = c(m, "consulta_financeiro", "perdas")["resultado"]
    assert p["produtos"][0]["produto"] == "Loção tônica" and p["total"] == pytest.approx(30)
    u = c(m, "consulta_financeiro", "produtos_usados")["resultado"]
    assert u["total"] == pytest.approx(m.lucro_negocio()["produtos_usados"])     # já com a correção dos potes


def test_adicionar_produto_a_receita(m):
    registrar(m, {"intent": "registrar_compra", "produto": "shampoo", "quantidade": 1, "valor": 10,
                  "produto_novo": True, "novo_unidade": "ml", "novo_embalagem": "frasco de 300 ml"})
    sid, lid = prod(m, "Shampoo")["id"], 1                      # 1 = Limpeza de pele
    m.adicionar_a_receita(lid, sid, 5)
    m.adicionar_a_receita(lid, sid, 6)                           # de novo: troca a quantidade, não duplica
    assert m._um("SELECT COUNT(*), MAX(quantidade) FROM receita_procedimento WHERE produto_id = ?", sid)[:] == (1, 6)
    registrar(m, venda("limpeza", valor=180))
    assert m.estoque_base(prod(m, "Shampoo")) == pytest.approx(294)


# ---------------------------------------------------------------- caixas, fim de qualquer produto e contagem
def test_caixa_de_luvas_vira_registro_de_quanto_durou(m):
    perguntas = []
    for i in range(50):                                    # 2 luvas por limpeza: a caixa de 100 dá 50
        perguntas += [p for p in registrar(m, venda("limpeza", valor=180)).perguntas_pote if "luva" in p["texto"].lower()]
    assert perguntas
    m.responder_pote(perguntas[0]["pote_id"], "sim")
    hist = m.historico_embalagens(prod(m, "Luvas de procedimento")["id"])
    assert len(hist) == 1
    h = hist[0]
    assert (h["atendimentos"], h["por_procedimento"], h["status"]) == (50, {"Limpeza de pele": 50}, "finalizado")
    assert h["rendimento"] == pytest.approx(1.0)
    assert m.conferir_estoque() == []


def test_item_avulso_continua_contado_um_a_um_e_pergunta_no_zero(m):
    pid = m.cadastrar_produto("Touca descartável", "un", "unidade", 1, 0.5, unidades_avulsas=1)
    assert m.produto(pid)["controle"] == "unidade"
    m.adicionar_a_receita(1, pid, 1)                       # 1 touca por limpeza
    r = registrar(m, venda("limpeza", valor=180))
    pergunta = [p for p in r.perguntas_pote if p.get("tipo") == "unidade"]
    assert pergunta and pergunta[0]["produto"] == "Touca descartável"
    m.responder_fim_unidade(pid, "sim")
    assert m.produto(pid)["quantidade_em_estoque"] == 0
    assert m.conferir_estoque() == []


def test_acabou_produto_por_unidade_zera_com_ajuste(m):
    registrar(m, {"intent": "registrar_fim_pote", "produto": "gaze"})
    assert prod(m, "Gaze")["quantidade_em_estoque"] == 0
    assert m.lucro_negocio()["produtos_usados"] == pytest.approx(32)     # as 500 gazes viraram custo
    assert m.conferir_estoque() == []


def test_contagem_de_produto_contado_por_caixa(m):
    registrar(m, {"intent": "registrar_contagem", "produto": "luva", "quantidade": 150})
    p = prod(m, "Luvas de procedimento")
    assert m.estoque_base(p) == 150 and p["embalagens_fechadas"] == 1
    assert m.lucro_negocio()["correcao_inventario"] == pytest.approx(50 * 0.42)   # 50 luvas a menos que a conta
    assert m.lucro_negocio()["produtos_usados"] == 0                               # não é custo de atendimento
    assert m.conferir_estoque() == []


def test_contagem_do_pote_aberto_em_ml(m):
    registrar(m, venda("limpeza", valor=180))                   # abre o gel: 500 − 5 = 495 ml pela conta
    registrar(m, {"intent": "registrar_contagem", "produto": "gel", "quantidade": 300, "unidade": "ml"})
    assert m.estoque_base(prod(m, "Gel de limpeza facial")) == pytest.approx(300 + 500)   # aberto + 1 fechado
    assert m.conferir_estoque() == []


def test_contagem_em_embalagens_com_meia(m):
    # "tenho 1 frasco e meio de tônico" sem nenhum aberto: 1 fechado + meio aberto
    registrar(m, {"intent": "registrar_contagem", "produto": "tonico", "quantidade": 1.5, "unidade": "frasco"})
    p = prod(m, "Loção tônica")
    assert p["embalagens_fechadas"] == 1
    assert m.estoque_base(p) == pytest.approx(500 + 250)
    assert m.conferir_estoque() == []


def test_contagem_maior_que_o_frasco_pergunta(m):
    prep = m.preparar({"intent": "registrar_contagem", "produto": "gel", "quantidade": 800, "unidade": "ml"})
    assert prep.perguntas and prep.perguntas[0].campo == "quantidade"


def test_transcricao_manda_os_nomes_do_estudio_como_dica(m):
    import types
    from aplicativo import interpretador_ia as ia
    recebido = {}
    falso = types.SimpleNamespace(audio=types.SimpleNamespace(transcriptions=types.SimpleNamespace(
        create=lambda **k: recebido.update(k) or types.SimpleNamespace(text=" fiz dermaplaning na ana 150 "))))
    antigo, ia._cliente_openai = ia._cliente_openai, falso
    try:
        assert ia.transcrever(b"audio", m.conn) == "fiz dermaplaning na ana 150"
    finally:
        ia._cliente_openai = antigo
    assert recebido["language"] == "pt" and "Dermaplaning" in recebido["prompt"]


@pytest.mark.parametrize("acao, esperado", [
    ({"metrica": "saldo", "periodo_texto": "agosto"}, ("consulta_lucratividade", "lucro", "sem")),
    ({"metrica": "saldo_com_estoque", "periodo_texto": "agosto"}, ("consulta_lucratividade", "lucro", "com")),
    ({"metrica": "saldo"}, ("consulta_financeiro", "ativo", "sem")),
    ({"metrica": "saldo_com_estoque"}, ("consulta_financeiro", "ativo", "com")),
])
def test_saldo_vira_lucro_ou_ativo(acao, esperado):
    from aplicativo import interpretador_ia as ia
    a = ia.validar({"acoes": [{"intent": "consulta_financeiro", **acao}]})["acoes"][0]
    assert (a["intent"], a["metrica"], a["estoque"]) == esperado



# ---------------------------------------------------------------- venda de produto (para levar para casa)
def test_venda_de_produto_baixa_estoque_e_entra_no_faturamento_e_no_lucro(m):
    protetor = prod(m, "Protetor solar FPS 50")
    custo_bisnaga = protetor["custo_medio_unit"] * protetor["tamanho_embalagem"]
    lucro_antes = m.lucro_negocio()["lucro"]
    res = registrar(m, {"intent": "registrar_venda_produto", "produto": "protetor", "cliente": "ana", "valor": 120})
    assert "ganhou" in res.mensagem
    p = prod(m, "Protetor solar FPS 50")
    assert p["embalagens_fechadas"] == protetor["embalagens_fechadas"] - 1         # uma bisnaga fechada a menos
    assert m.faturamento() == 120 and m.faturamento_servicos() == 0
    assert m.lucro_negocio()["lucro"] - lucro_antes == pytest.approx(120 - custo_bisnaga)
    assert m.conferir_estoque() == []
    v = c(m, "consulta_financeiro", "vendas_produtos")["resultado"]
    assert (v["total"], v["vendas"], v["produtos"][0]["produto"]) == (120, 1, "Protetor solar FPS 50")


def test_venda_de_produto_sem_cliente_e_com_varias_unidades(m):
    prep = m.preparar({"intent": "registrar_venda_produto", "produto": "protetor", "quantidade": 2, "valor": 100})
    assert prep.perguntas and prep.perguntas[0].campo == "tipo_valor"               # 100 cada ou no total?
    registrar(m, {"intent": "registrar_venda_produto", "produto": "protetor", "quantidade": 2, "valor": 100,
                  "tipo_valor": "unitario"})
    assert m.faturamento_produtos() == 200
    assert m.conferir_estoque() == []


def test_venda_de_produto_entra_no_faturamento_da_cliente_e_no_resultado(m):
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    registrar(m, {"intent": "registrar_venda_produto", "produto": "protetor", "cliente": "ana", "valor": 120})
    r = c(m, "consulta_financeiro", "faturamento", cliente="ana")
    assert (r["resultado"], r["servicos"], r["produtos"]) == (300, 180, 120)
    assert c(m, "consulta_financeiro", "faturamento", procedimento="limpeza")["resultado"] == 180
    det = c(m, "consulta_lucratividade", "resultado", estoque="com")["resultado"]
    assert [n for n, _ in det["entradas"]] == ["Procedimentos (1 atendimentos)", "Produtos vendidos (1 vendas)"]
    assert "Custo dos produtos vendidos" in [n for n, _ in det["saidas"]]
    assert det["lucro"] == pytest.approx(m.lucro_negocio()["lucro"])
    assert c(m, "consulta_clientes", "valor")["resultado"][0]["receita"] == 300


def test_saldo_com_estoque_continua_igual_ao_lucro_com_venda_de_produto(m):
    registrar(m, {"intent": "registrar_venda_produto", "produto": "protetor", "valor": 120})
    r = m.saldo_com_estoque()
    assert r["resultado"] == pytest.approx(m.lucro_negocio()["lucro"])


def test_periodo_do_mes_passado_ate_hoje():
    assert resolver_periodo("do ultimo mes até esse", HOJE_QUARTA)[:2] == (date(2026, 8, 1), HOJE_QUARTA)
    assert resolver_periodo("do mês passado até agora", HOJE_QUARTA)[:2] == (date(2026, 8, 1), HOJE_QUARTA)
    assert resolver_periodo("último mês", HOJE_QUARTA)[:2] == (date(2026, 8, 1), date(2026, 8, 31))


@pytest.mark.parametrize("nome, ok", [("Vania", True), ("Ana Paula Souza", True), ("registrou em 4x?", False),
                                      ("180", False), ("qual o lucro", False)])
def test_nome_de_cliente_valido(nome, ok):
    from aplicativo.regras_e_calculos import nome_valido
    assert nome_valido(nome) == ok


def test_venda_de_varias_sessoes_pergunta_se_e_agora_ou_combo(m):
    acao = {**venda("limpeza", cliente="ana", valor=540), "quantidade": 3}
    p = m.preparar(acao)
    assert p.perguntas[0].campo == "repetir"
    registrar(m, {**acao, "repetir": 3})
    assert m._um("SELECT COUNT(*), SUM(valor) FROM vendas")[:] == (3, 540)     # 540 era o total: 180 cada


# ---------------------------------------------------------------- tamanho de embalagem que muda
def test_frasco_de_outro_tamanho_so_desta_vez(m):
    serum = prod(m, "Sérum ácido hialurônico")                     # frasco de 30 ml no catálogo
    antes = m.estoque_base(serum)
    acao = {"intent": "registrar_compra", "produto": "serum", "quantidade": 1, "valor": 160, "tamanho": 50}
    assert m.preparar(acao).perguntas[0].campo == "tamanho_padrao"
    registrar(m, {**acao, "tamanho_padrao": False})
    p = prod(m, "Sérum ácido hialurônico")
    assert m.estoque_base(p) == pytest.approx(antes + 50)            # entrou 50 ml, não 30
    assert p["tamanho_embalagem"] == 30 and "1 de 50 ml" in m.descrever_estoque(p)
    assert m.conferir_estoque() == []


def test_frasco_de_novo_tamanho_padrao(m):
    antes = m.estoque_base(prod(m, "Sérum ácido hialurônico"))
    registrar(m, {"intent": "registrar_compra", "produto": "serum", "quantidade": 1, "valor": 160, "tamanho": 50,
                  "tamanho_padrao": True})
    p = prod(m, "Sérum ácido hialurônico")
    assert p["tamanho_embalagem"] == 50                              # o cadastro mudou...
    assert m.estoque_base(p) == pytest.approx(antes + 50)            # ...e as fechadas antigas continuam de 30
    assert "de 30 ml" in m.descrever_estoque(p)
    # ao abrir, a de 30 ml (antiga) é aberta primeiro: o frasco aberto tem a capacidade certa
    while m.pote_aberto(p["id"]) is None or m.pote_aberto(p["id"])["capacidade"] != 30:
        registrar(m, venda("peeling", valor=250))
        if m.produto(p["id"])["embalagens_fechadas"] == 0 and m.pote_aberto(p["id"])["capacidade"] == 50:
            break
    assert m.conferir_estoque() == []


def test_procedimento_novo_exige_os_produtos(m):
    with pytest.raises(ValueError):
        m.cadastrar_procedimento("Drenagem", 150, produtos=[])
    luva = prod(m, "Luvas de procedimento")["id"]
    pid = m.cadastrar_procedimento("Drenagem", 150, produtos=[{"produto_id": luva, "quantidade": 2}])
    assert m._um("SELECT COUNT(*) FROM receita_procedimento WHERE procedimento_id = ?", pid)[0] == 1


# ---------------------------------------------------------------- combos
def combo(**k):
    return {"intent": "registrar_combo", "cliente": "vania", "valor": 1000,
            "itens": [{"procedimento": "limpeza", "quantidade": 3}, {"procedimento": "peeling", "quantidade": 2}], **k}


def test_combo_entra_no_faturamento_e_deixa_sessoes_de_credito(m):
    res = registrar(m, combo())
    assert "5 sessões" in res.mensagem
    assert m.faturamento() == pytest.approx(1000)
    assert m.estoque_base(prod(m, "Gel de limpeza facial")) == pytest.approx(1000)     # nada usado ainda
    s = c(m, "consulta_clientes", "sessoes", cliente="vania")["resultado"]
    assert sorted((x["procedimento"], x["restam"]) for x in s) == [("Limpeza de pele", 3), ("Peeling", 2)]


def test_sessao_do_combo_vale_zero_e_usa_o_credito(m):
    registrar(m, combo())
    acao = venda("limpeza", cliente="vania")
    p = m.preparar(acao)
    assert p.perguntas[0].campo == "usar_combo"
    res = registrar(m, {**acao, "usar_combo": p.perguntas[0].opcoes[0]["valor"]["usar_combo"]})
    assert "Restam 2" in res.mensagem
    assert m.faturamento() == pytest.approx(1000)                   # a sessão não fatura de novo
    assert m.lucro_negocio()["produtos_usados"] > 0                 # mas o produto usado vira custo nesse dia
    assert c(m, "consulta_lucratividade", "prejuizo")["resultado"]["atendimentos"] == []   # não é prejuízo
    lim = [x for x in c(m, "consulta_lucratividade", "ranking")["resultado"] if x["procedimento"] == "Limpeza de pele"][0]
    assert lim["receita"] > 0                                       # a sessão vale a parte dela do combo
    assert m.conferir_estoque() == []


def test_combo_com_produto_tira_do_estoque_agora(m):
    antes = prod(m, "Protetor solar FPS 50")["embalagens_fechadas"]
    registrar(m, combo(itens=[{"procedimento": "limpeza", "quantidade": 2}, {"produto": "protetor", "quantidade": 1}]))
    assert prod(m, "Protetor solar FPS 50")["embalagens_fechadas"] == antes - 1
    assert m.faturamento() == pytest.approx(1000)                   # serviços + produto = o valor do combo
    assert m.conferir_estoque() == []


def test_combo_sem_itens_pergunta_e_entende_a_lista_escrita(m):
    p = m.preparar(combo(itens=None))
    assert p.perguntas[0].campo == "itens"
    p = m.preparar(combo(itens="3 limpezas, 2 peelings e 1 protetor"))
    assert p.pronta and "3 × Limpeza de pele" in p.resumo and "1 × Protetor solar FPS 50" in p.resumo


def test_tres_limpezas_como_combo(m):
    registrar(m, {**venda("limpeza", cliente="vania", valor=500), "quantidade": 3, "virar_combo": True})
    assert c(m, "consulta_clientes", "sessoes")["resultado"][0]["restam"] == 3


# ---------------------------------------------------------------- parcelamento no crédito
def test_venda_parcelada_entra_inteira_no_lucro_e_aos_poucos_no_caixa(m):
    p = m.preparar({**venda("micro", valor=1200), "parcelas": 4, "forma_pagamento": "cartão de crédito", "valor_confirmado": True})
    assert "4x" in p.resumo and "22/10/2026" in p.resumo            # 1ª parcela no mês seguinte
    m.executar(p)
    assert m.faturamento() == 1200                                   # lucro: inteira na data da venda
    assert m.saldo(date(2026, 9, 1), date(2026, 9, 30)) == 0         # nada entrou em setembro
    assert m.saldo(date(2026, 10, 1), date(2026, 10, 31)) == pytest.approx(300)
    assert m.em_aberto("entrada") == pytest.approx(1200)
    r = c(m, "consulta_financeiro", "a_receber")["resultado"]
    assert r["total"] == pytest.approx(1200) and [x["parcela"] for x in r["parcelas"]] == ["1/4", "2/4", "3/4", "4/4"]


def test_compra_parcelada_sai_aos_poucos_e_vira_conta_a_pagar(m):
    registrar(m, {"intent": "registrar_compra", "produto": "toxina", "quantidade": 4, "valor": 4000,
                  "tipo_valor": "total", "parcelas": 4, "valor_confirmado": True})
    assert m.em_aberto("saida") == pytest.approx(4000)
    assert m.saldo(date(2026, 9, 1), date(2026, 9, 30)) == 0
    assert m.saldo(date(2026, 12, 1), date(2026, 12, 31)) == pytest.approx(-1000)
    a = c(m, "consulta_financeiro", "ativo")["resultado"]
    assert a["a_pagar"] == pytest.approx(4000) and a["patrimonio"] == pytest.approx(a["total"] - 4000)


def test_resultado_continua_fechando_com_parcelas(m):
    registrar(m, {**venda("micro", valor=1200), "parcelas": 3, "valor_confirmado": True})
    registrar(m, {"intent": "registrar_despesa", "descricao": "curso", "valor": 900, "parcelas": 3})
    registrar(m, venda("limpeza", valor=180))
    r = m.saldo_com_estoque(date(2026, 9, 1), date(2026, 9, 30))
    assert r["resultado"] == pytest.approx(m.lucro_negocio(date(2026, 9, 1), date(2026, 9, 30))["lucro"])
    det = c(m, "consulta_lucratividade", "resultado", estoque="sem", periodo_texto="esse mês")["resultado"]
    assert det["lucro"] == pytest.approx(m.saldo(date(2026, 9, 1), date(2026, 9, 30)))


def test_taxa_da_maquininha_no_credito(m):
    m.definir_taxa("credito_parcelado", 5)                            # "5" = 5%
    registrar(m, {**venda("micro", valor=1000), "parcelas": 2, "valor_confirmado": True})
    assert m.em_aberto("entrada") == pytest.approx(950)             # recebe sem a taxa
    assert m.despesas() == pytest.approx(50)                         # a taxa vira despesa (no lucro)...
    assert m.saldo() == 0                                            # ...mas não sai do caixa


def test_combo_parcelado(m):
    registrar(m, combo(parcelas=5, valor=5000))
    assert m.faturamento() == pytest.approx(5000) and m.em_aberto("entrada") == pytest.approx(5000)


def test_periodos_futuros():
    assert resolver_periodo("mês que vem", HOJE_QUARTA)[:2] == (date(2026, 10, 1), date(2026, 10, 31))
    assert resolver_periodo("próximo mês", HOJE_QUARTA)[:2] == (date(2026, 10, 1), date(2026, 10, 31))


def test_caixa_do_mes_atual_nao_conta_parcela_que_ainda_nao_caiu(m):
    registrar(m, {**venda("micro", valor=900, data_texto="25/08"), "parcelas": 3, "valor_confirmado": True})
    # parcela de 25/09 ainda não caiu (hoje é 22/09); a de outubro é previsão do mês que vem
    assert m.saldo(date(2026, 9, 1), date(2026, 9, 30)) == 0
    assert m.saldo(date(2026, 10, 1), date(2026, 10, 31)) == pytest.approx(300)


def test_consulta_de_cliente_com_nome_repetido_pergunta_qual(m):
    registrar(m, venda("limpeza", cliente="beatriz moreira", valor=180))
    registrar(m, venda("limpeza", cliente="beatriz dias", valor=150))
    r = c(m, "consulta_financeiro", "faturamento", cliente="beatriz")
    assert [o["rotulo"] for o in r["opcoes"]] == ["Beatriz Dias", "Beatriz Moreira"]
    assert c(m, "consulta_financeiro", "faturamento", cliente="Beatriz Dias")["resultado"] == 150


# ---------------------------------------------------------------- conversa de 23/09 22h47
def test_cliente_que_mais_comprou_servicos_ou_produtos(m):
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    registrar(m, {"intent": "registrar_venda_produto", "produto": "protetor", "cliente": "maria", "valor": 300,
                  "valor_confirmado": True})
    assert c(m, "consulta_clientes", "valor", tipo_venda="servicos")["resultado"][0]["cliente"] == "Ana"
    assert c(m, "consulta_clientes", "valor", tipo_venda="produtos")["resultado"][0]["cliente"] == "Maria"


def test_lista_de_combos_e_de_vendas_no_credito(m):
    registrar(m, combo(parcelas=4))
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    cb = c(m, "consulta_financeiro", "lista_combos")["resultado"]
    assert len(cb["combos"]) == 1 and cb["combos"][0]["pagamento"] == "crédito 4x"
    cred = c(m, "consulta_financeiro", "lista_vendas", forma_pagamento="credito")["resultado"]
    assert [x["tipo"] for x in cred["linhas"]] == ["combo"]


def test_simulacao_com_sessoes_de_combo_e_despesas_do_mes(m):
    r = c(m, "consulta_simulacao", itens=[{"procedimento": "limpeza", "quantidade": 2, "combo": True},
                                          {"procedimento": "limpeza", "quantidade": 3}], despesas=2000)["resultado"]
    assert r["receita"] == 3 * 180                          # as 2 do combo não trazem receita...
    assert r["custo_produtos"] > 0 and r["despesas_fixas"] == 2000


def test_meta_de_lucro(movimento):
    r = c(movimento, "consulta_simulacao", meta_lucro=7000)["resultado"]
    assert r["venda_sem_estoque"] == pytest.approx(7000 + r["despesas"])
    assert r["venda_com_estoque"] >= 7000 + r["despesas"]    # precisa vender mais que a meta + despesas



# ---------------------------------------------------------------- forma de pagamento e taxas
def test_venda_sem_forma_de_pagamento_pergunta(m):
    m.conn.execute("UPDATE configuracao SET valor = 1 WHERE chave = 'exigir_forma_pagamento'")
    p = m.preparar(venda("limpeza", valor=180))
    assert p.perguntas[0].campo == "forma_pagamento" and len(p.perguntas[0].opcoes) == 6
    p = m.preparar({**venda("limpeza", valor=180), "forma_pagamento": "credito_parcelado"})
    assert p.perguntas[0].campo == "parcelas"                        # parcelado: em quantas vezes?
    assert m.preparar({**venda("limpeza", valor=180), "forma_pagamento": "pix"}).pronta
    assert m.preparar({**venda("btx", valor=0, quantidade=10)}).pronta   # retoque de graça: não pergunta


def test_taxa_do_debito_sai_do_caixa_e_entra_no_lucro(m):
    m.definir_taxa("debito", 0.02)
    registrar(m, {**venda("limpeza", valor=200), "forma_pagamento": "debito"})
    assert m.despesas() == pytest.approx(4)
    assert m.saldo() == pytest.approx(196)                           # entrou 200, a maquininha ficou com 4
    assert m._um("SELECT taxa_pagamento FROM vendas")[0] == pytest.approx(0.02)


def test_mudar_a_taxa_pelo_chat_nao_mexe_nas_vendas_antigas(m):
    m.definir_taxa("credito", 0.03)
    registrar(m, {**venda("limpeza", valor=100), "forma_pagamento": "credito"})
    p = m.preparar({"intent": "configurar_taxa", "forma_pagamento": "credito", "taxa": 4.5})
    assert "de 3,00% para 4,50%" in p.resumo
    m.executar(p)
    assert m.taxa_de("credito") == pytest.approx(0.045)
    registrar(m, {**venda("limpeza", valor=100), "forma_pagamento": "credito"})
    t = c(m, "consulta_financeiro", "taxas")["resultado"]
    assert t["total"] == pytest.approx(3 + 4.5)                      # a primeira venda ficou com 3%
    assert m.preparar({"intent": "configurar_taxa", "taxa": 2}).perguntas[0].campo == "forma_pagamento"


# ---------------------------------------------------------------- mudar o cadastro pelo chat
def alt(**k):
    return {"intent": "alterar_cadastro", **k}


def test_mudar_preco_de_procedimento(m):
    p = m.preparar(alt(alteracao="preco", procedimento="limpeza", valor=200))
    assert "de R$ 180,00 para R$ 200,00" in p.resumo
    m.executar(p)
    assert m.procedimento(1)["preco_padrao"] == 200


def test_mudar_quantidade_e_colocar_ou_tirar_produto(m):
    gel = prod(m, "Gel de limpeza facial")["id"]
    registrar(m, alt(alteracao="quantidade", procedimento="limpeza", produto="gel", quantidade=8, unidade="ml"))
    assert m._receita(1)[gel]["quantidade"] == 8
    registrar(m, alt(alteracao="adicionar_produto", procedimento="limpeza", produto="serum", quantidade=1))
    assert prod(m, "Sérum ácido hialurônico")["id"] in m._receita(1)
    registrar(m, alt(alteracao="remover_produto", procedimento="limpeza", produto="serum"))
    assert prod(m, "Sérum ácido hialurônico")["id"] not in m._receita(1)


def test_trocar_produto_mantem_a_quantidade_se_a_medida_for_a_mesma(m):
    sab, gel = prod(m, "Sabonete LHA microbolhas")["id"], prod(m, "Gel de limpeza facial")["id"]
    m.adicionar_a_receita(1, sab, 4)
    p = m.preparar(alt(alteracao="trocar_produto", procedimento="limpeza", produto="gel", produto_sai="sabonete lha"))
    assert p.pronta and "tirar Sabonete LHA microbolhas" in p.resumo
    antes = m._receita(1)[gel]["quantidade"]
    m.executar(p)
    r = m._receita(1)
    assert sab not in r and r[gel]["quantidade"] == 4          # o gel passa a usar os 4 ml do sabonete
    assert antes != 4


def test_nao_deixa_procedimento_sem_produto(m):
    pid = m.cadastrar_procedimento("Drenagem", 150, produtos=[{"produto_id": prod(m, "Luvas de procedimento")["id"],
                                                               "quantidade": 2}])
    p = m.preparar(alt(alteracao="remover_produto", procedimento="drenagem", produto="luva"))
    assert not p.pronta and "pelo menos um" in p.perguntas[0].texto


def test_procedimento_novo_pelo_chat(m):
    p = m.preparar(alt(alteracao="novo_procedimento", procedimento="drenagem", valor=150,
                       itens=[{"produto": "luvas", "quantidade": 2}, {"produto": "gaze", "quantidade": 4}]))
    assert p.pronta and "Procedimento novo: Drenagem, R$ 150,00" in p.resumo
    m.executar(p)
    pid = m.candidatos("procedimento", "drenagem")[0]
    assert len(m._receita(pid)) == 2
    registrar(m, venda("drenagem", valor=150))               # já dá para atender
    assert m.preparar(alt(alteracao="novo_procedimento", procedimento="drenagem", valor=150,
                          itens=[{"produto": "gaze", "quantidade": 1}])).perguntas[0].campo == "procedimento"


def test_procedimento_novo_com_a_lista_escrita(m):
    p = m.preparar(alt(alteracao="novo_procedimento", procedimento="drenagem", valor=150,
                       itens="2 luvas, 4 gazes e 10 g de hidratante"))
    assert p.pronta and "10 g de Creme hidratante facial" in p.resumo and "2 un de Luvas de procedimento" in p.resumo
    p = m.preparar(alt(alteracao="novo_procedimento", procedimento="drenagem", valor=150,
                       itens="2 luvas e 10 ml de hidratante"))
    assert not p.pronta                                      # hidratante é medido em g: pergunta a medida
    assert m.interpretar_itens("15g de argila + 2,5 ml de serum") == [
        {"nome": "argila", "quantidade": 15, "unidade": "g"}, {"nome": "serum", "quantidade": 2.5, "unidade": "ml"}]


@pytest.mark.parametrize("acao, esperado", [
    ({"intent": "consulta_clientes", "metrica": "valor", "cliente": "Renata"}, ("consulta_financeiro", "faturamento")),
    ({"intent": "consulta_clientes", "metrica": "gasto_total", "cliente": "Renata"}, ("consulta_financeiro", "faturamento")),
    ({"intent": "consulta_clientes", "metrica": "visitas", "cliente": "Camila"}, ("consulta_financeiro", "atendimentos")),
    ({"intent": "consulta_clientes", "metrica": "sessoes", "cliente": "Luana"}, ("consulta_clientes", "sessoes")),
    ({"intent": "consulta_clientes", "metrica": "valor"}, ("consulta_clientes", "valor")),
])
def test_pergunta_sobre_uma_cliente_nao_vira_ranking(acao, esperado):
    from aplicativo import interpretador_ia as ia
    a = ia.validar({"acoes": [acao]})["acoes"][0]
    assert (a["intent"], a["metrica"]) == esperado


# ---------------------------------------------------------------- conversa de 29/09 01h38
def test_cliente_que_nao_existe_avisa(movimento):
    r = c(movimento, "consulta_financeiro", "atendimentos", cliente="igor")
    assert "Não encontrei nenhuma cliente chamada Igor" in r["aviso"]
    assert "Ana" in c(movimento, "consulta_financeiro", "faturamento", cliente="anna")["aviso"]   # sugere a parecida


def test_lista_de_vendas_so_de_servicos_ou_de_produtos(m):
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    registrar(m, {"intent": "registrar_venda_produto", "produto": "protetor", "cliente": "ana", "valor": 120,
                  "valor_confirmado": True})
    prod_ = c(m, "consulta_financeiro", "lista_vendas", tipo_venda="produtos")["resultado"]
    serv = c(m, "consulta_financeiro", "lista_vendas", tipo_venda="servicos")["resultado"]
    assert [l["tipo"] for l in prod_["linhas"]] == ["produto"] and prod_["total"] == 120
    assert [l["tipo"] for l in serv["linhas"]] == ["procedimento"] and serv["total"] == 180


def test_meses_do_periodo_para_a_media(m):
    assert m.meses_no_periodo(date(2026, 1, 1), date(2026, 6, 30)) == 6                  # meses completos: exatos
    assert m.meses_no_periodo(date(2026, 6, 1), date(2026, 8, 31)) == 3
    assert m.meses_no_periodo(date(2026, 9, 1), date(2026, 9, 15)) == pytest.approx(15 / 30)   # mês em parte


def test_meta_que_ainda_falta_desconta_o_que_ja_foi_feito(movimento):
    cheia = c(movimento, "consulta_simulacao", meta_lucro=5000)["resultado"]
    resto = c(movimento, "consulta_simulacao", meta_lucro=5000, restante=True)["resultado"]
    assert resto["lucro_ja"] == pytest.approx(movimento.lucro_negocio(date(2026, 9, 1), date(2026, 9, 22))["lucro"])
    assert resto["venda_sem_estoque"] < cheia["venda_sem_estoque"] + 1e-9 or resto["lucro_ja"] < 0


@pytest.mark.parametrize("escrito, esperado", [("piling", "Peeling"), ("pilings", "Peeling"), ("pelling", "Peeling"),
                                                ("limpezas", "Limpeza de pele"), ("botox", "Botox")])
def test_nome_de_procedimento_escrito_como_se_fala(m, escrito, esperado):
    achado = m._resolver_item(escrito, "procedimento")
    assert achado and achado[1]["nome"] == esperado


def test_pelo_som_nao_confunde_procedimentos_diferentes(m):
    assert m.candidatos("procedimento", "piling") != m.candidatos("procedimento", "limpeza")



# ---------------------------------------------------------------- inventário completo
def test_previa_do_inventario_nao_grava(m):
    antes = m.estoque_base(prod(m, "Luvas de procedimento"))
    p = m.previa_inventario([{"produto_id": prod(m, "Luvas de procedimento")["id"], "fechadas": 1}])
    assert p["linhas"][0]["diferenca"] == pytest.approx(-100)
    assert m.estoque_base(prod(m, "Luvas de procedimento")) == antes          # nada mudou ainda


def test_inventario_aplica_tudo_e_separa_a_correcao(m):
    registrar(m, venda("limpeza", valor=180))                                  # abre o gel (495 ml no aberto)
    gel, luva, tox = (prod(m, n)["id"] for n in ("Gel de limpeza facial", "Luvas de procedimento", "Toxina botulínica"))
    lucro_antes = m.lucro_negocio()["lucro"]
    r = m.aplicar_inventario([{"produto_id": gel, "aberto": "metade"},           # 250 ml no aberto
                              {"produto_id": luva, "fechadas": 0},
                              {"produto_id": tox}])                            # em branco: não muda
    assert len(r["linhas"]) == 2
    assert m.estoque_base(m.produto(gel)) == pytest.approx(500 + 250)
    l = m.lucro_negocio()
    assert l["correcao_inventario"] == pytest.approx(-r["valor_total"])        # o que sumiu vira correção
    assert l["lucro"] == pytest.approx(lucro_antes + r["valor_total"])
    assert m.conferir_estoque() == []
    assert not m.precisa_inventario()                                          # já fez neste mês


def test_lembrete_de_inventario_no_comeco_do_mes(m):
    m.hoje = lambda: date(2026, 10, 3)
    assert m.precisa_inventario()
    m.aplicar_inventario([])
    assert not m.precisa_inventario()


# ---------------------------------------------------------------- corrigir, apagar e estornar
def corr(**k):
    return {"intent": "corrigir_registro", **k}


def test_editar_valor_de_uma_venda(m):
    m.definir_taxa("credito_parcelado", 5)
    registrar(m, {**venda("limpeza", cliente="ana", valor=180), "forma_pagamento": "credito", "parcelas": 2})
    p = m.preparar(corr(alvo="venda", correcao="editar", cliente="ana", valor=150))
    assert p.pronta and "valor para R$ 150,00" in p.resumo
    m.executar(p)
    assert m.faturamento() == 150
    assert m.em_aberto("entrada") == pytest.approx(150 * 0.95)          # parcelas e taxa refeitas
    assert m.despesas() == pytest.approx(150 * 0.05)
    assert m._um("SELECT COUNT(*) FROM alteracoes WHERE acao = 'editar'")[0] == 1


def test_apagar_venda_devolve_o_estoque(m):
    antes = {n: m.estoque_base(prod(m, n)) for n in ("Gel de limpeza facial", "Luvas de procedimento")}
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    registrar(m, corr(alvo="venda", correcao="cancelar", ultimo=True))
    assert m.faturamento() == 0 and m.lucro_negocio()["produtos_usados"] == 0
    for n, v in antes.items():
        assert m.estoque_base(prod(m, n)) == pytest.approx(v)
    assert m.conferir_estoque() == []


def test_apagar_sessao_de_combo_devolve_a_sessao(m):
    registrar(m, combo())
    acao = venda("limpeza", cliente="vania")
    p = m.preparar(acao)
    registrar(m, {**acao, "usar_combo": p.perguntas[0].opcoes[0]["valor"]["usar_combo"]})
    registrar(m, corr(alvo="venda", correcao="cancelar", cliente="vania", ultimo=True))
    s = {x["procedimento"]: x["restam"] for x in c(m, "consulta_clientes", "sessoes")["resultado"]}
    assert s["Limpeza de pele"] == 3


def test_estorno_de_combo_cancela_sessoes_e_reduz_faturamento(m):
    registrar(m, combo(valor=1000))
    p = m.preparar(corr(alvo="combo", correcao="cancelar", cliente="vania"))
    assert p.pronta                                                        # nenhuma sessão feita: pode apagar
    registrar(m, corr(alvo="combo", correcao="estornar", cliente="vania", valor=500))
    assert m.faturamento() == pytest.approx(500)
    assert m.saldo() == pytest.approx(500)                                 # entrou 1000, devolveu 500
    assert c(m, "consulta_clientes", "sessoes")["resultado"] == []
    det = c(m, "consulta_lucratividade", "resultado", estoque="com")["resultado"]
    assert det["lucro"] == pytest.approx(m.lucro_negocio()["lucro"])
    assert m.preparar(corr(alvo="combo", correcao="estornar", cliente="vania", valor=900)).perguntas     # passa do pago


def test_apagar_compra_e_corrigir_valor_da_compra(m):
    luva = prod(m, "Luvas de procedimento")
    registrar(m, {"intent": "registrar_compra", "produto": "luva", "quantidade": 1, "unidade": "caixa", "valor": 60,
                  "valor_confirmado": True})
    registrar(m, corr(alvo="compra", correcao="editar", produto="luva", valor=42))
    assert m.compras() == pytest.approx(42)
    registrar(m, corr(alvo="compra", correcao="cancelar", produto="luva"))
    p = prod(m, "Luvas de procedimento")
    assert m.compras() == 0 and p["embalagens_fechadas"] == luva["embalagens_fechadas"]
    assert p["custo_medio_unit"] == pytest.approx(luva["custo_medio_unit"])
    assert m.conferir_estoque() == []


def test_nao_apaga_compra_ja_usada(m):
    registrar(m, {"intent": "registrar_compra", "produto": "cartucho", "quantidade": 1, "unidade": "caixa", "valor": 150,
                  "valor_confirmado": True})
    perguntas = []
    for _ in range(10):                                                     # acaba a caixa antiga...
        perguntas += registrar(m, venda("micro", valor=350)).perguntas_pote
    m.responder_pote([p for p in perguntas if "cartucho" in p["texto"].lower()][0]["pote_id"], "sim")
    registrar(m, venda("micro", valor=350))                                 # ...e abre a caixa que foi comprada
    assert m.preparar(corr(alvo="compra", correcao="cancelar", produto="cartucho")).perguntas


def test_varias_vendas_parecidas_pergunta_qual(m):
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    registrar(m, venda("limpeza", cliente="maria", valor=180))
    p = m.preparar(corr(alvo="venda", correcao="cancelar", procedimento="limpeza"))
    assert p.perguntas[0].campo == "registro_id" and len(p.perguntas[0].opcoes) == 2


def test_corrigir_so_a_data_de_uma_compra_ja_usada(m):
    registrar(m, {"intent": "registrar_compra", "produto": "gel", "quantidade": 1, "unidade": "frasco", "valor": 58,
                  "valor_confirmado": True, "parcelas": 2})
    perguntas = []
    for _ in range(400):                             # usa os frascos antigos até acabar e abre o que foi comprado
        perguntas += [p for p in registrar(m, venda("limpeza", valor=180)).perguntas_pote if "gel" in p["texto"].lower()]
        if perguntas:
            m.responder_pote(perguntas.pop()["pote_id"], "sim")
            if m.produto(prod(m, "Gel de limpeza facial")["id"])["embalagens_fechadas"] < 1:
                break
    assert m.preparar(corr(alvo="compra", correcao="editar", produto="gel", ultimo=True, valor=70)).perguntas   # valor: não
    registrar(m, corr(alvo="compra", correcao="editar", produto="gel", ultimo=True, nova_data="10"))            # data: sim
    assert m._um("SELECT data FROM movimentacoes_estoque WHERE tipo = 'compra' ORDER BY id DESC")[0] == "2026-09-10"
    assert m._um("SELECT MIN(data) FROM parcelas WHERE sentido = 'saida'")[0] == \
        m._primeira_fatura(date(2026, 9, 10)).isoformat()                                  # parcelas refeitas
    assert m.conferir_estoque() == []


# ---------------------------------------------------------------- conversa fora do contexto: a trava
@pytest.mark.parametrize("texto, ok", [
    ("Bom dia! Quer registrar um atendimento ou ver como está o mês?", True),
    ("Margem de lucro é quanto sobra de cada venda depois de pagar os custos.", True),
    ("Você faturou bem este mês!", False),                                     # dado do estúdio: não
    ("Seu faturamento de R$ 6.420,00 foi ótimo.", False),                      # valor: não
    ("Para a testa, use 20 unidades de toxina.", False),                       # orientação técnica: não
])
def test_trava_da_conversa_fora_do_contexto(texto, ok):
    from aplicativo import interpretador_ia as ia
    assert ia.texto_livre_seguro(texto) == ok


def test_texto_livre_so_na_conversa_fora_do_contexto():
    from aplicativo import interpretador_ia as ia
    a = ia.validar({"acoes": [{"intent": "consulta_financeiro", "metrica": "faturamento", "texto": "oi"},
                              {"intent": "fora_do_escopo", "texto": "Bom dia!"}]})["acoes"]
    assert a[0]["texto"] is None and a[1]["texto"] == "Bom dia!"


# ---------------------------------------------------------------- mês a mês (gráficos)
def test_serie_mensal_soma_o_mesmo_que_o_periodo(movimento):
    s = c(movimento, "consulta_financeiro", "faturamento", mes_a_mes=True, periodo_texto="2026")["resultado"]
    assert [x["mes"] for x in s["meses"]][:2] == ["jan/26", "fev/26"] and s["meses"][-1]["mes"] == "set/26"
    assert sum(x["valor"] for x in s["meses"]) == pytest.approx(movimento.faturamento(date(2026, 1, 1), date(2026, 9, 22)))
    assert s["meses"][-1]["parcial"]                                    # setembro ainda não acabou


def test_lucro_mes_a_mes_pergunta_com_ou_sem_estoque(movimento):
    assert "pergunta" in c(movimento, "consulta_lucratividade", "lucro", mes_a_mes=True)
    s = c(movimento, "consulta_lucratividade", "lucro", mes_a_mes=True, estoque="sem")["resultado"]
    assert len(s["meses"]) == 12 and not s["com_estoque"]


# ---------------------------------------------------------------- etapa 2: pagamentos
def test_maquininhas_e_faixas_de_parcelas(m):
    stone = m.cadastrar_maquininha("Stone")
    m.definir_faixas(stone, [(2, 6, 4.5), (7, 12, 6.9)])
    m.definir_taxa("debito", 1.5, maquininha_id=stone)
    assert m.taxa_de("credito", 4, stone) == pytest.approx(0.045)
    assert m.taxa_de("credito", 10, stone) == pytest.approx(0.069)
    assert m.taxa_de("debito", 1, stone) == pytest.approx(0.015)
    assert m.taxa_de("debito", 1) == 0                                   # a padrão continua em 0%
    registrar(m, {**venda("micro", valor=1000), "parcelas": 10, "maquininha": "stone", "valor_confirmado": True})
    assert m.em_aberto("entrada") == pytest.approx(1000 * (1 - 0.069))


def test_pagamento_dividido(m):
    m.definir_taxa("credito_parcelado", 5)
    p = m.preparar({**venda("micro", valor=350),
                    "pagamentos": [{"forma": "pix", "valor": 150}, {"forma": "credito", "parcelas": 2}]})
    assert p.pronta and "R$ 150,00 no pix + R$ 200,00 no crédito em 2x" in p.resumo
    m.executar(p)
    assert m.faturamento() == 350
    assert m.saldo() == pytest.approx(150)                               # o pix entrou hoje...
    assert m.em_aberto("entrada") == pytest.approx(200 * 0.95)           # ...o crédito, em parcelas
    lv = c(m, "consulta_financeiro", "lista_vendas")["resultado"]["linhas"]
    assert "pix" in lv[0]["pagamento"] and "crédito 2x" in lv[0]["pagamento"]


def test_entrada_mais_parcelas_escrita(m):
    assert m.interpretar_pagamentos("200 de entrada e o resto em 3x") == [
        {"valor": 200.0, "forma": "dinheiro"}, {"parcelas": 3, "forma": "credito"}]
    assert m.interpretar_pagamentos("metade no pix e metade no cartão") == [
        {"fracao": 0.5, "forma": "pix"}, {"fracao": 0.5, "forma": "credito"}]
    registrar(m, {**venda("micro", valor=350), "pagamentos": "metade no pix e metade no cartão"})
    assert m.saldo() == pytest.approx(175)


def test_pagamento_dividido_que_nao_fecha_pergunta(m):
    p = m.preparar({**venda("micro", valor=350), "pagamentos": [{"forma": "pix", "valor": 100}, {"forma": "debito", "valor": 100}]})
    assert p.perguntas[0].campo == "pagamentos" and "somam R$ 200,00" in p.perguntas[0].texto


def test_fatura_do_cartao_da_dona(m):
    m.definir_cartao(25, 5)
    assert m._primeira_fatura(date(2026, 9, 20)) == date(2026, 10, 5)    # antes do fechamento: vence dia 5 seguinte
    assert m._primeira_fatura(date(2026, 9, 26)) == date(2026, 11, 5)    # depois: vai para a outra fatura
    m.definir_cartao(3, 20)
    assert m._primeira_fatura(date(2026, 9, 2)) == date(2026, 9, 20)     # vence no mesmo mês


def test_primeira_compra_no_credito_pergunta_o_cartao(vazio):
    vazio.conn.execute("UPDATE configuracao SET valor = 0 WHERE chave IN ('cartao_fechamento', 'cartao_vencimento')")
    luva = vazio.cadastrar_produto("Luva", "un", "caixa", 100, 0.4)
    acao = {"intent": "registrar_despesa", "descricao": "curso", "valor": 900, "parcelas": 3}
    assert vazio.preparar(acao).perguntas[0].campo == "cartao"
    p = vazio.preparar({**acao, "cartao": "fecha dia 25 e vence dia 5"})
    assert p.pronta and vazio.cfg_ou("cartao_fechamento", 0) == 25


def test_taxa_pelo_chat_por_maquininha_e_faixa(m):
    stone = m.cadastrar_maquininha("Stone")
    m.definir_faixas(stone, [(2, 6, 4.5), (7, 12, 6.9)])
    p = m.preparar({"intent": "configurar_taxa", "forma_pagamento": "credito", "parcelas": 10, "taxa": 7, "maquininha": "stone"})
    assert "de 7 a 12x na Stone: de 6,90% para 7,00%" in p.resumo
    m.executar(p)
    assert m.taxa_de("credito", 10, stone) == pytest.approx(0.07) and m.taxa_de("credito", 4, stone) == pytest.approx(0.045)
    p = m.preparar({"intent": "configurar_taxa", "forma_pagamento": "debito", "taxa": 1.2, "maquininha": "infinitepay"})
    assert p.perguntas[0].opcoes[0]["valor"] == {"criar_maquininha": True}
    registrar(m, {"intent": "configurar_taxa", "forma_pagamento": "debito", "taxa": 1.2, "maquininha": "infinitepay",
                  "criar_maquininha": True})
    assert m.taxa_de("debito", 1, m.maquininha_por_nome("infinitepay")) == pytest.approx(0.012)


def test_antecipacao_de_parcelas(m):
    m.definir_taxa("credito_parcelado", 5)
    registrar(m, {**venda("micro", cliente="juliana", valor=1000), "parcelas": 4, "valor_confirmado": True})
    lucro_antes = m.lucro_negocio()["lucro"]
    p = m.preparar({"intent": "registrar_antecipacao", "cliente": "juliana"})
    assert p.perguntas[0].campo == "taxa"
    registrar(m, {"intent": "registrar_antecipacao", "cliente": "juliana", "taxa": 3})
    assert m.em_aberto("entrada") == 0
    assert m.saldo() == pytest.approx(950 * 0.97)                       # entrou tudo hoje, sem as duas taxas
    assert m.lucro_negocio()["lucro"] == pytest.approx(lucro_antes - 950 * 0.03)
    r = m.saldo_com_estoque()
    assert r["resultado"] == pytest.approx(m.lucro_negocio()["lucro"])


def test_cartao_pelo_chat(m):
    registrar(m, {"intent": "configurar_cartao", "dia_fechamento": 20, "dia_vencimento": 28})
    assert m.cfg_ou("cartao_fechamento", 0) == 20 and m._primeira_fatura(date(2026, 9, 10)) == date(2026, 9, 28)


def test_escolher_dividido_pergunta_como_e_aceita_a_frase(m):
    m.conn.execute("UPDATE configuracao SET valor = 1 WHERE chave = 'exigir_forma_pagamento'")
    p = m.preparar({**venda("limpeza", valor=180), "forma_pagamento": "dividido"})
    assert p.perguntas[0].campo == "pagamentos"
    p = m.preparar({**venda("limpeza", valor=180), "forma_pagamento": "dividido",
                    "pagamentos": "100 no pix e o resto no cartao em 2x"})
    assert p.pronta and "R$ 100,00 no pix + R$ 80,00 no crédito em 2x" in p.resumo


def test_correcao_de_venda_com_produto_vira_venda_de_produto():
    from aplicativo import interpretador_ia as ia
    a = ia.validar({"acoes": [{"intent": "corrigir_registro", "alvo": "venda", "correcao": "cancelar",
                               "produto": "protetor", "cliente": "ana"}]})["acoes"][0]
    assert a["alvo"] == "venda_produto"


@pytest.mark.parametrize("escrito, esperado", [("seruns", "Sérum ácido hialurônico"), ("séruns", "Sérum ácido hialurônico"),
                                                ("luvas", "Luvas de procedimento"), ("protetores", "Protetor solar FPS 50")])
def test_plural_de_produto(m, escrito, esperado):
    ids = m.candidatos("produto", escrito)
    assert len(ids) == 1 and m.produto(ids[0])["nome"] == esperado


def test_periodo_no_futuro_e_previsao_nao_consulta(movimento):
    r = c(movimento, "consulta_financeiro", "faturamento", periodo_texto="mês que vem")
    assert "previsão" in r["aviso"] and "resultado" not in r
    assert "resultado" in c(movimento, "consulta_financeiro", "a_pagar", periodo_texto="mês que vem")   # parcelas: pode


# ---------------------------------------------------------------- etapa 3: despesas fixas e fluxo de caixa






def test_fluxo_de_caixa_previsto(movimento):
    r = c(movimento, "consulta_financeiro", "fluxo_caixa", quantidade=3)["resultado"]
    assert len(r["linhas"]) == 4 and r["linhas"][0]["mes"].endswith("(resto)")
    assert r["linhas"][1]["despesas"] == pytest.approx(movimento.despesa_mensal_media())   # a média das despesas
    saldo = r["caixa_hoje"]
    for l in r["linhas"]:
        saldo += l["entra"] - l["sai"]
        assert l["saldo"] == pytest.approx(saldo)




# ---------------------------------------------------------------- etapa 4: resumos
def test_resumo_do_dia(m):
    registrar(m, {**venda("limpeza", cliente="ana", valor=180), "data_texto": "ontem"})
    r = m.resumo_dia()
    tipos = {x["tipo"] for x in r["itens"]}
    assert "ontem" in tipos
    assert "1 atendimento e R$ 180,00" in next(x["texto"] for x in r["itens"] if x["tipo"] == "ontem")


def test_resumo_do_dia_vazio_quando_nao_ha_novidade(m):
    assert m.resumo_dia()["itens"] == []


def test_resumo_da_semana_compara_com_a_anterior(movimento):
    r = movimento.resumo_semana()
    assert (r["inicio"], r["fim"]) == (date(2026, 9, 14), date(2026, 9, 20))
    assert r["atual"]["faturamento"] == pytest.approx(movimento.faturamento(date(2026, 9, 14), date(2026, 9, 20)))
    assert r["anterior"]["faturamento"] == pytest.approx(movimento.faturamento(date(2026, 9, 7), date(2026, 9, 13)))


# ---------------------------------------------------------------- painel
def test_painel_sem_filtro_bate_com_o_negocio(movimento):
    ini, fim = date(2026, 1, 1), date(2026, 9, 22)
    p = movimento.painel(ini, fim)
    l = movimento.lucro_negocio(ini, fim)
    assert p["faturamento"] == pytest.approx(movimento.faturamento(ini, fim))
    assert p["lucro"] == pytest.approx(l["lucro"])
    assert sum(x["faturamento"] for x in p["meses"]) == pytest.approx(p["faturamento"])
    assert p["atendimentos"] == movimento._um("SELECT COUNT(*) FROM vendas WHERE data BETWEEN ? AND ?",
                                              ini.isoformat(), fim.isoformat())[0]


def test_painel_com_filtro_de_cliente_e_procedimento(movimento):
    ini, fim = date(2026, 1, 1), date(2026, 9, 22)
    cli = movimento._um("SELECT cliente_id FROM vendas GROUP BY cliente_id ORDER BY COUNT(*) DESC")[0]
    p = movimento.painel(ini, fim, cliente_id=cli)
    assert p["despesas"] == 0 and p["filtro"]                        # despesas não se dividem por cliente
    proc = movimento.candidatos("procedimento", "limpeza")[0]
    pp = movimento.painel(ini, fim, procedimento_id=proc)
    lucro_proc = c(movimento, "consulta_lucratividade", "lucro", procedimento="limpeza", periodo_texto="2026")["resultado"]
    assert pp["faturamento"] == pytest.approx(lucro_proc["receita"])


def test_perfil_preferencias_e_imagens(m):
    assert m.preferencia("nome", "você") == "você"
    m.definir_preferencia("nome", "Ana")
    m.definir_preferencia("respostas_naturais", 0)
    assert m.preferencia("nome") == "Ana" and m.preferencia("respostas_naturais") == "0"
    m.salvar_imagem("foto", b"\x89PNG...", "image/png")
    assert m.imagem("foto") == b"\x89PNG..."
    m.apagar_imagem("foto")
    assert m.imagem("foto") is None
    with pytest.raises(ValueError):
        m.salvar_imagem("logo", b"0" * (4 * 1024 * 1024))


# ---------------------------------------------------------------- cores: dá para ler em todos os temas
@pytest.mark.parametrize("nome", [n for n, c in __import__("aplicativo.temas", fromlist=["TEMAS"]).TEMAS.items() if c])
def test_contraste_de_todos_os_temas(nome):
    from aplicativo import temas
    ruins = {k: round(temas.contraste(a, b), 2) for k, (a, b) in temas.combinacoes(temas.TEMAS[nome]).items()
             if temas.contraste(a, b) < temas.MINIMO}
    assert not ruins, f"{nome}: contraste abaixo de {temas.MINIMO}: {ruins}"


def test_letra_do_botao_escolhe_a_que_mais_contrasta():
    from aplicativo import temas
    assert temas.letra_sobre("#1d7347") == "#ffffff" and temas.letra_sobre("#f48fb1") == "#111111"


def test_venda_de_pote_usa_o_tamanho_do_pote_que_saiu(m):
    # sérum: frascos de 30 ml; chega um de 50 ml "só desta vez"; depois vendem-se os frascos
    registrar(m, {"intent": "registrar_compra", "produto": "serum", "quantidade": 1, "valor": 160, "tamanho": 50,
                  "tamanho_padrao": False})
    p = prod(m, "Sérum ácido hialurônico")
    antes = m.estoque_base(p)
    padrao = p["embalagens_fechadas"] - len(m._diferentes(p))          # quantos de 30 ml fechados
    for _ in range(padrao):                                            # vende todos os de 30 ml...
        registrar(m, {"intent": "registrar_venda_produto", "produto": "serum", "cliente": "ana", "quantidade": 1,
                      "unidade": "frasco", "valor": 150, "valor_confirmado": True})
    registrar(m, {"intent": "registrar_venda_produto", "produto": "serum", "cliente": "ana", "quantidade": 1,
                  "unidade": "frasco", "valor": 220, "valor_confirmado": True})   # ...e o de 50 ml
    p = prod(m, "Sérum ácido hialurônico")
    assert m.estoque_base(p) == pytest.approx(antes - 30 * padrao - 50)        # saiu o tamanho real de cada um
    assert m._um("SELECT quantidade FROM vendas_produtos ORDER BY id DESC")[0] == 50
    assert m.conferir_estoque() == []


def test_estado_da_embalagem_aberta_com_nomes_simples(m):
    gel = prod(m, "Gel de limpeza facial")["id"]
    registrar(m, venda("limpeza", valor=180))                          # abre um frasco de 500 ml
    r = m.previa_inventario([{"produto_id": gel, "aberto": "Mais da metade"}])
    assert r["linhas"][0]["depois"] == pytest.approx(500 + 375)
    r = m.previa_inventario([{"produto_id": gel, "aberto": "Não tem aberta"}])
    assert r["linhas"][0]["depois"] == pytest.approx(500)


def test_estados_simples_da_embalagem_aberta(m):
    gel = prod(m, "Gel de limpeza facial")["id"]
    registrar(m, venda("limpeza", valor=180))                          # abre um frasco de 500 ml
    assert m.previa_inventario([{"produto_id": gel, "aberto": "Quase cheia"}])["linhas"][0]["depois"] == pytest.approx(500 + 450)
    assert m.previa_inventario([{"produto_id": gel, "aberto": "Quase acabando"}])["linhas"][0]["depois"] == pytest.approx(500 + 50)


# ---------------------------------------------------------------- agenda
def test_datas_e_horas_da_agenda():
    from aplicativo.regras_e_calculos import resolver_data_futura as f, resolver_hora as h
    hoje = date(2026, 9, 22)                                         # uma terça-feira
    assert f("quinta", hoje) == date(2026, 9, 24) and f("terça", hoje) == date(2026, 9, 29)
    assert f("amanhã", hoje) == date(2026, 9, 23) and f("depois de amanhã", hoje) == date(2026, 9, 24)
    assert f("dia 5", hoje) == date(2026, 10, 5) and f("dia 30", hoje) == date(2026, 9, 30)
    assert f("15/10", hoje) == date(2026, 10, 15) and f("10/01", hoje) == date(2027, 1, 10)
    assert [h(x) for x in ("14h", "14:30", "às 9", "2 da tarde", "meio-dia", "9h30", "xyz")] == \
        ["14:00", "14:30", "09:00", "14:00", "12:00", "09:30", None]


def test_marcar_consultar_e_conflito(m):
    registrar(m, {"intent": "registrar_agendamento", "cliente": "carol", "procedimento": "limpeza",
                  "data_texto": "quinta", "hora": "14h"})
    p = m.preparar({"intent": "registrar_agendamento", "cliente": "ana", "data_texto": "quinta", "hora": "14:00"})
    assert p.pronta and any("Carol" in x for x in p.avisos)          # já tem alguém nesse horário: avisa
    m.executar(p)
    r = m.consultar({"intent": "consulta_agenda", "data_texto": "quinta"})
    assert [(x["cliente"], x["hora"], x["procedimento"]) for x in r["resultado"]["horarios"]] == \
        [("Carol Lima", "14:00", "Limpeza de pele"), ("Ana Souza", "14:00", None)] or \
        len(r["resultado"]["horarios"]) == 2


def test_agendamento_pergunta_dia_e_hora(m):
    assert m.preparar({"intent": "registrar_agendamento", "cliente": "carol"}).perguntas[0].campo == "data_texto"
    p = m.preparar({"intent": "registrar_agendamento", "cliente": "carol", "data_texto": "amanhã"})
    assert p.perguntas[0].campo == "hora"
    assert m.preparar({"intent": "registrar_agendamento", "cliente": "carol", "data_texto": "amanhã", "hora": "sem"}).pronta


def test_desmarcar_remarcar_e_falta(m):
    registrar(m, {"intent": "registrar_agendamento", "cliente": "carol", "data_texto": "quinta", "hora": "14h"})
    registrar(m, {"intent": "atualizar_agendamento", "cliente": "carol", "nova_data": "sexta", "hora": "10h"})
    h = m._um("SELECT data, hora, status FROM agendamentos")
    assert (h["data"], h["hora"], h["status"]) == ("2026-09-25", "10:00", "agendado")
    registrar(m, {"intent": "atualizar_agendamento", "cliente": "carol", "status": "desmarcou"})
    assert m._um("SELECT status FROM agendamentos")[0] == "cancelado"
    registrar(m, {"intent": "registrar_agendamento", "cliente": "ana", "data_texto": "hoje", "hora": "9h"})
    registrar(m, {"intent": "atualizar_agendamento", "cliente": "ana", "status": "faltou"})
    assert m._um("SELECT status FROM agendamentos ORDER BY id DESC")[0] == "faltou"


def test_atendimento_de_cliente_agendada_marca_que_veio(m):
    registrar(m, {"intent": "registrar_agendamento", "cliente": "carol", "data_texto": "hoje", "hora": "15h"})
    registrar(m, venda("limpeza", cliente="carol", valor=180))
    assert m._um("SELECT status FROM agendamentos")[0] == "realizado"


def test_agenda_sem_dia_mostra_a_semana_e_nao_cai_na_trava_de_previsao(m):
    registrar(m, {"intent": "registrar_agendamento", "cliente": "carol", "data_texto": "sexta", "hora": "10h"})
    r = m.consultar({"intent": "consulta_agenda"})
    assert len(r["resultado"]["horarios"]) == 1 and "aviso" not in r


def test_apagar_atendimento_de_cliente_agendada(m):
    registrar(m, {"intent": "registrar_agendamento", "cliente": "carol", "data_texto": "hoje", "hora": "15h"})
    registrar(m, venda("limpeza", cliente="carol", valor=180))
    vid = m._um("SELECT venda_id FROM agendamentos")[0]
    registrar(m, {"intent": "corrigir_registro", "alvo": "venda", "correcao": "cancelar", "registro_id": vid})
    assert tuple(m._um("SELECT status, venda_id FROM agendamentos")) == ("agendado", None)


# ---------------------------------------------------------------- excluir, arquivar e juntar
def test_excluir_maquininha(m):
    stone = m.cadastrar_maquininha("Stone")
    m.definir_faixas(stone, [(2, 2, 5)])
    registrar(m, {**venda("micro", valor=1000), "parcelas": 2, "maquininha": "stone", "valor_confirmado": True})
    lucro = m.lucro_negocio()["lucro"]
    m.excluir_maquininha(stone)
    assert m.maquininha_por_nome("stone") is None and m.lucro_negocio()["lucro"] == pytest.approx(lucro)
    with pytest.raises(ValueError):                      # a única: não pode
        m.excluir_maquininha(m.maquininha_padrao())


def test_excluir_padrao_passa_o_padrao_para_outra(m):
    stone = m.cadastrar_maquininha("Stone")
    padrao = m.maquininha_padrao()
    m.excluir_maquininha(padrao)
    assert m.maquininha_padrao() == stone


def test_produto_sem_historico_exclui_com_historico_arquiva(m):
    novo = m.cadastrar_produto("Ácido mandélico", "ml", "frasco", 30, 90, 1, None, 0, [])
    m.excluir_produto(novo)
    assert m._um("SELECT COUNT(*) FROM produtos WHERE id = ?", novo)[0] == 0
    gel = prod(m, "Gel de limpeza facial")["id"]
    registrar(m, venda("limpeza", valor=180))                        # agora o gel tem uso
    with pytest.raises(ValueError):
        m.excluir_produto(gel)
    lucro = m.lucro_negocio()["lucro"]
    m.arquivar_produto(gel)
    assert m.candidatos("produto", "gel") == []                      # o chat não acha mais
    assert m._um("SELECT COUNT(*) FROM receita_procedimento WHERE produto_id = ?", gel)[0] == 0
    assert m.estoque_base(m._um("SELECT * FROM produtos WHERE id = ?", gel)) == 0
    assert m.conferir_estoque() == []
    m.reativar_produto(gel)
    assert m.candidatos("produto", "gel") == [gel]


def test_procedimento_com_atendimentos_so_arquiva(m):
    registrar(m, venda("limpeza", valor=180))
    limpeza = m.candidatos("procedimento", "limpeza")[0]
    with pytest.raises(ValueError):
        m.excluir_procedimento(limpeza)
    m.arquivar_procedimento(limpeza)
    assert m.candidatos("procedimento", "limpeza") == []
    assert m.faturamento() == 180                                    # o histórico continua


def test_renomear_juntar_e_excluir_cliente(m):
    registrar(m, venda("limpeza", cliente="ana", valor=180))
    registrar(m, venda("limpeza", cliente="carol", valor=180))
    registrar(m, {**venda("peeling", valor=250), "cliente": "Carolzinha", "cliente_nova": True})
    ids = {c["nome"]: c["id"] for c in m.clientes_cadastradas()}
    nome_carol = next(n for n in ids if n.startswith("Carol") and n != "Carolzinha")
    m.juntar_clientes(ids["Carolzinha"], ids[nome_carol])
    carol = next(c for c in m.clientes_cadastradas() if c["nome"] == nome_carol)
    assert carol["atendimentos"] == 2 and "Carolzinha" not in [c["nome"] for c in m.clientes_cadastradas()]
    with pytest.raises(ValueError):
        m.excluir_cliente(carol["id"])                               # tem atendimentos
    with pytest.raises(ValueError):
        m.renomear_cliente(carol["id"], next(c["nome"] for c in m.clientes_cadastradas() if c["id"] != carol["id"]))
    m.renomear_cliente(carol["id"], "Carolina Lima")
    assert any(c["nome"] == "Carolina Lima" for c in m.clientes_cadastradas())


def test_parcelas_de_um_mes_sem_ano_sao_do_proximo(movimento):
    r = c(movimento, "consulta_financeiro", "a_receber", periodo_texto="outubro")
    assert "2026" in r["periodo"]                               # hoje é 22/09/2026: o próximo outubro
    assert "2025" in c(movimento, "consulta_financeiro", "faturamento", periodo_texto="outubro")["periodo"]


# ===============================================================================================
# PARTE B — AS TELAS
# ===============================================================================================
from pathlib import Path  # noqa: E402
streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

PAGINAS = ["Agenda", "Painel", "Estoque", "Cadastro", "Configuração", "Chat"]


@pytest.fixture(scope="module")
def app():
    # o app grava no banco de demonstração (ex.: "resumo do dia já visto"): guarda e devolve como estava
    import shutil, tempfile
    from banco.codigo.banco_de_dados import CAMINHO_DEMO
    copia = Path(tempfile.mkdtemp()) / "demo.db"
    shutil.copy(CAMINHO_DEMO, copia)
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "app.py"), default_timeout=120).run()
    assert not at.exception, at.exception
    yield at
    shutil.copy(copia, CAMINHO_DEMO)


@pytest.mark.parametrize("pagina", PAGINAS)
def test_pagina_abre_sem_erro(app, pagina):
    app.button(key=f"nav_{pagina}").click().run()
    assert not app.exception, f"{pagina}: {app.exception}"
    assert app.session_state["pagina"] == pagina


def test_chat_com_pergunta_e_botoes(app):
    app.button(key="nav_Chat").click().run()
    app.chat_input[0].set_value("oi").run()          # sem chave da IA: mostra o aviso, mas desenha as bolhas
    assert not app.exception, app.exception
    assert len(app.chat_message) >= 2


def test_teste_2_carrega_o_app():
    """O Teste 2 (teste_perguntas.py) carrega o app.py por conta própria: não pode quebrar."""
    from testes.teste_perguntas import carregar_app
    ns = carregar_app()
    assert "processar" in ns and "responder_consulta" in ns


def test_consulta_de_agenda_pelo_chat_responde():
    """'Quem eu tenho amanhã?' não tem métrica: a tela não pode recusar (o defeito achado no Teste 2)."""
    from testes.teste_perguntas import carregar_app
    import shutil, tempfile
    from banco.codigo.banco_de_dados import CAMINHO_DEMO, conectar, criar_banco
    from aplicativo.regras_e_calculos import Motor
    ns = carregar_app()
    copia = Path(tempfile.mkdtemp()) / "demo.db"
    shutil.copy(CAMINHO_DEMO, copia)
    conexao = conectar(copia)
    criar_banco(conexao)
    motor = Motor(conexao, hoje=ns["DATA_DEMO"])
    ns["ARQUIVO_LOG"] = copia.parent / "log.csv"
    ns["ia"].interpretar = lambda m, c=None, conexao=None, nome=None: ns["ia"].validar(
        {"acoes": [{"intent": "consulta_agenda", "data_texto": "hoje"}]})
    ns["zerar_conversa"]()
    ns["processar"](motor, "quem eu tenho hoje?")
    resposta = ns["S"].historico[-1]
    assert "Não entendi" not in resposta["texto"] and resposta.get("tabela")


def test_confirmacao_mostra_o_valor_de_cada_parcela(m):
    p = m.preparar({**venda("micro", valor=1200), "parcelas": 3, "forma_pagamento": "credito", "valor_confirmado": True})
    assert "no crédito em 3x de R$ 400,00" in p.resumo


def test_agenda_de_nome_repetido_pergunta_e_de_nome_inexistente_avisa():
    import shutil, tempfile
    from pathlib import Path as _P
    from banco.codigo.banco_de_dados import CAMINHO_DEMO
    copia = _P(tempfile.mkdtemp()) / "demo.db"
    shutil.copy(CAMINHO_DEMO, copia)
    cx = conectar(copia)
    criar_banco(cx)
    demo = Motor(cx, hoje=date(2026, 9, 23))
    r = demo.consultar({"intent": "consulta_agenda", "cliente": "maria"})          # há 3 Marias no banco
    assert "pergunta" in r and len(r["opcoes"]) == 3
    r = demo.consultar({"intent": "consulta_agenda", "cliente": "zuleica"})
    assert "Não encontrei" in r["aviso"]


# ---------------------------------------------------------------- regras de segurança achadas pelo Teste 2
@pytest.fixture(scope="module")
def regras():
    from testes.teste_perguntas import carregar_app
    return carregar_app()["regras_de_seguranca"]


F_ = "consulta_financeiro"


@pytest.mark.parametrize("frase, ia_entendeu, deve_ficar", [
    # P178: contagem entendida como pergunta
    ("tenho 85 luvas", [{"intent": "consulta_estoque", "metrica": "quantidade", "produto": "luvas"}],
     {"intent": "registrar_contagem", "produto": "luvas", "quantidade": 85.0}),
    # P016: o ano sumiu do período
    ("quanto faturei em agosto de 2025?", [{"intent": F_, "metrica": "faturamento", "periodo_texto": "agosto"}],
     {"periodo_texto": "agosto de 2025"}),
    # P012: só "desde março"
    ("quanto faturei de março até agosto", [{"intent": F_, "metrica": "faturamento", "periodo_texto": "desde marco"}],
     {"periodo_texto": "de marco ate agosto"}),
    # P030: comparou o patrimônio
    ("aumentei quanto do mês passado pra esse?", [{"intent": F_, "metrica": "ativo", "periodo_texto": "mes passado"}],
     {"metrica": "faturamento", "periodo_texto": "mes passado"}),
    # P116: virou "quantos ainda dá para fazer"
    ("a toxina dura até quando?", [{"intent": "consulta_estoque", "metrica": "rendimento", "produto": "toxina"}],
     {"intent": "consulta_estoque", "metrica": "acabando", "produto": "toxina"}),
    # P127: o total do dia em vez da lista
    ("o que eu fiz hoje", [{"intent": F_, "metrica": "faturamento", "periodo_texto": "hoje"}],
     {"metrica": "lista_vendas", "periodo_texto": "hoje"}),
    # P130: o total das despesas em vez da lista
    ("quais despesas eu tive mes passado", [{"intent": F_, "metrica": "gastos", "descricao": "despesas",
                                             "periodo_texto": "mes passado"}], {"metrica": "lista_despesas"}),
    # P161: "volta" levou para clientes sumidas
    ("quando a Beatriz Dias volta?", [{"intent": "consulta_clientes", "metrica": "inativos", "cliente": "Beatriz Dias"}],
     {"intent": "consulta_agenda", "cliente": "Beatriz Dias"}),
    # P166: o ranking geral em vez das faltas dela
    ("a Renata Barbosa ja faltou quantas vezes", [{"intent": "consulta_clientes", "metrica": "faltas"}],
     {"intent": "consulta_agenda", "cliente": "renata barbosa"}),
])
def test_regra_de_seguranca_corrige_o_erro_da_ia(regras, frase, ia_entendeu, deve_ficar):
    final = regras(frase, [dict(a) for a in ia_entendeu])
    assert len(final) == 1 and all(final[0].get(k) == v for k, v in deve_ficar.items()), final


def test_e_se_na_simulacao_substitui_a_anterior(regras):
    final = regras("e se eu fizer 20 spa facial no mes?", [{"intent": "consulta_simulacao", "itens": [
        {"procedimento": "limpeza", "quantidade": 5}, {"procedimento": "botox", "quantidade": 2},
        {"procedimento": "spa facial", "quantidade": 20}]}])
    assert final[0]["itens"] == [{"procedimento": "spa facial", "quantidade": 20}]


@pytest.mark.parametrize("frase, certo", [
    ("tenho quantas luvas?", {"intent": "consulta_estoque", "metrica": "quantidade", "produto": "luvas"}),
    ("quanto faturei em agosto?", {"intent": F_, "metrica": "faturamento", "periodo_texto": "agosto"}),
    ("quanto lucrei esse mes considerando o estoque", {"intent": "consulta_lucratividade", "metrica": "lucro",
                                                       "estoque": "com", "periodo_texto": "esse mes"}),
    ("quanto gastei com despesas no mes passado", {"intent": F_, "metrica": "gastos", "descricao": "despesas",
                                                   "periodo_texto": "mes passado"}),
    ("e se eu fizer 10 limpezas e 3 botox?", {"intent": "consulta_simulacao", "itens": [
        {"procedimento": "limpeza", "quantidade": 10}, {"procedimento": "botox", "quantidade": 3}]}),
])
def test_regras_nao_mexem_quando_a_ia_acerta(regras, frase, certo):
    assert regras(frase, [dict(certo)]) == [certo]


def test_resumo_da_semana_mostra_a_semana_em_andamento(movimento):
    r = movimento.resumo_semana()                    # hoje = terça 22/09: a semana atual começou na segunda 21/09
    assert r["em_andamento"]["inicio"] == date(2026, 9, 21)
    assert r["em_andamento"]["faturamento"] == pytest.approx(movimento.faturamento(date(2026, 9, 21), date(2026, 9, 22)))


def test_meta_conta_as_perdas_no_custo_de_produto(movimento):
    r = movimento.meta_de_lucro(5000)
    from aplicativo.regras_e_calculos import _mes, _somar_meses
    h = movimento.hoje()
    ini = _mes(*_somar_meses(h.year, h.month, -3))[0]
    fim = _mes(*_somar_meses(h.year, h.month, -1))[1]
    l = movimento.lucro_negocio(ini, fim)
    if not l["faturamento"]:
        pytest.skip("sem vendas nos últimos 3 meses neste banco de teste")
    esperado = (l["produtos_usados"] + l["custo_vendidos"] + l["perdas"] + l.get("correcao_inventario", 0)) / l["faturamento"]
    assert r["proporcao_custo"] == pytest.approx(esperado)
