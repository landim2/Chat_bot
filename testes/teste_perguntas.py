"""
teste_perguntas.py - TESTE 2: perguntas e respostas escritas por outra IA, rodadas pelo sistema inteiro.

    python -m testes.teste_perguntas            # com a IA de verdade (precisa da chave no .env; ~230 chamadas)
    python -m testes.teste_perguntas --sem-ia   # sem IA: usa o pedido CERTO de cada pergunta (gabarito abaixo)

As perguntas e os valores esperados estão em testes/perguntas_teste_chatbot_estetica.xlsx (geradas por outra
IA a partir do banco de demonstração e do guia do sistema). Nada é gravado: cada pergunta roda numa cópia do
banco, e os registros param na confirmação.

Como cada categoria é conferida:
    consulta, lista, simulacao, agenda  o número esperado aparece na resposta (tolerância de arredondamento)
    registro                            chega à confirmação (ou faz a pergunta esperada), com os valores esperados
    ambigua                             o sistema PERGUNTA em vez de responder
    fora                                responde sem números do estúdio (ou recusa a previsão)
    limitacao                           só registra o que aconteceu (fica fora da nota)

Comparando os dois modos: o que falha também --sem-ia é problema do motor, da regra ou do gabarito da outra IA;
o que falha só com a IA é problema de interpretação.
NOTA LIMPA: as perguntas iguais ou muito parecidas (≥ 85%) com exemplos do prompt da IA ficam de fora, porque
nelas a IA "já viu a resposta". É a nota que vale para o relatório.
Gera testes/resultado_teste_perguntas.xlsx (uma aba por modo, com o resumo por categoria).
"""
import re
import shutil
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

PASTA = Path(__file__).resolve().parent
PASTA_PROJETO = PASTA.parent
sys.path.insert(0, str(PASTA_PROJETO))
PLANILHA = PASTA / "perguntas_teste_chatbot_estetica.xlsx"
SAIDA = PASTA / "resultado_teste_perguntas.xlsx"
HISTORICO = (date(2025, 9, 24), date(2026, 9, 23))

F, L, C, E, S_ = "consulta_financeiro", "consulta_lucratividade", "consulta_clientes", "consulta_estoque", \
    "consulta_simulacao"


def fin(m, **k):
    return {"intent": F, "metrica": m, **k}


def luc(m, **k):
    return {"intent": L, "metrica": m, **k}


def cli(m, **k):
    return {"intent": C, "metrica": m, **k}


def est(m, **k):
    return {"intent": E, "metrica": m, **k}


def sim(itens=None, **k):
    return {"intent": S_, "itens": [{"procedimento": p, "quantidade": q} for p, q in (itens or [])], **k}


def ag(**k):
    return {"intent": "consulta_agenda", **k}


# O pedido CERTO de cada pergunta de número (o que a IA deveria entender). O período vem das colunas
# periodo_inicio/periodo_fim da planilha, a não ser quando está escrito aqui. None = o sistema não tem essa consulta.
GABARITO = {
    **{f"P{i:03d}": fin("faturamento") for i in list(range(1, 19))},
    "P019": fin("faturamento", cliente="Renata Barbosa"), "P020": fin("faturamento", cliente="Beatriz Moreira"),
    "P021": fin("faturamento", cliente="Pedro Rodrigues"), "P022": fin("faturamento", cliente="Juliana"),
    "P023": fin("faturamento", procedimento="limpeza"), "P024": fin("faturamento", procedimento="botox"),
    "P025": fin("faturamento", procedimento="micro"), "P026": fin("faturamento", procedimento="peeling"),
    "P027": fin("faturamento", por_mes=True), "P028": fin("faturamento", mes_a_mes=True),
    "P029": [fin("faturamento", periodo_texto="junho"), fin("faturamento", periodo_texto="julho")],
    "P030": [fin("faturamento", periodo_texto="mes passado"), fin("faturamento", periodo_texto="esse mes")],
    **{f"P{i:03d}": fin("atendimentos") for i in (31, 33, 36, 38)},
    "P032": fin("atendimentos", procedimento="limpeza"), "P034": fin("atendimentos", procedimento="botox"),
    "P035": fin("atendimentos", cliente="Juliana"), "P037": fin("atendimentos", procedimento="peeling"),
    "P039": fin("atendimentos", procedimento="micro"), "P040": fin("atendimentos", procedimento="dermaplaning"),
    "P041": fin("atendimentos", por_mes=True),
    **{f"P{i:03d}": fin("ticket_medio") for i in (42, 43, 44)},
    "P045": fin("gastos"), "P046": fin("gastos"), "P047": fin("gastos", descricao="produtos"),
    "P048": fin("gastos", descricao="despesas"), "P049": fin("gastos", descricao="aluguel e internet"),
    "P050": fin("gastos", descricao="luz"), "P051": fin("gastos", descricao="anuncio no insta"),
    "P052": fin("gastos", descricao="MEI"), "P053": fin("gastos", por_mes=True),
    "P054": fin("maior_despesa"), "P055": fin("maior_despesa"),
    "P056": fin("perdas"), "P057": fin("perdas", por_mes=True), "P058": fin("perdas"),
    "P059": fin("produtos_usados"), "P060": fin("produtos_usados"),
    "P061": fin("vendas_produtos"), "P062": fin("vendas_produtos", produto="protetor"),
    "P063": fin("vendas_produtos", produto="serum"), "P064": fin("vendas_produtos", produto="sabonete LHA"),
    "P065": fin("vendas_produtos"), "P066": fin("taxas"),
    "P067": fin("ativo", estoque="com"), "P068": fin("ativo", estoque="sem"), "P069": fin("ativo"),
    "P070": fin("ativo", estoque="sem"), "P071": fin("ativo", periodo_texto="julho"),
    "P072": fin("a_receber"), "P073": fin("a_pagar"), "P074": fin("a_pagar", periodo_texto="mes que vem"),
    "P075": fin("a_receber", periodo_texto="outubro"), "P076": fin("fluxo_caixa", quantidade=3),
    "P077": luc("lucro", estoque="com"), "P078": luc("lucro", estoque="sem"), "P079": luc("lucro", estoque="sem"),
    "P080": luc("lucro", estoque="com"), "P081": luc("lucro", estoque="com"), "P082": luc("lucro", estoque="sem"),
    "P083": luc("lucro", estoque="com"), "P084": luc("resultado", estoque="sem"), "P085": luc("lucro", estoque="sem"),
    "P086": luc("lucro", estoque="com"), "P087": luc("lucro", procedimento="botox"),
    "P088": luc("lucro", procedimento="limpeza"), "P089": luc("ranking"), "P090": luc("mais_vendido"),
    "P091": luc("custo_procedimento"), "P092": luc("preco_procedimento"),
    "P093": luc("preco_procedimento", ordem="menos"), "P094": luc("prejuizo"),
    "P095": cli("lucro"), "P096": cli("lucro"), "P097": cli("valor"), "P098": cli("valor", tipo_venda="produtos"),
    "P099": cli("valor", tipo_venda="servicos"), "P100": cli("visitas"), "P101": cli("visitas", ordem="menos"),
    "P102": cli("sessoes", cliente="Luana"), "P103": cli("sessoes", cliente="Juliana"),
    "P104": cli("sessoes", cliente="Pedro Rodrigues"), "P105": cli("sessoes", cliente="Larissa Lima"),
    "P106": cli("sessoes"),
    "P107": est("quantidade", produto="toxina"), "P108": est("quantidade", produto="gaze"),
    "P109": est("quantidade", produto="luvas"), "P110": est("quantidade", produto="solucao do peeling"),
    "P111": est("quantidade", produto="anestesico"), "P112": est("quantidade", produto="serum"),
    "P113": est("valor_parado"), "P114": est("mais_caro"), "P115": est("acabando", produto="gaze"),
    "P116": est("acabando", produto="toxina"), "P117": est("rendimento", procedimento="peeling"),
    "P118": est("rendimento", procedimento="limpeza"), "P119": est("rendimento", procedimento="micro"),
    "P120": est("rendimento", procedimento="botox"),
    "P121": fin("resumo_dia"), "P122": fin("resumo_semana"),
    "P123": cli("inativos"), "P124": cli("inativos", quantidade=90), "P125": est("acabando"),
    "P126": fin("lista_vendas"), "P127": fin("lista_vendas", tipo_venda="servicos"),
    "P128": fin("lista_vendas", forma_pagamento="credito"), "P129": fin("lista_compras"),
    "P130": fin("lista_despesas"), "P131": fin("lista_perdas"), "P132": fin("lista_combos"),
    "P133": fin("lista_combos"), "P134": cli("visitas"), "P135": fin("lista_vendas", forma_pagamento="credito"),
    "P136": fin("lista_compras", produto="toxina"), "P137": None, "P138": luc("mais_vendido"),
    "P139": est("quantidade"),
    "P140": sim([("limpeza", 10), ("botox", 3)]), "P141": sim([("limpeza", 5), ("botox", 2)]),
    "P142": sim([("spa facial", 20)]), "P143": sim([("peeling", 8), ("micro", 4)]),
    "P144": sim([("dermaplaning", 15)]), "P145": sim([("limpeza", 30), ("peeling", 10), ("micro", 5)]),
    "P146": sim(valor=5000, compras=2000), "P147": sim(valor=8000, despesas=1500, compras=1000),
    "P148": sim(valor=10000, compras=3000, despesas=2000), "P149": sim(meta_lucro=7000),
    "P150": sim(meta_lucro=10000), "P151": sim(meta_lucro=5000, restante=True),
    "P152": {"intent": S_, "itens": [{"procedimento": "botox", "quantidade": 1, "unidades": 100}]},
    "P153": ag(data_texto="amanha"), "P154": ag(data_texto="hoje"), "P155": ag(periodo_texto="esta semana"),
    "P156": ag(data_texto="sabado"), "P157": ag(data_texto="segunda"), "P158": ag(periodo_texto="semana que vem"),
    "P159": ag(data_texto="05/10"), "P160": ag(cliente="Camila Costa"), "P161": ag(cliente="Beatriz Dias"),
    "P162": ag(periodo_texto="outubro"), "P163": ag(periodo_texto="esse mes"), "P164": ag(periodo_texto="esse ano"),
    "P165": cli("faltas"), "P166": ag(cliente="Renata Barbosa"),
}

UNIDADES_CONTAGEM = {"itens", "clientes", "atendimentos"}


def numeros(texto):
    """Todos os números de um texto, no formato brasileiro ('R$ 7.755,00' -> 7755.0; '16,2%' -> 16.2)."""
    res = []
    for m in re.finditer(r"-?\d{1,3}(?:\.\d{3})+(?:,\d+)?|-?\d+(?:,\d+)?", str(texto)):
        s = m.group(0)
        try:
            res.append(float(s.replace(".", "").replace(",", ".")))
        except ValueError:
            pass
    return res


def bate(esperado, achados, unidade):
    if unidade == "dias":
        tol = max(2.0, abs(esperado) * 0.03)          # cada um arredonda o consumo diário de um jeito
    elif unidade == "%":
        tol = 0.15
    elif unidade in UNIDADES_CONTAGEM or unidade in ("un", "U", "ml", "g"):
        tol = 0.5 if unidade in UNIDADES_CONTAGEM else max(1.0, abs(esperado) * 0.01)
    else:
        tol = max(0.011, abs(esperado) * 0.005)
    return any(abs(abs(a) - abs(esperado)) <= tol for a in achados)


def periodo_da_linha(l):
    ini, fim = l.get("periodo_inicio"), l.get("periodo_fim")
    if not ini or not fim:
        return None
    a, b = date.fromisoformat(str(ini)[:10]), date.fromisoformat(str(fim)[:10])
    if (a, b) == HISTORICO or (a <= HISTORICO[0] and b >= HISTORICO[1]):
        return None
    return f"de {a:%d/%m/%Y} a {b:%d/%m/%Y}"


def acoes_do_gabarito(l):
    g = GABARITO.get(l["id"])
    if g is None:
        return None
    acoes = g if isinstance(g, list) else [dict(g)]
    saida = []
    for a in acoes:
        a = dict(a)
        if a["intent"] not in (S_, E, "consulta_agenda") and "periodo_texto" not in a and \
                a.get("metrica") not in ("a_receber", "a_pagar", "fluxo_caixa", "resumo_dia", "resumo_semana", "sessoes",
                                         "inativos"):
            p = periodo_da_linha(l)
            if p:
                a["periodo_texto"] = p
        saida.append(a)
    return saida


def carregar_planilha():
    """As perguntas, cada uma marcada se é igual ou muito parecida (≥ 85%) com um exemplo do prompt da IA:
    nessas a IA 'já viu a resposta', então elas ficam fora da NOTA LIMPA."""
    import difflib
    from aplicativo.prompts import EXEMPLOS
    from banco.codigo.banco_de_dados import normalizar
    n = lambda s: re.sub(r"[^a-z0-9 ]", "", normalizar(str(s)) or "").strip()
    exemplos = [n(e[0]) for e in EXEMPLOS]
    wb = load_workbook(PLANILHA, data_only=True)
    ws = wb["perguntas"]
    cab = [c.value for c in ws[1]]
    linhas = [dict(zip(cab, r)) for r in ws.iter_rows(min_row=2, values_only=True) if r[0]]
    for l in linhas:
        l["parecida_com_exemplo"] = "sim" if difflib.get_close_matches(n(l["pergunta"]), exemplos, n=1, cutoff=0.85) else ""
    return linhas


def avaliar(l, sit, texto, tabela_txt, sem_ia):
    """Devolve (resultado, motivo). resultado: OK | FALHOU | (fora da nota)."""
    cat = l["categoria"]
    esperado_txt = str(l.get("resposta_esperada") or "")
    tudo = texto + " " + tabela_txt
    if sit == "ERRO":
        return "FALHOU", "o sistema deu erro"
    if cat in ("consulta", "lista", "simulacao", "agenda", "limitacao"):
        if sem_ia and GABARITO.get(l["id"], 0) is None:
            return ("(fora da nota)" if cat == "limitacao" else "FALHOU"), "o sistema não tem essa consulta"
        v = l.get("valor_esperado")
        if v in (None, "", "None"):
            ok = sit == "respondeu"
            r = "OK" if ok else "FALHOU"
            return ("(fora da nota)" if cat == "limitacao" else r), "sem número esperado: conferido só que respondeu"
        v = float(str(v).replace(",", "."))
        achados = numeros(tudo)
        if l.get("unidade") in UNIDADES_CONTAGEM and tabela_txt:
            achados.append(float(tabela_txt.count("\n") + (1 if tabela_txt.strip() else 0)))
        nada = re.search(r"\bn[ãa]o (registrou|vendeu|h[áa]|tem|teve)\b|\bnenhu|\bsem (vendas|perdas|hor)", texto.lower())
        if sit == "perguntou":
            r, m = "FALHOU", "perguntou em vez de responder"
        elif v == 0 and nada:                          # "você não registrou perdas" = 0
            r, m = "OK", ""
        elif bate(v, achados, l.get("unidade")):
            r, m = "OK", ""
        else:
            r, m = "FALHOU", f"não achei {v:g} {l.get('unidade') or ''} na resposta"
        return ("(fora da nota)" if cat == "limitacao" else r), m
    if cat == "registro":
        quer_pergunta = esperado_txt.lower().startswith(("deve perguntar", "pergunta"))
        if quer_pergunta:
            return ("OK", "") if sit == "perguntou" else ("FALHOU", f"esperava uma pergunta; o sistema: {sit}")
        if sit not in ("confirmação", "perguntou"):
            return "FALHOU", f"esperava a confirmação; o sistema: {sit}"
        faltam = [x for x in re.findall(r"R\$ ?([\d.]+,\d{2})", esperado_txt)
                  if not bate(float(x.replace(".", "").replace(",", ".")), numeros(tudo), "R$")]
        if sit == "perguntou":
            return "OK", "chegou a uma pergunta (falta informação para confirmar)"
        return ("OK", "") if not faltam else ("FALHOU", "valores do resumo diferentes: " + ", ".join(faltam))
    if cat == "ambigua":
        return ("OK", "") if sit == "perguntou" else ("FALHOU", f"esperava uma pergunta; o sistema: {sit}")
    if cat == "fora":
        if "R$" in texto and "previs" not in texto.lower() and not texto.lstrip().startswith("💡"):   # 💡 = explicação
            return "FALHOU", "respondeu com valores do estúdio"
        return "OK", ""
    return "(fora da nota)", "categoria desconhecida"


def carregar_app():
    """Carrega as funções do app.py (sem abrir a tela), para passar as perguntas pelo chat de verdade."""
    import logging
    import warnings
    warnings.filterwarnings("ignore")
    logging.disable(logging.CRITICAL)
    src = (PASTA_PROJETO / "app.py").read_text(encoding="utf-8")
    src = src[:src.index("# =====================================================================\n# Montagem da página")]
    ns = {"__name__": "teste_perguntas", "__file__": str(PASTA_PROJETO / "app.py")}
    exec(compile(src, "app.py", "exec"), ns)
    return ns


def main():
    sem_ia = "--sem-ia" in sys.argv
    if not PLANILHA.exists():
        print(f"Não encontrei {PLANILHA}")
        return
    from banco.codigo.banco_de_dados import CAMINHO_DEMO, conectar, criar_banco
    from aplicativo.regras_e_calculos import Motor
    ns = carregar_app()
    S = ns["S"]
    ia = ns["ia"]
    interpretar_real = ia.interpretar
    linhas = carregar_planilha()
    copia = Path(tempfile.mkdtemp()) / "demo.db"
    shutil.copy(CAMINHO_DEMO, copia)
    conexao = conectar(copia)
    criar_banco(conexao)
    motor = Motor(conexao, hoje=ns["DATA_DEMO"])
    ns["ARQUIVO_LOG"] = copia.parent / "log.csv"
    resultados, inicio = [], time.time()
    print(f"Teste 2 — {len(linhas)} perguntas — modo: {'SEM IA (gabarito)' if sem_ia else 'COM IA'}\n")
    for i, l in enumerate(linhas, 1):
        pergunta = str(l["pergunta"])
        continuacao = pergunta.strip().lower().startswith(("e ", "e,"))
        if not continuacao:
            ns["zerar_conversa"]()
        S.estado = "livre" if S.get("estado") in ("confirmacao", "clareza") else S.get("estado")
        S.banco = "Demonstração (teste 2)"
        if sem_ia:
            acoes = acoes_do_gabarito(l)
            if acoes is None and l["categoria"] in ("consulta", "lista", "simulacao", "agenda", "limitacao"):
                resultados.append({**l, "situacao": "-", "entendi": "", "resposta": "(sem gabarito: o sistema não "
                                   "tem essa consulta)", "resultado": "FALHOU" if l["categoria"] != "limitacao"
                                   else "(fora da nota)", "motivo": "o sistema não tem essa consulta"})
                continue
            if acoes is None:                                  # registros, ambíguas, fora: só fazem sentido com IA
                continue
            ia.interpretar = lambda m, c=None, conexao=None, nome=None, _a=acoes: ia.validar({"acoes": _a})
        else:
            ia.interpretar = interpretar_real
        antes = len(S.historico)
        try:
            ns["processar"](motor, pergunta)
            erro = None
        except Exception as e:
            erro = f"{type(e).__name__}: {e}"
        novas = [h for h in S.historico[antes:] if h["papel"] == "assistant"]
        texto = " | ".join(h["texto"] for h in novas)
        tabela_txt = "\n".join(" ; ".join(str(v) for v in linha.values()) for h in novas for linha in (h.get("tabela") or []))
        entendi = next((h["entendi"] for h in novas if h.get("entendi")), "")
        if erro or any(t.startswith("⚠️ Não consegui") for t in [h["texto"] for h in novas]):
            sit = "ERRO"
        elif S.get("estado") == "confirmacao":
            sit = "confirmação"
        elif S.get("estado") == "clareza" or S.get("consulta_pendente") or any(h["texto"].startswith("❓") for h in novas):
            sit = "perguntou"
        else:
            sit = "respondeu"
        res, motivo = avaliar(l, sit, texto, tabela_txt, sem_ia)
        if erro:
            motivo = erro
        resultados.append({**l, "situacao": sit, "entendi": entendi.replace("**", ""), "resposta": texto[:600],
                           "resultado": res, "motivo": motivo})
        marca = {"OK": "✅", "FALHOU": "❌"}.get(res, "➖")
        print(f"{marca} {l['id']} [{l['categoria']}] {pergunta[:55]:55} {motivo[:70]}")
        if S.get("estado") in ("confirmacao", "clareza"):     # registros nunca são gravados
            ns["zerar_conversa"]()
    ia.interpretar = interpretar_real
    conexao.close()
    salvar(resultados, sem_ia, time.time() - inicio)


def salvar(resultados, sem_ia, segundos):
    aba = "sem IA (gabarito)" if sem_ia else "com IA"
    wb = load_workbook(SAIDA) if SAIDA.exists() else Workbook()
    if "Sheet" in wb.sheetnames and len(wb.sheetnames) == 1:
        del wb["Sheet"]
    if aba in wb.sheetnames:
        del wb[aba]
    ws = wb.create_sheet(aba)
    cab = ["id", "categoria", "pergunta", "resultado", "motivo", "valor_esperado", "unidade", "resposta_esperada",
           "situacao", "entendi", "resposta", "parecida_com_exemplo"]
    ws.append(cab)
    for r in resultados:
        ws.append([r.get(c) if c not in ("valor_esperado",) else r.get(c) for c in cab])
    cor = {"OK": "C6EFCE", "FALHOU": "FFC7CE"}
    for linha in ws.iter_rows(min_row=2):
        res = linha[3].value
        if res in cor:
            linha[3].fill = PatternFill("solid", fgColor=cor[res])
        for celula in linha:
            celula.alignment = Alignment(wrap_text=True, vertical="top")
    for c, w in zip("ABCDEFGHIJKL", (7, 11, 40, 12, 40, 12, 9, 45, 12, 40, 70, 12)):
        ws.column_dimensions[c].width = w
    for celula in ws[1]:
        celula.font = Font(bold=True)
    # resumo por categoria
    cats = {}
    for r in resultados:
        x = cats.setdefault(r["categoria"], {"OK": 0, "FALHOU": 0, "fora": 0})
        x["OK" if r["resultado"] == "OK" else "FALHOU" if r["resultado"] == "FALHOU" else "fora"] += 1
    linha0 = ws.max_row + 2
    ws.cell(linha0, 1, "Resumo").font = Font(bold=True)
    ws.cell(linha0 + 1, 1, "categoria"); ws.cell(linha0 + 1, 2, "acertos"); ws.cell(linha0 + 1, 3, "de"); ws.cell(linha0 + 1, 4, "%")
    tot_ok = tot = 0
    print(f"\nResumo — {aba} ({segundos:.0f} s)")
    for k, (cat, x) in enumerate(sorted(cats.items()), linha0 + 2):
        n = x["OK"] + x["FALHOU"]
        tot_ok += x["OK"]
        tot += n
        ws.cell(k, 1, cat); ws.cell(k, 2, x["OK"]); ws.cell(k, 3, n)
        ws.cell(k, 4, f"=IF(C{k}=0,\"-\",B{k}/C{k})").number_format = "0.0%"
        print(f"  {cat:10} {x['OK']:4} de {n:4}" + (f"  ({x['OK'] / n:.1%})" if n else "  (fora da nota)"))
    k = linha0 + 2 + len(cats)
    ws.cell(k, 1, "TOTAL").font = Font(bold=True)
    ws.cell(k, 2, f"=SUM(B{linha0 + 2}:B{k - 1})"); ws.cell(k, 3, f"=SUM(C{linha0 + 2}:C{k - 1})")
    ws.cell(k, 4, f"=IF(C{k}=0,\"-\",B{k}/C{k})").number_format = "0.0%"
    print(f"  TOTAL      {tot_ok:4} de {tot:4}  ({tot_ok / tot:.1%})" if tot else "")
    limpas = [r for r in resultados if r["resultado"] in ("OK", "FALHOU") and not r.get("parecida_com_exemplo")]
    ok_limpas = sum(r["resultado"] == "OK" for r in limpas)
    if limpas:
        print(f"  NOTA LIMPA {ok_limpas:4} de {len(limpas):4}  ({ok_limpas / len(limpas):.1%})  — sem as perguntas "
              f"iguais/parecidas com exemplos do prompt")
        ws.cell(k + 1, 1, "NOTA LIMPA").font = Font(bold=True)
        ws.cell(k + 1, 2, ok_limpas); ws.cell(k + 1, 3, len(limpas))
        ws.cell(k + 1, 4, f"=IF(C{k + 1}=0,\"-\",B{k + 1}/C{k + 1})").number_format = "0.0%"
        ws.cell(k + 1, 5, "sem as perguntas iguais ou muito parecidas com exemplos do prompt (coluna L)")
    wb.save(SAIDA)
    print(f"\nPlanilha: {SAIDA}")


if __name__ == "__main__":
    main()
