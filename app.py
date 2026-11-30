"""
app.py - A tela do sistema (Streamlit).

Liga as peças:  dona escreve -> IA interpreta -> motor confere/pergunta
-> dona confirma -> motor grava e calcula -> resposta na tela.

Para abrir, na pasta principal do projeto (com o .venv ativado):
    streamlit run app.py

Duas telas (menu à esquerda):
  Chat          uso do dia a dia
  Configuração  cadastro de produtos (com o estoque inicial), procedimentos
                e receitas. Abre sozinha enquanto o banco não estiver pronto.

E dois bancos:
  Demonstração  dados fictícios (gerar_dados_ficticios.py)
  Meu estúdio   começa vazio; é preenchido pela Configuração
"""

import csv
import json
from pathlib import Path
import random
import re
import time
from datetime import date, datetime, timedelta

import streamlit as st

from aplicativo import interpretador_ia as ia
from banco.codigo.banco_de_dados import CAMINHO_BANCO, CAMINHO_DEMO, conectar, criar_banco, normalizar
from aplicativo.regras_e_calculos import Motor, brl, resolver_periodo
from aplicativo import temas

def _titulo_da_aba():
    try:
        import sqlite3
        if not CAMINHO_BANCO.exists():
            return "Gestão do Estúdio"
        r = sqlite3.connect(CAMINHO_BANCO).execute("SELECT valor FROM preferencias WHERE chave = 'estabelecimento'").fetchone()
        return r[0] if r and r[0] else "Gestão do Estúdio"
    except Exception:
        return "Gestão do Estúdio"


PASTA_LOGO = Path(__file__).resolve().parent / "logo"
EXTENSOES_LOGO = (".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp")      # o Windows salva JPEG como .jfif


def _logo_do_sistema():
    """A logo do sistema (a "cara" do chatbot): qualquer imagem na pasta logo/ (a mais recente), ou None."""
    pasta = PASTA_LOGO
    imagens = [f for f in pasta.glob("*") if f.suffix.lower() in EXTENSOES_LOGO] if pasta.exists() else []
    return max(imagens, key=lambda f: f.stat().st_mtime) if imagens else None


LOGO_DO_SISTEMA = _logo_do_sistema()
st.set_page_config(page_title=_titulo_da_aba(), page_icon=str(LOGO_DO_SISTEMA) if LOGO_DO_SISTEMA else "💆",
                   layout="wide")

S = st.session_state
BANCOS = {"Demonstração (dados fictícios)": CAMINHO_DEMO, "Meu estúdio (dados reais)": CAMINHO_BANCO}
DATA_DEMO = date(2026, 9, 23)   # "hoje" fixo do banco de demonstração (base dos testes e do catálogo)
ARQUIVO_LOG = CAMINHO_BANCO.parent / "log_uso.csv"

AJUDA = ("Posso **registrar** atendimentos, vendas de produto, compras, despesas, perdas, quando um produto "
         "acaba e quanto você contou no estoque, **corrigir ou apagar** o que já foi registrado, "
         "e **responder** sobre faturamento, saldo, gastos, estoque, lucro, procedimentos e clientes.\n\n"
         "Exemplos: *fiz limpeza na maria 180* · *comprei 2 frascos de gel por 116* · "
         "*acabou o tônico* · *tenho 85 luvas* · *quanto faturei esse mês?* · *qual procedimento dá mais lucro?*")


# Perguntas que o motor já responde, mas que a IA da versão 1 ainda não sabe pedir.
# A ação é o que a IA da versão 2 deveria devolver para cada pergunta.
F, E, L, C = "consulta_financeiro", "consulta_estoque", "consulta_lucratividade", "consulta_clientes"


# =====================================================================
# Estado da conversa
# =====================================================================

def zerar_conversa():
    S.historico = []      # [{"papel": "user"|"assistant", "texto", "tabela", "legenda"}]
    S.fila = []           # ações de uma mensagem que ainda vão ser tratadas
    S.atual = None        # registro em andamento: {"acao", "resumo", "perguntas", "tentativas", "corrigido", "mensagem"}
    S.estado = "livre"    # livre | clareza | confirmacao | correcao
    S.pergunta = None     # pergunta de clareza em aberto: {"campo", "texto", "opcoes"}
    S.potes = []          # perguntas "acabou o pote?" em aberto
    S.sugestoes = []      # sugestões de calibração de receita
    S.tempo_ia = 0.0
    S.mensagem_origem = ""
    S.consulta_pendente = None   # consulta ambígua esperando escolha: {"acao", "opcoes"}
    S.ultima_consulta = None     # última consulta respondida, para entender "e sem estoque?"


if "historico" not in S:
    zerar_conversa()


def responder(texto, tabela=None, legenda=None, entendi=None):
    S.historico.append({"papel": "assistant", "texto": texto, "tabela": tabela, "legenda": legenda, "entendi": entendi})


def falar_usuario(texto):
    S.historico.append({"papel": "user", "texto": texto, "tabela": None, "legenda": None})


def numero(texto):
    """Primeiro número do texto: '1.200,50' -> 1200.5, '40u' -> 40, 'R$ 180' -> 180."""
    achado = re.search(r"\d+(?:[.,]\d+)*", str(texto))
    if not achado:
        return None
    n = achado.group(0)
    if "," in n:
        n = n.replace(".", "").replace(",", ".")
    elif n.count(".") > 1:
        n = n.replace(".", "")
    return float(n)


def registrar_log(desfecho):
    """Guarda cada registro para as métricas do sistema (confirmado de primeira, tempo da IA)."""
    if not S.atual:
        return
    novo = not ARQUIVO_LOG.exists()
    ARQUIVO_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(ARQUIVO_LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if novo:
            w.writerow(["data_hora", "banco", "mensagem", "intent", "desfecho",
                        "perguntas_de_clareza", "corrigido", "confirmado_de_primeira", "tempo_ia_s"])
        a = S.atual
        w.writerow([datetime.now().isoformat(timespec="seconds"), S.get("banco"), a.get("mensagem", ""),
                    a["acao"].get("intent"), desfecho, a["perguntas"], a["corrigido"],
                    desfecho == "confirmado" and a["perguntas"] == 0 and not a["corrigido"],
                    round(a.get("tempo_ia", 0), 2)])


# =====================================================================
# Conversa: IA -> motor -> perguntas -> confirmação
# =====================================================================

INICIO_CONTINUACAO = ("e ", "mas ", "agora ", "tambem ", "so que ", "e,")


def parece_continuacao(texto):
    """'e sem estoque?', 'mas e em julho?', 'e a limpeza?': continua a consulta anterior.
    Só nesses casos a consulta anterior vai para a IA; senão ela 'gruda' no assunto anterior
    (ex.: 'qual procedimento mais vendi?' virava vendas de produto)."""
    t = normalizar(texto) or ""
    return t.startswith(INICIO_CONTINUACAO) or len(t.split()) <= 3


def contexto_pendente(texto=None):
    if S.estado == "confirmacao" and S.atual:
        return S.atual["resumo"]
    if S.estado == "correcao" and S.atual:
        return S.atual["resumo"] + " O que está errado?"
    if S.estado == "clareza" and S.pergunta:
        return S.pergunta["texto"]
    if S.potes:
        return S.potes[0]["texto"]
    if S.get("ultima_consulta") and (texto is None or parece_continuacao(texto)):
        return "Consulta anterior: " + json.dumps(S.ultima_consulta, ensure_ascii=False)
    return None


MESES_RE = "janeiro|fevereiro|marco|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"


def regras_de_seguranca(texto, acoes):
    """Correções depois da IA, para frases com um padrão claro que a IA às vezes não respeita.
    Valem para QUALQUER frase com o padrão (não só para um exemplo). Achadas pelo Teste 2."""
    t = normalizar(texto) or ""
    original = str(texto).lower()
    consultas = [a for a in acoes if a.get("intent", "").startswith("consulta_")]

    # "tenho 85 luvas" é CONTAGEM ("tenho quantas luvas?" continua sendo pergunta)
    m = re.match(r"^(?:eu )?tenho (\d+(?:[.,]\d+)?) (?:de )?(.+)$", t)
    if m and "?" not in original and not re.search(r"\bquant", t):
        return [{"intent": "registrar_contagem", "produto": m.group(2),
                 "quantidade": float(m.group(1).replace(",", "."))}]

    # "quando a Camila vem / volta?" é a AGENDA dela
    m = re.search(r"\bquando (?:a|o) (.+?) (?:vem|volta|vai vir|vai voltar|esta marcad|tem horario)\b", t)
    if m:
        cli = next((a.get("cliente") for a in acoes if a.get("cliente")), None) or m.group(1)
        return [{"intent": "consulta_agenda", "cliente": cli}]
    # "a Renata já faltou quantas vezes?" são as faltas DELA (a agenda dela), não o ranking geral
    m = re.search(r"\b(?:a|o) (.+?) (?:ja )?faltou quantas vezes\b|\bquantas vezes (?:a|o) (.+?) faltou\b|"
                  r"\bquantas faltas (?:a|o|da|do) (.+?)(?: tem| teve|$)", t)
    if m:
        cli = next((a.get("cliente") for a in acoes if a.get("cliente")), None) or next(g for g in m.groups() if g)
        return [{"intent": "consulta_agenda", "cliente": cli}]

    for a in consultas:
        # um ano escrito na frase ("agosto de 2025") tem que estar no período
        ano = re.search(rf"\b({MESES_RE})(?: de)? (20\d\d)\b", t)
        if ano and (not a.get("periodo_texto") or ano.group(2) not in str(a.get("periodo_texto"))):
            a["periodo_texto"] = f"{ano.group(1)} de {ano.group(2)}"
        # "de março até agosto": o período inteiro (não só "desde março")
        faixa = re.search(rf"\bde ({MESES_RE})(?: de 20\d\d)? (?:ate|a) ({MESES_RE})(?: de 20\d\d)?\b", t)
        if faixa and normalizar(str(a.get("periodo_texto") or "")) != faixa.group(0):
            a["periodo_texto"] = faixa.group(0)
        # "dura até quando / quando acaba": quando vai acabar
        if re.search(r"\b(dura ate quando|ate quando dura|quando (?:vai )?acaba|vai acabar quando|dura quanto tempo)\b", t) \
                and a.get("produto"):
            a.update(intent="consulta_estoque", metrica="acabando")
        # "o que eu fiz hoje": a LISTA de atendimentos
        if re.search(r"\bo que (?:eu )?(?:fiz|atendi)\b", t):
            a.update(intent="consulta_financeiro", metrica="lista_vendas", tipo_venda="servicos")
            if not a.get("periodo_texto"):
                a["periodo_texto"] = next((x for x in ("hoje", "ontem") if x in t.split()), None)
        # "quais despesas / compras / vendas": a LISTA, não o total
        if a.get("intent") == "consulta_financeiro" and not str(a.get("metrica") or "").startswith("lista_"):
            if re.search(r"\b(?:quais|que) (?:despesas|contas)\b", t):
                a["metrica"] = "lista_despesas"
            elif re.search(r"\b(?:quais|que) compras\b|\bo que (?:eu )?comprei\b", t):
                a["metrica"] = "lista_compras"
            elif re.search(r"\b(?:quais|que) vendas\b", t):
                a["metrica"] = "lista_vendas"
        # "aumentei quanto do mês passado pra esse?" sem dizer o quê: o FATURAMENTO
        if re.search(r"\b(aumentei|cresci|diminui|melhorei|piorei)\b", t) and \
                not re.search(r"lucr|gast|despes|caixa|patrimon|ativo|atendiment|client|estoque|sobr|produto", t):
            a.update(intent="consulta_financeiro", metrica="faturamento")
        # "e se eu fizer 20 spa?": a simulação nova SUBSTITUI a anterior (só os procedimentos desta frase)
        if a.get("intent") == "consulta_simulacao" and t.startswith("e se") and a.get("itens"):
            citados = [i for i in a["itens"]
                       if any(w in t for w in (normalizar(str(i.get("procedimento") or "")) or "").split() if len(w) > 3)]
            if citados and len(citados) < len(a["itens"]):
                a["itens"] = citados
    return acoes


def processar(motor, texto, acoes_prontas=None, mostrado=None):
    falar_usuario(mostrado or texto)

    # Resposta digitada para a pergunta de uma consulta ("em valor ou em produtos?")
    if S.get("consulta_pendente") and acoes_prontas is None:
        op = opcao_digitada(texto, S.consulta_pendente["opcoes"])
        if op:
            escolher_consulta(motor, op, ja_falado=True)
            return
    S.consulta_pendente = None      # mandou outra coisa: a pergunta da consulta fica para trás

    # Resposta digitada para uma pergunta de clareza
    if S.estado == "clareza" and S.pergunta:
        if not S.pergunta["opcoes"]:
            responder_campo(motor, texto)
            return
        for op in S.pergunta["opcoes"]:   # digitou o nome de uma das opções
            if normalizar(texto) and (normalizar(texto) in normalizar(op["rotulo"])
                                      or normalizar(op["rotulo"]) in normalizar(texto)):
                aplicar_opcao(motor, op, ja_falado=True)
                return

    contexto = contexto_pendente(texto)
    if acoes_prontas is None:
        try:
            inicio = time.time()
            acoes = ia.interpretar(texto, contexto, conexao=motor.conn, nome=motor.preferencia("nome"))["acoes"]
            S.tempo_ia = time.time() - inicio
        except Exception as erro:   # sem chave, sem internet, créditos esgotados...
            responder(f"⚠️ Não consegui usar a IA: {ia.explicar_erro(erro)}")
            return
    else:
        acoes, S.tempo_ia = acoes_prontas, 0.0
    # guarda o que a IA entendeu junto da mensagem, para a conversa exportada mostrar
    for h in reversed(S.historico):
        if h["papel"] == "user":
            h["ia"] = {"acoes": [{k: v for k, v in a.items() if v not in (None, "", [])} for a in acoes],
                       "contexto": contexto, "tempo_s": round(S.tempo_ia, 2),
                       "origem": "IA" if acoes_prontas is None else "ação pronta (sem IA)"}
            break
    S.mensagem_origem = texto

    # simulação: "AINDA / FALTA vender para lucrar X" desconta o que já foi feito no mês; "um curso de 1000"
    # é despesa A MAIS (não a despesa do mês inteiro). Regras de segurança: valem mesmo se a IA esquecer.
    t_norm = normalizar(texto) or ""
    for a in acoes:
        if a.get("intent") == "consulta_simulacao":
            if a.get("meta_lucro") and re.search(r"\b(ainda|falta|faltam|resta)\b", t_norm):
                a["restante"] = True
            if a.get("despesas") and not a.get("despesas_extras") and \
                    re.search(r"\b(curso|a mais|extra|alem)\b", t_norm) and \
                    not re.search(r"\bdespesas? (do mes|normais|fixas)\b", t_norm):
                a["despesas_extras"], a["despesas"] = a["despesas"], None

    # registro sem data, mas a frase diz quando ("ontem fiz peeling na luana"): senão iria com a data de hoje
    quando = re.search(r"\b(anteontem|ontem|segunda|terca|quarta|quinta|sexta|sabado|domingo)\b", t_norm)
    for a in acoes:
        if quando and a.get("intent", "").startswith("registrar_") and not a.get("data_texto"):
            a["data_texto"] = quando.group(1)
    # "quais clientes vieram": é a lista de clientes, não o número de atendimentos
    if re.search(r"\b(quais|quem|que) (clientes? )?(vieram|veio|atendi)\b", t_norm):
        for a in acoes:
            if a.get("intent") == "consulta_financeiro" and a.get("metrica") == "atendimentos" and not a.get("cliente"):
                a.update(intent="consulta_clientes", metrica="visitas")

    # as outras regras de segurança (achadas pelo Teste 2)
    if acoes_prontas is None:
        acoes = regras_de_seguranca(texto, acoes)

    # "e em agosto?": se a IA não trouxe o período, vale o da consulta anterior
    anterior = S.get("ultima_consulta") or {}
    if (normalizar(texto) or "").startswith("e ") and anterior.get("periodo_texto"):
        for a in acoes:
            if a["intent"].startswith("consulta_") and not a.get("periodo_texto"):
                a["periodo_texto"] = anterior["periodo_texto"]

    if S.estado == "correcao" and acoes and acoes[0]["intent"] == S.atual["acao"]["intent"]:
        # ela reescreveu o registro: vale como correção do que está em aberto
        aplicar_correcoes(motor, {k: v for k, v in acoes[0].items() if k != "intent" and v is not None})
        acoes = acoes[1:]
    elif acoes and acoes[0]["intent"] == "resposta_pendente":
        tratar_resposta(motor, acoes[0])
        acoes = acoes[1:]
    elif S.estado in ("confirmacao", "clareza", "correcao"):
        registrar_log("abandonado")
        responder("_(Deixei de lado o registro anterior, que não foi confirmado.)_")
        S.atual, S.estado, S.pergunta = None, "livre", None

    unicas = []                   # a IA às vezes devolve a mesma ação duas vezes: responde uma só
    for a in acoes:
        if a not in unicas:
            unicas.append(a)
    S.fila.extend(unicas)
    S.lote = []
    avancar(motor)
    comparar_lote()


GLOSSARIO = {
    "estoque": ("**Considerando o estoque** (o \"lucro de verdade\"): o produto só vira custo quando é **usado** "
                "num atendimento. Comprar um frasco de R$ 100 não diminui o lucro; usar 10% dele diminui R$ 10.\n\n"
                "**Sem considerar o estoque** (\"só o dinheiro\"): conta o que **entrou e saiu** do caixa. A compra "
                "do frasco sai inteira no dia em que foi paga.\n\n"
                "Por isso um mês em que você compra muito parece fraco no caixa, mas pode ter um lucro ótimo: o que "
                "você comprou ainda está na prateleira. A diferença entre os dois é quanto o estoque aumentou ou "
                "diminuiu (e, no crédito, as parcelas que ainda vão entrar ou sair)."),
    "lucro": ("**Lucro** é o número final: tudo o que entrou de vendas menos os custos. Pode ser **considerando o "
              "estoque** (produto vira custo quando é usado) ou **sem considerar** (só o dinheiro que entrou e saiu)."),
    "resultado": ("**Resultado** é o balanço detalhado do período: as entradas e as saídas linha por linha, e o "
                  "lucro no fim. Também pode ser com ou sem estoque."),
    "faturamento": ("**Faturamento** (ou receita) é tudo o que você vendeu: serviços, combos e produtos. Não "
                    "desconta nenhum custo."),
    "despesa": ("**Despesa** é o gasto do funcionamento: aluguel, luz, internet, imposto, limpeza. Não inclui "
                "os produtos usados nas clientes."),
    "gasto": "**Gasto** é toda saída de dinheiro: despesas + compras de produtos.",
    "custo": "**Custo** é o valor dos produtos usados nos atendimentos (pelo preço médio que você pagou).",
    "prejuizo": "**Prejuízo** é quando o lucro fica negativo: saiu (ou custou) mais do que entrou.",
    "perda": "**Perda** é produto que estragou, venceu, caiu ou derramou sem ser usado numa cliente.",
    "saldo": "**Saldo / caixa** é quanto dinheiro você tem: o que entrou menos o que saiu.",
    "ativo": ("**Ativo** é tudo o que o estúdio tem: dinheiro + produtos em estoque + parcelas a receber. "
              "**Patrimônio** é o ativo menos o que você ainda tem a pagar."),
    "combo": ("**Combo** é quando a cliente paga várias sessões de uma vez. O valor entra no faturamento no dia da "
              "venda, e cada sessão feita depois é registrada com R$ 0 (já foi paga)."),
    "parcelamento": ("**No crédito**, o lucro conta a venda (ou compra) inteira no dia em que aconteceu, mas o "
                     "dinheiro entra (ou sai) em parcelas, uma por mês, a partir do mês seguinte."),
    "ticket": "**Ticket médio** é quanto você recebe, em média, por atendimento.",
}
SINONIMOS_GLOSSARIO = {"considerar": "estoque", "sem estoque": "estoque", "com estoque": "estoque",
                       "receita": "faturamento", "patrimonio": "ativo", "caixa": "saldo", "parcela": "parcelamento",
                       "credito": "parcelamento", "prejuizo": "prejuizo", "despesas": "despesa", "gastos": "gasto",
                       "perdas": "perda", "balanco": "resultado", "pacote": "combo"}


def explicar(termo):
    """Explica um termo (a tabela de termos combinada com a dona)."""
    t = normalizar(termo) or ""
    for chave, alvo in list(SINONIMOS_GLOSSARIO.items()) + [(k, k) for k in GLOSSARIO]:
        if chave in t:
            return "💡 " + GLOSSARIO[alvo]
    return ("💡 Posso explicar: " + ", ".join(sorted(GLOSSARIO)) + ". Ex.: *qual a diferença de considerar ou não "
            "o estoque?*")


def _valor_principal(acao, res):
    """O número principal de uma consulta, para comparar dois períodos."""
    r, m = res.get("resultado"), acao.get("metrica")
    if isinstance(r, (int, float)):
        return r
    if isinstance(r, dict):
        for chave in ("lucro", "total", "saldo", "ticket"):
            if isinstance(r.get(chave), (int, float)):
                return r[chave]
    return None


def comparar_lote():
    """'Faturei mais em julho ou em agosto?': a IA manda a mesma consulta para os dois períodos, e aqui
    sai a diferença entre eles."""
    lote = S.get("lote") or []
    if len(lote) != 2:
        return
    (a1, r1), (a2, r2) = lote
    chave = lambda a: (a.get("intent"), a.get("metrica"), a.get("estoque"), a.get("procedimento"), a.get("cliente"))
    if chave(a1) != chave(a2) or r1.get("periodo") == r2.get("periodo"):
        return
    v1, v2 = _valor_principal(a1, r1), _valor_principal(a2, r2)
    if v1 is None or v2 is None:
        return
    fmt = brl if a1.get("metrica") != "atendimentos" else (lambda x: f"{x:.0f} atendimentos")
    nome = lambda a, r: ("hoje" if a.get("metrica") == "ativo" and r.get("periodo") == "todo o histórico"
                         else r.get("periodo"))
    r1, r2 = {**r1, "periodo": nome(a1, r1)}, {**r2, "periodo": nome(a2, r2)}
    dif = v2 - v1
    pct = f" ({dif / abs(v1):+.0%})".replace(".", ",") if v1 else ""
    if abs(dif) < 0.005:
        responder(f"📊 **{r1['periodo']}** e **{r2['periodo']}** ficaram iguais: {fmt(v1)}.")
    else:
        maior, menor = (r2["periodo"], r1["periodo"]) if dif > 0 else (r1["periodo"], r2["periodo"])
        responder(f"📊 Comparando: **{maior}** ficou {fmt(abs(dif))} acima de **{menor}**{pct}.")
    S.historico[-1]["painel"] = filtros_do_painel(a1)


def avancar(motor):
    """Trata as ações da fila até precisar de uma resposta da dona."""
    while S.fila and S.estado == "livre":
        acao = S.fila.pop(0)
        intent = acao["intent"]
        if intent.startswith("registrar_") or intent in ("configurar_taxa", "alterar_cadastro", "corrigir_registro",
                                                          "configurar_cartao", "atualizar_agendamento"):
            S.atual = {"acao": acao, "resumo": None, "perguntas": 0, "tentativas": 0, "corrigido": False,
                       "mensagem": S.mensagem_origem, "tempo_ia": S.tempo_ia}
            preparar_atual(motor)
        elif intent.startswith("consulta_"):
            responder_consulta(motor, acao)
        elif intent == "atualizar_estoque":
            responder("📋 Abrindo a **atualização do estoque**: preencha só o que mudou e confira as diferenças "
                      "antes de confirmar.")
            S.ir_para = "Estoque"
        elif intent == "explicar":
            responder(explicar(acao.get("termo")))
        elif intent == "resposta_pendente":
            responder("Não havia nenhuma pergunta em aberto. " + AJUDA)
        else:
            # conversa fora do contexto: a IA já mandou a resposta curta; se passar na trava, aparece
            if acao.get("texto") and ia.texto_livre_seguro(acao["texto"]):
                responder("💬 " + acao["texto"])
            else:
                responder(AJUDA)


def preparar_atual(motor):
    prep = motor.preparar(S.atual["acao"])
    if prep.perguntas:                      # verificação de clareza
        p = prep.perguntas[0]
        S.estado = "clareza"
        S.pergunta = {"campo": p.campo, "texto": p.texto, "opcoes": p.opcoes}
        S.atual["perguntas"] += 1
        responder("❓ " + p.texto)
    elif prep.resumo is None:               # nada a gravar (ex.: fim de pote sem pote aberto)
        responder(" ".join(prep.avisos) or "Não havia nada para registrar.")
        S.atual, S.estado = None, "livre"
        avancar(motor)
    else:                                   # confirmação
        S.estado = "confirmacao"
        S.atual["resumo"] = prep.resumo
        extra = f"\n\n_({'; '.join(prep.avisos)})_" if prep.avisos else ""
        responder("📝 " + prep.resumo + extra)


INTENTS_COM_CLIENTE = ("registrar_venda", "registrar_venda_produto", "registrar_combo")


def repassar_cliente(mudanca):
    """A cliente respondida para uma venda vale para as outras vendas da mesma mensagem
    ('vendi um pacote com 3 limpezas e 2 peelings' -> a cliente é a mesma nas duas)."""
    dados = {k: v for k, v in mudanca.items() if k in ("cliente", "cliente_id", "cliente_nova") and v is not None}
    if not dados:
        return
    for a in S.fila:
        if a.get("intent") in INTENTS_COM_CLIENTE and not a.get("cliente") and not a.get("cliente_id"):
            a.update(dados)


def aplicar_opcao(motor, opcao, ja_falado=False):
    if not ja_falado:
        falar_usuario(opcao["rotulo"])
    S.atual["acao"].update(opcao["valor"])
    repassar_cliente({**opcao["valor"], "cliente": S.atual["acao"].get("cliente")}
                     if "cliente_id" in opcao["valor"] or "cliente_nova" in opcao["valor"] else {})
    S.estado, S.pergunta = "livre", None
    preparar_atual(motor)


def responder_campo(motor, texto):
    """Resposta digitada para uma pergunta sem opções (valor, quantidade, nome...)."""
    campo = S.pergunta["campo"]
    if campo in ("valor", "quantidade", "parcelas", "taxa"):
        v = numero(texto)
        mudanca = {campo: v} if v is not None else None
    elif campo in ("procedimento_id", "produto_id"):
        mudanca = {campo: None, campo.replace("_id", ""): texto}
    elif campo == "cliente_id":
        mudanca = {"cliente_id": None, "cliente": texto}
    elif campo == "tipo_valor":
        t = normalizar(texto) or ""
        mudanca = {"tipo_valor": "unitario"} if "cada" in t else {"tipo_valor": "total"} if "total" in t else None
    else:
        mudanca = {campo: texto.strip()} if texto.strip() else None

    if mudanca is None:
        S.atual["tentativas"] += 1
        extra = " Se preferir, clique em **Cancelar**." if S.atual["tentativas"] >= 2 else ""
        responder(f"Não entendi. {S.pergunta['texto']}{extra}")
        return
    S.atual["acao"].update(mudanca)
    if campo in ("cliente", "cliente_id"):
        repassar_cliente(mudanca)
    S.estado, S.pergunta = "livre", None
    preparar_atual(motor)


def tratar_resposta(motor, acao):
    r = acao.get("resposta")
    if S.estado in ("confirmacao", "correcao") and S.atual:
        correcoes = {k: v for k, v in acao.items() if k not in ("intent", "resposta") and v is not None}
        if correcoes:
            aplicar_correcoes(motor, correcoes)
        elif r == "sim" and S.estado == "confirmacao":
            confirmar(motor)
        elif r == "nao" and S.estado == "confirmacao":
            S.estado = "correcao"      # não cancela: pergunta o que mudar
            responder("O que está errado? Me diga só o que precisa mudar "
                      "(ex.: *foi 150*, *foi na Camila Souza*). Ou clique em **Cancelar**.")
        elif S.estado == "correcao":
            responder("Não entendi a correção. O que precisa mudar? Ou clique em **Cancelar**.")
        else:
            responder("Não entendi. Confirma o registro acima?")
    elif S.potes:
        responder_pote(motor, S.potes[0], r)
    else:
        responder("Não havia nenhuma pergunta em aberto.")


def aplicar_correcoes(motor, correcoes):
    """Aplica o que a dona corrigiu no registro em aberto e mostra o resumo de novo."""
    a = S.atual["acao"]
    for nome, chaves in (("cliente", ("cliente_id", "cliente_nova")), ("procedimento", ("procedimento_id",)),
                         ("produto", ("produto_id",)), ("valor", ("valor_confirmado",)),
                         ("quantidade", ("quantidade_confirmada",)), ("unidade", ("quantidade_confirmada",))):
        if nome in correcoes:
            for chave in chaves:
                a.pop(chave, None)
    a.update(correcoes)
    S.atual["corrigido"] = True
    S.estado = "livre"
    preparar_atual(motor)


def confirmar(motor):
    """Grava o registro confirmado. Qualquer erro aparece no chat (e no log do servidor), nunca em silêncio."""
    try:
        _confirmar_registro(motor)
    except Exception as erro:
        import traceback
        traceback.print_exc()                         # vai para o log (no Streamlit Cloud: Manage app)
        print("[confirmar] ação:", S.get("atual"), flush=True)
        try:
            motor.conn.rollback()
        except Exception:
            pass
        responder(f"⚠️ Não consegui gravar o registro ({type(erro).__name__}: {erro}). Nada foi salvo. "
                  "Tente de novo ou mande a mensagem outra vez.")
        S.atual, S.estado, S.pergunta = None, "livre", None


def _confirmar_registro(motor):
    if not S.get("atual"):
        responder("Não havia nenhum registro esperando confirmação.")
        S.estado = "livre"
        return
    prep = motor.preparar(S.atual["acao"])
    if not prep.pronta:
        print("[confirmar] ainda havia perguntas:", [p.texto for p in prep.perguntas], flush=True)
        preparar_atual(motor)
        return
    r = motor.executar(prep)
    responder("✅ " + r.mensagem + "".join(f"\n\n⚠️ {a}" for a in r.alertas))
    registrar_log("confirmado")
    ids = {_chave(p) for p in S.potes}
    S.potes += [p for p in r.perguntas_pote if _chave(p) not in ids]
    S.sugestoes += r.sugestoes
    S.atual, S.estado = None, "livre"
    avancar(motor)


def cancelar(motor):
    responder("Ok, não registrei nada. Se quiser, mande de novo corrigido.")
    registrar_log("cancelado")
    S.atual, S.estado, S.pergunta = None, "livre", None
    avancar(motor)


def _chave(pergunta):
    """Identifica uma pergunta 'acabou?': de um pote aberto ou de um produto contado por unidade."""
    return pergunta.get("chave") or f"p{pergunta['pote_id']}"


def responder_pote(motor, pote, resposta):
    if pote.get("tipo") == "unidade":
        r = motor.responder_fim_unidade(pote["produto_id"], resposta)
    else:
        r = motor.responder_pote(pote["pote_id"], resposta)
    S.potes = [p for p in S.potes if _chave(p) != _chave(pote)]
    if r.perguntas_pote:                    # resposta vaga: pergunta de novo
        S.potes.insert(0, r.perguntas_pote[0])
        responder("❓ " + r.perguntas_pote[0]["texto"])
        return
    responder("✅ " + r.mensagem + "".join(f"\n\n⚠️ {a}" for a in r.alertas))
    S.sugestoes += r.sugestoes


# ---------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------

def _q(v):
    return f"{v:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".").replace(",0", "")


def _pct(v):
    return f"{100 * v:.0f}%"


def _data_br(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def com_nome(motor, texto, chance=0.3):
    """De vez em quando, a resposta começa pelo nome da dona ('Ana, você faturou...'). Em toda resposta ficaria
    artificial; só quando a frase começa com uma palavra comum (não com número, negrito, emoji ou lista)."""
    nome = motor.preferencia("nome")
    if not nome or random.random() > chance or not texto or not texto[0].isalpha() or texto.startswith(nome):
        return texto
    return f"{nome}, {texto[0].lower()}{texto[1:]}"


def _var(*opcoes):
    """Uma das frases, sorteada: a resposta varia um pouco, mas os números vêm sempre do motor."""
    return random.choice(opcoes)


def _cap(em):
    """' em **agosto de 2026**' -> 'Em **agosto de 2026**' (para começar a frase pelo período)."""
    s = (em or "").strip()
    if not s:
        return "No total"
    i = next((k for k, ch in enumerate(s) if ch.isalpha()), 0)      # pula os ** do negrito
    return s[:i] + s[i].upper() + s[i + 1:]


def _n(n, palavra):
    """'1 atendimento', '3 atendimentos'."""
    return f"{n} {palavra}{'' if n == 1 else 's'}"


def _em(periodo):
    """Período por extenso encaixado na frase: ' de **maio a agosto de 2026**', ' em **setembro de 2026**'."""
    if not periodo:
        return ""
    for inicio, prep in (("de ", ""), ("últimos", "nos "), ("últimas", "nas "), ("semana passada", "na "),
                         ("esta semana", "n"), ("hoje", ""), ("ontem", ""), ("anteontem", "")):
        if periodo.startswith(inicio):
            return f" {prep}**{periodo}**"
    return f" em **{periodo}**"


def _empate(lista, chave):
    """Os primeiros da lista que empatam no mesmo valor de `chave`."""
    return [x for x in lista if abs(x[chave] - lista[0][chave]) < 1e-9] if lista else []


def _nomes(itens, campo):
    nomes = [x[campo] for x in itens]
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def responder_consulta(motor, acao):
    if not acao.get("metrica") and acao.get("intent") not in ("consulta_estoque", "consulta_simulacao", "consulta_agenda"):
        responder("Não entendi o que você quer consultar. " + AJUDA)
        return
    try:
        res = motor.consultar(acao)
    except ValueError:
        responder("Ainda não sei responder essa consulta. " + AJUDA)
        return
    if "aviso" in res:                      # ex.: cliente que não existe
        responder("🔎 " + res["aviso"])
        return
    if "pergunta" in res:                   # consulta ambígua: pergunta antes de responder
        S.consulta_pendente = {"acao": acao, "opcoes": res["opcoes"]}
        responder("❓ " + res["pergunta"])
        return
    texto, tabela = montar_resposta(motor, acao, res)
    texto = com_nome(motor, texto)
    if acao.get("por_mes"):
        valor = _valor_principal(acao, res)
        meses = res.get("meses") or 1
        if valor is not None:
            texto += (f"\n\n📅 **Média por mês: {brl(valor / meses) if acao.get('metrica') != 'atendimentos' else f'{valor / meses:.1f} atendimentos'}**"
                      f" ({_q(round(meses, 1))} meses no período).")
    S.ultima_consulta = {k: v for k, v in acao.items() if v not in (None, "")}
    S.setdefault("lote", []).append((acao, res))
    outras = [p for p in res["premissas"] if not p.startswith("período: ")]
    responder(texto, tabela, " · ".join(outras) or None,
              entendi=entendido(motor, acao, res).replace("🔎 Entendi: ", ""))
    if dados_grafico(acao, res) or acao.get("grafico") or res.get("serie"):
        # os gráficos ficam no Painel: a resposta ganha um botão que abre o painel com os filtros da pergunta
        S.historico[-1]["painel"] = filtros_do_painel(acao)


def opcao_digitada(texto, opcoes):
    """Qual opção a dona escolheu digitando ("sem estoque", "em valor"...): a do sinônimo mais longo."""
    t = f" {normalizar(texto) or ''} "
    melhor, tamanho = None, 0
    for op in opcoes:
        for s in [normalizar(op["rotulo"]) or ""] + [normalizar(x) for x in op.get("sinonimos", [])]:
            if s and f" {s} " in t and len(s) > tamanho:
                melhor, tamanho = op, len(s)
    return melhor


def escolher_consulta(motor, opcao, ja_falado=False):
    """A dona escolheu uma opção da pergunta de uma consulta (ex.: 'Em valor')."""
    pend = S.consulta_pendente
    S.consulta_pendente = None
    if not ja_falado:
        falar_usuario(opcao["rotulo"])
    responder_consulta(motor, {**pend["acao"], **opcao["valor"]})


def por_que_negativo(r):
    """Explica um lucro negativo em uma frase, para ele nunca aparecer 'solto'."""
    if r.get("com_estoque"):
        fat = r["faturamento"]
        custos = [("despesas", r["despesas"]), ("produtos usados", r["produtos_usados"]),
                  ("perdas de produto", r["perdas"]), ("produtos vendidos", r.get("custo_vendidos", 0))]
        maior = max(custos, key=lambda x: x[1])
        if fat <= 0.005:
            return "💡 **Por que negativo:** não houve vendas no período, mas houve custos (" + \
                ", ".join(f"{n} {brl(v)}" for n, v in custos if v > 0.005) + ")."
        return (f"💡 **Por que negativo:** os custos passaram do que foi vendido ({brl(fat)}). O que mais pesou: "
                f"{maior[0]}, {brl(maior[1])}." + (" Se foi uma perda grande (algo quebrou ou venceu), ela sozinha "
                                                   "pode explicar o mês." if maior[0] == "perdas de produto" else
                                                   " Despesas como o aluguel entram inteiras no mês, mesmo com "
                                                   "poucos atendimentos." if maior[0] == "despesas" else ""))
    cx = r["caixa"]
    compras = cx["saidas"]["compras de produtos à vista"] + cx["saidas"]["parcelas pagas"]
    txt = f"💡 **Por que negativo:** saiu mais dinheiro ({brl(r['saiu'])}) do que entrou ({brl(r['entrou'])})."
    if compras > 0.005:
        txt += (f" {brl(compras)} foram compras de produto (ou parcelas delas): esse dinheiro virou estoque, "
                f"que vai ser usado nos próximos atendimentos.")
    return txt


def montar_resposta(motor, acao, res):
    """Texto (e tabela, se houver) da resposta. O período vai sempre por extenso."""
    if acao.get("intent") == "consulta_clientes" and acao.get("metrica") == "faltas":
        r = res["resultado"]
        if not r:
            return f"Nenhuma falta registrada {res['periodo']}.", None
        p = r[0]
        texto = (f"Quem mais falta é **{p['cliente']}**: {_n(p['faltas'], 'falta')} em {p['horarios']} horários "
                 f"({p['taxa'] * 100:.0f}%).").replace(".0%", "%")
        tabela = [{"Cliente": x["cliente"], "Faltas": x["faltas"], "Horários": x["horarios"],
                   "Taxa de falta": f"{x['taxa'] * 100:.0f}%"} for x in r[:10]]
        return texto, tabela
    if res.get("agenda"):
        r = res["resultado"]
        hs, conta, hoje = r["horarios"], r["contagem"], motor.hoje().isoformat()
        historico = "histórico" in res["periodo"]
        if historico:                                 # uma cliente: a lista mostra só os próximos horários
            hs = [h for h in hs if h["data"] >= hoje and h["status"] == "agendado"]
        partes = [f"{conta['realizado']} vieram" if conta["realizado"] else "",
                  f"{conta['faltou']} faltaram" if conta["faltou"] else "",
                  f"{conta['cancelado']} desmarcaram" if conta["cancelado"] else "",
                  f"{conta['agendado']} ainda marcados" if conta["agendado"] else ""]
        partes = [p for p in partes if p]
        resumo = ""
        if partes:
            resumo = "\n\nNo período: " + " · ".join(partes) + "."
            if r["taxa_falta"] is not None and (conta["faltou"] or conta["realizado"] > 3):
                resumo += f" Taxa de falta: **{r['taxa_falta'] * 100:.1f}%**".replace(".", ",") + "."
        if not hs and not partes:
            return f"Nenhum horário marcado ({res['periodo']}).", None
        if historico:
            texto = (f"**{_n(len(hs), 'próximo horário')}** marcado{'s' if len(hs) != 1 else ''}." if hs
                     else "Nenhum próximo horário marcado.") + resumo
        else:
            texto = _var(f"Você tem **{_n(len(hs), 'horário')}** ({res['periodo']}):",
                         f"Na agenda ({res['periodo']}): **{_n(len(hs), 'horário')}**.") + resumo
        longo = (r["fim"] - r["inicio"]).days > 31 and not historico
        if longo:                                     # período longo: o resumo basta (a lista fica na 📅 Agenda)
            return texto + "\n\n_A lista completa fica em 📅 Agenda._", None
        dias = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
        tabela = [{"Dia": f"{dias[date.fromisoformat(h['data']).weekday()]} {h['data'][8:10]}/{h['data'][5:7]}",
                   "Hora": h["hora"] or "—", "Cliente": h["cliente"], "Procedimento": h["procedimento"] or "—",
                   "Situação": motor.STATUS_AGENDA[h["status"]]} for h in hs]
        return texto, tabela or None
    if res.get("serie"):
        r = res["resultado"]
        meses = r["meses"]
        fmt = (lambda v: f"{v:.0f} atendimentos") if r["metrica"] == "atendimentos" else brl
        completos = [x for x in meses if not x["parcial"]] or meses
        maior = max(completos, key=lambda x: x["valor"])
        menor = min(completos, key=lambda x: x["valor"])
        media = sum(x["valor"] for x in completos) / len(completos)
        nome = {"lucro": "Lucro" + (" considerando o estoque" if r["com_estoque"] else " sem considerar o estoque")}.get(
            r["metrica"], ROTULOS.get(r["metrica"], r["metrica"]).capitalize())
        texto = (f"{nome} mês a mês, de {meses[0]['mes']} a {meses[-1]['mes']}: o melhor mês foi {maior['mes']} "
                 f"({fmt(maior['valor'])}) e o mais fraco, {menor['mes']} ({fmt(menor['valor'])}). "
                 f"A média foi {fmt(media)} por mês.")
        if meses[-1]["parcial"]:
            texto += f" {meses[-1]['mes']} ainda está em andamento ({fmt(meses[-1]['valor'])} até agora)."
        return texto, [{"Mês": x["mes"] + (" (em andamento)" if x["parcial"] else ""), "Valor": fmt(x["valor"])} for x in meses]
    m, r, it = acao.get("metrica") or "quantidade", res["resultado"], acao["intent"]
    menos = normalizar(acao.get("ordem")) == "menos"
    if menos and it == "consulta_lucratividade" and isinstance(r, list):
        r = list(reversed(r))          # "o menos vendido", "o mais barato": o fim da lista vem primeiro
    em = _em(res.get("periodo"))
    tabela = None

    if it == "consulta_financeiro":
        if m == "faturamento":
            quem = f" com {acao['cliente'].title()}" if acao.get("cliente") else ""
            n = _n(res['atendimentos'], 'atendimento')
            texto = _var(f"Você faturou **{brl(r)}**{quem}{em}, com {n}.",
                         f"{_cap(em)}, o faturamento{quem} foi de **{brl(r)}** ({n}).",
                         f"Foram **{brl(r)}** em vendas{quem}{em}, com {n}.")
            if not acao.get("procedimento"):
                prod = res.get("produtos") or 0
                if prod > 0.005:
                    texto += _var(f"\n\nDesse total, {brl(r - prod)} vieram dos serviços e {brl(prod)} de produtos "
                                  f"que as clientes levaram para casa.",
                                  f"\n\nSão {brl(r - prod)} em serviços e {brl(prod)} em produtos vendidos para levar.")
                else:
                    texto += "\n\nTudo veio dos serviços: nenhum produto foi vendido para levar para casa."
            return texto, None
        if m == "atendimentos":
            return _var(f"Você fez **{_n(r, 'atendimento')}**{em}, somando {brl(res['faturamento'])}.",
                        f"{_cap(em)}, foram **{_n(r, 'atendimento')}** ({brl(res['faturamento'])} no total).",
                        f"Foram **{_n(r, 'atendimento')}**{em}, que renderam {brl(res['faturamento'])}."), None
        if m == "saldo":
            if r < -0.005:
                texto = (f"Saiu mais dinheiro do que entrou{em}: faltaram **{brl(-r)}** no caixa "
                         f"(entradas − compras de produtos − despesas).")
            else:
                texto = f"Sobraram **{brl(r)}** no caixa{em} (entradas − compras de produtos − despesas)."
            lucro = res.get("lucro")
            if lucro is not None and abs(lucro - r) > 0.005:
                texto += (f"\n\n_Considerando o estoque (o produto só vira custo quando é usado), o "
                          f"{'prejuízo foi de ' + brl(-lucro) if lucro < 0 else 'lucro foi ' + brl(lucro)}._")
            return texto, None
        quando = em if res.get("periodo") != "todo o histórico" else ""
        if m == "ativo" and acao.get("estoque") == "sem":
            texto = f"Você tem **{brl(r['caixa'])}** em dinheiro{quando}"
            if r["a_receber"]:                    # sem os produtos, o estúdio ainda tem as parcelas a receber
                texto += (f" e **{brl(r['a_receber'])}** a receber em parcelas: **{brl(r['caixa'] + r['a_receber'])}** "
                          f"sem contar os produtos")
            texto += "."
            return (texto + f"\n\n_Somando os {brl(r['estoque'])} em produtos no estoque, o estúdio tem {brl(r['total'])}. "
                    f"O dinheiro conta o que entrou e saiu desde que você começou a usar o sistema._"), None
        if m == "ativo":
            partes = [f"{brl(r['caixa'])} em dinheiro", f"{brl(r['estoque'])} em produtos no estoque"]
            if r["a_receber"]:
                partes.append(f"{brl(r['a_receber'])} a receber (parcelas)")
            texto = _var(f"O estúdio tem **{brl(r['total'])}**{quando}: ", f"Somando tudo, o estúdio tem **{brl(r['total'])}**{quando}: ") \
                + " + ".join(partes) + "."
            if r["a_pagar"]:
                texto += (f"\n\nDescontando {brl(r['a_pagar'])} de parcelas a pagar, o **patrimônio** é "
                          f"**{brl(r['patrimonio'])}**.")
            texto += "\n\n_O dinheiro conta o que entrou e saiu desde que você começou a usar o sistema._"
            return texto, None
        if m in ("a_receber", "a_pagar"):
            verbo = "receber" if m == "a_receber" else "pagar"
            if not r["parcelas"]:
                return f"Você não tem parcelas a {verbo}{em if res.get('periodo') != 'todo o histórico' else ''}.", None
            tabela = [{"Data": _data_br(x["data"]), "O quê": x["descricao"], "Parcela": x["parcela"],
                       "Valor": brl(x["valor"])} for x in r["parcelas"]]
            quando_p = em if res.get('periodo') != 'todo o histórico' else ''
            frase = (_var(f"Ainda vão entrar **{brl(r['total'])}**{quando_p}", f"Você tem **{brl(r['total'])}** a receber{quando_p}")
                     if verbo == "receber" else
                     _var(f"Ainda faltam pagar **{brl(r['total'])}**{quando_p}", f"Você tem **{brl(r['total'])}** a pagar{quando_p}"))
            return f"{frase}, em {_n(len(r['parcelas']), 'parcela')}.", tabela
        if m in ("lista_vendas", "lista_compras", "lista_despesas", "lista_perdas"):
            nome = {"vendas": "vendas", "compras": "compras", "despesas": "despesas", "perdas": "perdas"}[r["tipo"]]
            if not r["linhas"]:
                return f"Não há {nome} registradas{em}.", None
            tabela = [{"Data": _data_br(x["data"]), "O quê": x["item"],
                       ("Cliente" if r["tipo"] == "vendas" else "Obs."): x["cliente"], "Valor": brl(x["valor"]),
                       **({"Pagamento": x.get("pagamento", "-")} if r["tipo"] == "vendas" else {})}
                      for x in r["linhas"][:80]]
            credito = " no crédito" if normalizar(acao.get("forma_pagamento")) in ("credito", "parcelado") else ""
            so = {"servicos": " de serviços", "produtos": " de produtos"}.get(r.get("so"), "")
            texto = f"**{len(r['linhas'])} {nome}{so}{credito}**{em}, somando **{brl(r['total'])}**."
            if r["tipo"] == "vendas" and not r.get("so"):
                serv = sum(x["valor"] for x in r["linhas"] if x["tipo"] in ("procedimento", "combo"))
                texto += f" {brl(serv)} em serviços + {brl(r['total'] - serv)} em produtos."
            return texto, tabela
        if m == "resumo_dia":
            return texto_resumo_dia(r["itens"]), None
        if m == "resumo_semana":
            return texto_resumo_semana(r), None
        if m == "fluxo_caixa":
            linhas = r["linhas"]
            base = ("das despesas fixas cadastradas" if r["fixas"] else
                    f"da média das despesas ({brl(r['desp_media'])} por mês; cadastre as fixas para ficar mais exato)")
            texto = (f"Hoje você tem **{brl(r['caixa_hoje'])}** em caixa. Se o movimento seguir como nos últimos 3 meses, "
                     f"ele fica em **{brl(linhas[-1]['saldo'])}** no fim de {linhas[-1]['mes']}.")
            if r["negativo"]:
                texto += f"\n\n⚠️ **Atenção:** o caixa fica negativo em **{r['negativo']}**."
            texto += (f"\n\n_Estimativa com as parcelas a receber e a pagar, {base}, e a média de vendas à vista "
                      f"({brl(r['vendas_mes'])}/mês) e de compras ({brl(r['compras_mes'])}/mês) dos últimos 3 meses._")
            tabela = [{"Mês": l["mes"], "Entra": brl(l["entra"]), "Sai": brl(l["sai"]), "Caixa no fim": brl(l["saldo"])}
                      for l in linhas]
            return texto, tabela
        if m == "taxas":
            fmt = lambda x: f"{x * 100:.2f}%".replace(".", ",")
            cad = " · ".join(f"{f['nome']}: {fmt(f['taxa'])}" for f in r["cadastro"])
            if not r["por_forma"]:
                texto = f"Você não pagou taxa de maquininha{em}."
            else:
                texto = (f"A maquininha ficou com **{brl(r['total'])}**{em}: " +
                         ", ".join(f"{brl(x['total'])} no {x['forma']}" for x in r["por_forma"]) + ".")
            aviso = "" if any(f["taxa"] for f in r["cadastro"]) else \
                " Todas estão zeradas: cadastre as taxas da sua maquininha em ⚙️ → Formas de pagamento."
            return texto + f"\n\n_Taxas de hoje: {cad}.{aviso}_", None
        if m == "lista_combos":
            if not r["combos"]:
                return f"Você não vendeu combos{em}.", None
            tabela = [{"Data": _data_br(x["data"]), "Cliente": x["cliente"], "O que tem": x["itens"],
                       "Valor": brl(x["valor"]), "Pagamento": x["pagamento"],
                       "Sessões feitas": f"{x['feitas']} de {x['sessoes']}"} for x in r["combos"]]
            return (f"Você vendeu **{_n(len(r['combos']), 'combo')}**{em}, somando **{brl(r['total'])}**."), tabela
        if m == "vendas_produtos":
            if not r["produtos"]:
                return f"Você não registrou vendas de produto{em}.", None
            x = r["produtos"][0]
            tabela = [{"Produto": p["produto"], "Vendidos": f"{_q(p['quantidade'])} {p['embalagem']}(s)",
                       "Faturou": brl(p["valor"]), "Custou": brl(p["custo"]), "Lucro": brl(p["lucro"])}
                      for p in r["produtos"]]
            lucrativo = max(r["produtos"], key=lambda p: p["lucro"])
            extra = (f" O que mais deu lucro foi {lucrativo['produto']}: {brl(lucrativo['lucro'])}."
                     if lucrativo["produto"] != x["produto"] else f" Ele também é o que mais deu lucro: {brl(x['lucro'])}.")
            return (f"Você vendeu **{brl(r['total'])}** em produtos{em} ({_n(r['vendas'], 'venda')}), com lucro de "
                    f"**{brl(r['lucro'])}** (os produtos custaram {brl(r['custo'])}). O que mais vendeu foi "
                    f"{x['produto']}: {brl(x['valor'])}.{extra}"), tabela
        if m == "perdas":
            if not r["produtos"]:
                return f"Você não registrou perdas de produto{em}.", None
            tabela = [{"Produto": x["produto"], "Quantidade": f"{_q(x['quantidade'])} {x['unidade']}",
                       "Valor": brl(x["valor"]), "Motivo": ", ".join(x["motivos"])} for x in r["produtos"]]
            x = r["produtos"][0]
            return (f"Você perdeu **{brl(r['total'])}** em produtos{em} (quebrou, venceu, derramou...). "
                    f"A maior perda foi de {x['produto']}: {brl(x['valor'])}."), tabela
        if m == "produtos_usados":
            if not r["produtos"]:
                return f"Nenhum produto foi usado{em}.", None
            tabela = [{"Produto": x["produto"], "Usado": f"{_q(x['quantidade'])} {x['unidade']}",
                       "Custo": brl(x["valor"])} for x in r["produtos"][:8]]
            return (f"Os produtos usados nos atendimentos{em} custaram **{brl(r['total'])}**. "
                    f"É esse o custo de produto que entra no lucro (e não o que você comprou)."), tabela
        if m == "saldo_com_estoque":
            v = r["variacao_estoque"]
            mudou = (f"o estoque aumentou {brl(v)}" if v > 0.005 else
                     f"o estoque diminuiu {brl(-v)}" if v < -0.005 else "o estoque ficou igual")
            if res.get("periodo_inteiro"):
                return (f"Contando o estoque, você tem **{brl(r['saldo'])}**: {brl(r['caixa'])} em caixa + "
                        f"{brl(r['estoque_fim'])} em produtos no estoque.\n\n"
                        f"Descontando os {brl(r['estoque_inicio'])} em produtos que você já tinha quando começou, "
                        f"o estúdio **lucrou {brl(r['resultado'])}** desde o começo."), None
            return (f"Contando o estoque, seu resultado{em} é **{brl(r['resultado'])}**.\n\n"
                    f"- Sobrou no caixa: {brl(r['caixa'])}\n"
                    f"- No estoque: {mudou} (de {brl(r['estoque_inicio'])} para {brl(r['estoque_fim'])})\n\n"
                    f"_{'Parte do que você gastou em produtos ainda está na prateleira.' if v > 0.005 else 'Você usou produtos que já estavam pagos antes.' if v < -0.005 else ''}_"
                    ).replace("\n\n__", ""), None
        if m == "gastos":
            if "total" in r:
                return _var(f"Você gastou **{brl(r['total'])}**{em}: {brl(r['despesas'])} em despesas e "
                            f"{brl(r['compras de produtos'])} em compras de produtos.",
                            f"{_cap(em)}, saíram **{brl(r['total'])}**: {brl(r['despesas'])} de despesas e "
                            f"{brl(r['compras de produtos'])} de compras de produtos."), None
            (nome, v), = r.items()
            return f"Você gastou **{brl(v)}** com {nome.replace('despesas com ', '')}{em}.", None
        if m == "ticket_medio":
            extra = (f" Sem contar os {r['gratuitos']} atendimentos gratuitos, **{brl(r['ticket_pagos'])}**."
                     if r["gratuitos"] else "")
            return (f"Seu ticket médio{em} é **{brl(r['ticket'])}** por atendimento "
                    f"({brl(r['faturamento'])} ÷ {r['atendimentos']}).{extra}"), None
        if m == "maior_despesa":
            if not r:
                return f"Não há despesas registradas{em}.", None
            x = r[0]
            tabela = [{"Despesa": d["descricao"], "Vezes": d["vezes"], "Total": brl(d["total"]),
                       "% das despesas": _pct(d["percentual"])} for d in r]
            return (f"A despesa que mais pesou{em} foi **{x['descricao']}**: **{brl(x['total'])}** "
                    f"({_pct(x['percentual'])} das despesas)."), tabela

    if it == "consulta_estoque":
        if m == "valor_parado":
            return f"Você tem **{brl(r)}** em produtos no estoque.", None
        if m == "rendimento":
            gar = res.get("gargalos", {})
            if len(r) == 1:
                (proc, n), = r.items()
                return (f"Com o estoque atual dá para fazer **{n}** × {proc}. "
                        f"O que limita é: {gar.get(proc, '?')}."), None
            return "Quantos ainda dá para fazer com o estoque atual:", \
                [{"Procedimento": k, "Dá para fazer": v, "O que limita": gar.get(k)} for k, v in r.items()]
        if m == "quantidade":
            det = res.get("detalhes", {})
            if len(r) == 1:
                (nome, (q, un)), = r.items()
                extra = f": {det[nome]}" if nome in det and det[nome] != f"{_q(q)} {un}" else ""
                return f"Você tem cerca de **{_q(q)} {un}** de {nome}{extra}.", None
            return "Estoque atual (estimado):", \
                [{"Produto": k, "Quantidade": f"{_q(q)} {un}",
                  "Como está": "" if det.get(k) == f"{_q(q)} {un}" else det.get(k, "")} for k, (q, un) in r.items()]
        if m == "acabando":
            com_dias = [x for x in r if x["dias"] is not None]
            if not com_dias:
                return "Ainda não há uso suficiente para estimar quando os produtos acabam.", None
            if len(r) == 1:
                x = r[0]
                if x["dias"] is None:
                    return f"{x['produto']}: {x['detalhe']}. Não teve uso nos últimos 90 dias para estimar.", None
                return (f"**{x['produto']}** ({x['detalhe']}) acaba em uns **{x['dias']} dias**, "
                        f"no ritmo dos últimos 90 dias."), None
            primeiros = _empate(com_dias, "dias")
            tabela = [{"Produto": x["produto"], "Em estoque": x["detalhe"],
                       "Acaba em": f"~{x['dias']} dias" if x["dias"] is not None else "sem uso recente"}
                      for x in r[:8]]
            return (f"O mais perto de acabar é **{_nomes(primeiros, 'produto')}**: no ritmo dos últimos 90 dias, "
                    f"acaba em uns **{primeiros[0]['dias']} dias**."), tabela
        if m == "mais_caro":
            x = r[0]
            tabela = [{"Produto": p["produto"], "Embalagem": p["embalagem"], "Custo médio": brl(p["custo_embalagem"]),
                       "Em estoque": brl(p["valor_estoque"])} for p in r[:6]]
            return (f"O item mais caro é **{x['produto']}**: {brl(x['custo_embalagem'])} por {x['embalagem']} "
                    f"(custo médio). Você tem {brl(x['valor_estoque'])} dele em estoque "
                    f"({_pct(x['percentual'])} do total)."), tabela

    if it == "consulta_lucratividade":
        if m == "ranking":
            tabela = [{"Procedimento": x["procedimento"], "Atendimentos": x["atendimentos"], "Faturamento": brl(x["receita"]),
                       "Custo": brl(x["custo_insumos"]), "Lucro": brl(x["lucro"]),
                       "Lucro por atendimento": brl(x["lucro_medio"])} for x in r]
            por_at = max(r, key=lambda x: x["lucro_medio"]) if r else None
            texto = (f"O que {'menos' if menos else 'mais'} dá lucro{em} é **{r[0]['procedimento']}**: "
                     f"**{brl(r[0]['lucro'])}** no total.")
            if por_at and por_at["procedimento"] != r[0]["procedimento"] and not menos:
                texto += (f" Por atendimento, quem vence é **{por_at['procedimento']}**: "
                          f"{brl(por_at['lucro_medio'])} cada.")
            return texto, tabela
        if m == "lucro" and "atendimentos" in r:
            return (f"{r['atendimentos']} atendimentos{em} · faturamento {brl(r['receita'])} · "
                    f"custo dos produtos {brl(r['custo_insumos'])} · lucro **{brl(r['lucro'])}** "
                    f"(média de {brl(r['lucro_medio'])} por atendimento)"), None
        if m == "lucro":
            lucro = r["lucro"]
            if lucro < -0.005:
                titulo = f"Você teve **prejuízo de {brl(-lucro)}**{em}"
            else:
                titulo = (_var(f"Você lucrou **{brl(lucro)}**{em}", f"{_cap(em)}, o lucro foi de **{brl(lucro)}**")
                          if r["com_estoque"] else
                          _var(f"Sobraram **{brl(lucro)}**{em}", f"{_cap(em)}, sobraram **{brl(lucro)}** no caixa"))
            if r["com_estoque"]:
                pu = r["produtos_usados"]
                usados = (f"− {brl(pu)} de produtos usados" if pu >= 0 else
                          f"+ {brl(-pu)} de correção dos frascos (renderam mais que o previsto e devolveram custo)")
                inv = r.get("correcao_inventario") or 0
                inv_txt = (f" − {brl(inv)} de correção de inventário" if inv > 0.005 else
                           f" + {brl(-inv)} de correção de inventário" if inv < -0.005 else "")
                texto = (f"{titulo}, considerando o estoque.\n\n"
                         f"Faturamento {brl(r['faturamento'])} {usados} − "
                         f"{brl(r['perdas'])} de perdas{inv_txt} − {brl(r['despesas'])} de despesas. "
                         f"_Compras não entram: o produto só vira custo quando é usado._")
                if abs(inv) > 0.005:
                    texto += ("\n\n_A correção de inventário é o acerto feito quando você contou o estoque: é "
                              "diferença acumulada, não custo deste mês. Sem ela, o lucro seria "
                              f"{brl(lucro + inv)}._")
                outro = res.get("caixa")
                rotulo_outro = "Sem considerar o estoque"
            else:
                cx = r["caixa"]
                parc = ""
                if cx["entradas"]["parcelas recebidas"] or cx["saidas"]["parcelas pagas"]:
                    parc = (f" (inclui {brl(cx['entradas']['parcelas recebidas'])} de parcelas recebidas e "
                            f"{brl(cx['saidas']['parcelas pagas'])} de parcelas pagas)")
                texto = (f"{titulo}, sem considerar o estoque (só o dinheiro).\n\n"
                         f"Entrou {brl(r['entrou'])} − saiu {brl(r['saiu'])} (compras de produtos e despesas){parc}.")
                outro = res.get("lucro_com_estoque")
                rotulo_outro = "Considerando o estoque"
            if outro is not None and abs(outro - lucro) > 0.005:
                texto += (f"\n\n_{rotulo_outro}: "
                          f"{'prejuízo de ' + brl(-outro) if outro < 0 else brl(outro)}._")
            if lucro < -0.005:
                texto += "\n\n" + por_que_negativo(r)
            return texto, None
        if m == "resultado":
            visao = "considerando o estoque" if r["com_estoque"] else "sem considerar o estoque"
            linhas = [f"**Resultado{em.replace('**', '')}**, {visao}:", "", "**Entradas**"]
            linhas += [f"- {n}: {brl(v)}" for n, v in r["entradas"]]
            linhas += ["", "**Saídas**"] + [f"- {n}: {brl(v)}" for n, v in r["saidas"]]
            lucro = r["lucro"]
            linhas += ["", f"**{'Prejuízo' if lucro < -0.005 else 'Lucro'}: {brl(abs(lucro))}** "
                           f"({brl(r['total_entradas'])} de entradas − {brl(r['total_saidas'])} de saídas)"]
            if lucro < -0.005 and r["saidas"]:
                maior = max(r["saidas"], key=lambda x: x[1])
                linhas.append(f"\n💡 **Por que negativo:** as saídas passaram das entradas; a maior foi "
                              f"{maior[0].lower()} ({brl(maior[1])}).")
            if r["com_estoque"]:
                linhas.append("\n_Produtos entram como custo quando são usados, não quando são comprados._")
            outro = r["lucro_outra_visao"]
            if abs(outro - lucro) > 0.005:
                linhas.append(f"\n_{'Sem considerar' if r['com_estoque'] else 'Considerando'} o estoque, o "
                              f"{'prejuízo seria de ' + brl(-outro) if outro < 0 else 'lucro seria ' + brl(outro)}._")
            return "\n".join(linhas), None
        if m == "mais_vendido":
            if not r:
                return f"Nenhum atendimento{em}.", None
            prim = _empate(r, "atendimentos")
            tabela = [{"Procedimento": x["procedimento"], "Atendimentos": x["atendimentos"], "Faturamento": brl(x["receita"])}
                      for x in r]
            emp = " (empate)" if len(prim) > 1 else ""
            return (f"O {'menos' if menos else 'mais'} vendido{em} foi **{_nomes(prim, 'procedimento')}**{emp}, com "
                    f"**{prim[0]['atendimentos']} atendimentos**."), tabela
        if m == "custo_procedimento":
            x = r[0]
            tabela = [{"Procedimento": p["procedimento"], "Custo médio em produtos": brl(p["custo_medio"])} for p in r]
            return (f"O procedimento com {'menor' if menos else 'maior'} custo é **{x['procedimento']}**: "
                    f"em média **{brl(x['custo_medio'])}** "
                    f"em produtos por atendimento pago."), tabela
        if m == "preco_procedimento":
            x = r[0]
            cobrado = (f" Na prática você cobrou em média **{brl(x['preco_medio'])}** "
                       f"(de {brl(x['minimo'])} a {brl(x['maximo'])}).") if x["preco_medio"] else ""
            tabela = [{"Procedimento": p["procedimento"], "Preço de tabela": brl(p["preco_tabela"]),
                       "Média cobrada": brl(p["preco_medio"]) if p["preco_medio"] else "-"} for p in r]
            return (f"O de {'menor' if menos else 'maior'} valor é **{x['procedimento']}**: "
                    f"preço de tabela **{brl(x['preco_tabela'])}**."
                    f"{cobrado}"), tabela
        if m == "prejuizo":
            procs, ats = r["procedimentos"], r["atendimentos"]
            if procs:
                texto = f"Sim{em}: " + ", ".join(f"**{p['procedimento']}** ({brl(p['lucro'])})" for p in procs) + "."
            else:
                texto = f"**Nenhum procedimento deu prejuízo**{em}."
            for i, a in enumerate(ats):
                tipo = "gratuitos" if a["tipo"] == "gratuito" else "cobrados abaixo do custo"
                if a["vezes"] == 1:
                    tipo = "gratuito" if a["tipo"] == "gratuito" else "cobrado abaixo do custo"
                texto += (f" {'Mas' if i == 0 and not procs else 'E'} {'os ' if a['vezes'] > 1 else 'o '}"
                          f"{a['vezes']} atendimento{'s' if a['vezes'] > 1 else ''} {tipo} de {a['procedimento']} "
                          f"{'deram' if a['vezes'] > 1 else 'deu'} **{brl(a['prejuizo'])}** de prejuízo em produtos.")
            return texto, None

    if it == "consulta_simulacao" and r.get("restante"):
        falta_com = max(r["meta"] - r["lucro_ja"], 0)
        linhas = [f"**Para fechar o mês com {brl(r['meta'])} de lucro** (faltam {r['dias_restantes']} dias):", "",
                  f"Até hoje você lucrou **{brl(r['lucro_ja'])}** considerando o estoque "
                  f"({brl(r['caixa_ja'])} sem considerar)."]
        if falta_com <= 0:
            linhas.append("\n🎉 **A meta já foi batida** (considerando o estoque).")
        elif r["venda_com_estoque"]:
            linhas.append(f"- **Considerando o estoque:** ainda precisa vender **{brl(r['venda_com_estoque'])}**, "
                          f"cerca de {r['atendimentos_com']:.0f} atendimentos no ticket médio de {brl(r['ticket'])}.")
        if r["caixa_ja"] < r["meta"]:
            linhas.append(f"- **Sem considerar o estoque:** ainda precisa vender **{brl(r['venda_sem_estoque'])}**, "
                          f"cerca de {r['atendimentos_sem']:.0f} atendimentos.")
        else:
            linhas.append("- **Sem considerar o estoque:** a meta **já foi batida** (entrou mais dinheiro do que saiu).")
        if r["despesas_faltam"]:
            linhas.append(f"\n_Conta com mais {brl(r['despesas_faltam'])} de despesas até o fim do mês (pela média)._")
        linhas.append("_É uma estimativa: não grava nada no sistema._")
        return "\n".join(linhas), None

    if it == "consulta_simulacao" and "meta" in r:
        linhas = [f"**Para lucrar {brl(r['meta'])} num mês** (com despesas de {brl(r['despesas'])}"
                  f"{' e ' + brl(r['compras']) + ' de compras' if r['compras'] else ''}):", ""]
        if r["venda_com_estoque"]:
            linhas.append(f"- **Considerando o estoque:** vender **{brl(r['venda_com_estoque'])}**, cerca de "
                          f"{r['atendimentos_com']:.0f} atendimentos no seu ticket médio de {brl(r['ticket'])} "
                          f"(de cada R$ 100 vendidos, R$ {100 * r['proporcao_custo']:.0f} vão em produto).")
        linhas.append(f"- **Sem considerar o estoque** (só o dinheiro): vender **{brl(r['venda_sem_estoque'])}**, "
                      f"cerca de {r['atendimentos_sem']:.0f} atendimentos.")
        linhas.append(f"\nPara comparar: nos últimos 3 meses você faturou em média {brl(r['faturamento_medio'])} por mês.")
        linhas.append("\n_É uma estimativa pela média dos últimos 3 meses: não grava nada no sistema._")
        return "\n".join(linhas), None

    if it == "consulta_simulacao":
        base_desp = "as despesas que você informou" if r.get("despesas_informadas") else \
            "a média das despesas dos últimos 3 meses"
        linhas = [f"**Simulação de um mês** (preços de tabela, custo de hoje dos produtos e {base_desp}):", ""]
        itens = ", ".join(f"{_q(x['quantidade'])} × {x['procedimento']}{' (do combo, já pago)' if x.get('combo') else ''}"
                          for x in r["itens"])
        receita = f"- Receita: {brl(r['receita'])}" + (f" ({itens}" if itens else "")
        if r["venda_sem_detalhe"]:
            receita += (" + " if itens else " (") + f"{brl(r['venda_sem_detalhe'])} de outras vendas"
        linhas.append(receita + (")" if itens or r["venda_sem_detalhe"] else ""))
        linhas.append(f"- Produtos usados: − {brl(r['custo_produtos'])}")
        linhas.append(f"- {'Despesas do mês' if r.get('despesas_informadas') else 'Despesas de um mês normal'}: "
                      f"− {brl(r['despesas_fixas'])}")
        if r["despesas_extras"]:
            linhas.append(f"- Despesas extras: − {brl(r['despesas_extras'])}")
        lucro = r["lucro_com_estoque"]
        linhas += ["", f"**{'Prejuízo' if lucro < 0 else 'Lucro'} considerando o estoque: {brl(abs(lucro))}**"]
        cx = r["caixa"]
        compras = f", com {brl(r['compras'])} de compras" if r["compras"] else ""
        linhas.append(f"Sem considerar o estoque (só o dinheiro{compras}): "
                      f"{'faltariam ' + brl(-cx) if cx < 0 else 'sobrariam ' + brl(cx)}.")
        if r["falta_estoque"]:
            linhas.append("\n⚠️ O estoque de hoje não dá para: " + "; ".join(r["falta_estoque"]) + ".")
        linhas.append("\n_É uma estimativa: não grava nada no sistema._")
        return "\n".join(linhas), None

    if it == "consulta_clientes" and m == "sessoes":
        if not r:
            quem = f" de {acao['cliente'].title()}" if acao.get("cliente") else ""
            return f"Não há sessões de combo pendentes{quem}.", None
        tabela = [{"Cliente": x["cliente"], "Procedimento": x["procedimento"],
                   "Restam": f"{x['restam']} de {x['compradas']}", "Combo de": _data_br(x["data_combo"])} for x in r]
        clientes = sorted({x["cliente"] for x in r})
        return (f"**{sum(x['restam'] for x in r)} sessões** de combo ainda por fazer, de {len(clientes)} "
                f"cliente{'s' if len(clientes) > 1 else ''}."), tabela

    if it == "consulta_clientes":
        if m == "inativos":
            if not r:
                return f"Nenhuma cliente está há mais de {res['dias']} dias sem vir.", None
            tabela = [{"Cliente": x["cliente"], "Dias sem vir": x["dias_sem_vir"], "Última visita": _data_br(x["ultima"]),
                       "Costuma voltar a cada": f"{x['intervalo_tipico']:.0f} dias" if x["intervalo_tipico"] else "só 1 visita",
                       "Atraso": f"{x['atraso']:.1f}×".replace(".", ",") if x["atraso"] else "-"} for x in r]
            return (f"**{len(r)} clientes** estão há mais de {res['dias']} dias sem vir. "
                    f"Repare na coluna Atraso: 1× é o ritmo normal da cliente; quanto maior, mais preocupante."), tabela
        chave = {"lucro": "lucro", "visitas": "atendimentos", "valor": "receita"}[m]
        menos = normalizar(acao.get("ordem")) == "menos"
        prim = _empate(r, chave)
        fmt = (lambda v: f"{v} atendimento{'s' if v != 1 else ''}") if m == "visitas" else brl
        verbo = {"lucro": ("deu lucro", "deram lucro"), "visitas": ("veio", "vieram"),
                 "valor": ("gastou", "gastaram")}[m][len(_empate(r, chave)) > 1]
        frase = f"{'menos' if menos else 'mais'} {verbo}"
        if acao.get("tipo_venda"):
            frase += " com serviços" if acao["tipo_venda"] == "servicos" else " com produtos"
        # "quais clientes vieram esse mês?": a lista inteira; nos rankings, as 5 primeiras bastam
        limite = 60 if m == "visitas" and res.get("periodo") != "todo o histórico" else 5
        tabela = [{"Cliente": x["cliente"], "Atendimentos": x["atendimentos"], "Gastou": brl(x["receita"]),
                   "Lucro": brl(x["lucro"])} for x in r[:limite]]
        emp = " (empate)" if len(prim) > 1 else ""
        quem = "As clientes" if len(prim) > 1 else "A cliente"
        texto = f"{quem} que {frase}{em}: **{_nomes(prim, 'cliente')}**{emp}, com **{fmt(prim[0][chave])}**."
        if limite > 5:
            texto = (f"**{len(r)} clientes** vieram{em}, somando {sum(x['atendimentos'] for x in r)} atendimentos. "
                     + texto)
        if any(x["receita"] == 0 and x["atendimentos"] for x in r[:limite]):
            texto += ("\n\n_Clientes com R$ 0,00 fizeram sessões de combo pago antes (ou retoque gratuito): "
                      "o produto usado conta, mas o dinheiro entrou no dia do combo._")
        return texto, tabela

    return str(r), None


ROTULOS = {"faturamento": "Faturamento", "atendimentos": "Atendimentos", "saldo": "Saldo de caixa",
           "saldo_com_estoque": "Saldo com estoque", "gastos": "Gastos", "ticket_medio": "Ticket médio",
           "maior_despesa": "Maior despesa", "quantidade": "Estoque", "valor_parado": "Valor em estoque",
           "rendimento": "Quantos ainda dá para fazer", "acabando": "Produto mais perto de acabar",
           "mais_caro": "Item mais caro do estoque", "ranking": "Lucro por procedimento",
           "mais_vendido": "Procedimento mais vendido", "custo_procedimento": "Custo por procedimento",
           "preco_procedimento": "Preço por procedimento", "prejuizo": "Prejuízo",
           "inativos": "Clientes sem voltar", "visitas": "Clientes por visitas", "valor": "Clientes por valor gasto",
           "resultado": "Resultado detalhado", "perdas": "Perdas de produto", "produtos_usados": "Produtos usados",
           "ativo": "Ativo (o que o estúdio tem)", "vendas_produtos": "Vendas de produtos",
           "a_receber": "Parcelas a receber", "a_pagar": "Parcelas a pagar", "lista_vendas": "Lista de vendas",
           "lista_compras": "Lista de compras", "lista_despesas": "Lista de despesas", "lista_perdas": "Lista de perdas",
           "sessoes": "Sessões de combo pendentes", "simulacao": "Simulação de um mês",
           "lista_combos": "Combos vendidos", "taxas": "Taxas da maquininha", "fluxo_caixa": "Caixa previsto",
           "resumo_dia": "Resumo do dia", "resumo_semana": "Resumo da semana", "faltas": "Clientes que mais faltam"}


def _nome_resolvido(motor, tipo, termo):
    ids = motor.candidatos(tipo, termo)
    if len(ids) == 1:
        tabela = "procedimentos" if tipo == "procedimento" else "produtos"
        return motor._um(f"SELECT nome FROM {tabela} WHERE id = ?", ids[0])[0]
    return None


def entendido(motor, acao, res):
    """Diz em uma linha o que foi entendido da pergunta, para a dona conferir."""
    if acao["intent"] == "consulta_agenda":
        return f"🔎 Entendi: **Agenda** ({res.get('periodo')})" + (f" de **{acao['cliente']}**" if acao.get("cliente") else "")
    if acao["intent"] == "consulta_simulacao":
        return "🔎 Entendi: **Simulação de um mês** (uma estimativa, nada é gravado)"
    m = acao.get("metrica") or "quantidade"
    if m == "lucro":
        rotulo = ("Clientes por lucro" if acao["intent"] == "consulta_clientes"
                  else "Lucro" if acao.get("procedimento") else "Lucro do negócio")
    else:
        rotulo = ROTULOS.get(m, m)
    partes = [f"**{rotulo}**"]
    if m in ("faturamento", "atendimentos", "rendimento") or (m == "lucro" and acao.get("procedimento")):
        nome = _nome_resolvido(motor, "procedimento", acao["procedimento"]) if acao.get("procedimento") else None
        if nome:
            partes.append(f"de **{nome}**")
        elif m == "faturamento":
            partes.append("de **tudo o que vendeu** (procedimentos e produtos)")
        else:
            partes.append("de **todos os procedimentos**")
    if m in ("faturamento", "atendimentos") and acao.get("cliente"):
        partes.append(f"da cliente **{acao['cliente']}**")
    if m == "gastos":
        partes.append(f"com **{acao['descricao']}**" if acao.get("descricao") else "de **todos os tipos** (produtos e despesas)")
    if m == "quantidade":
        nome = _nome_resolvido(motor, "produto", acao["produto"]) if acao.get("produto") else None
        partes.append(f"de **{nome}**" if nome else "de **todos os produtos**")
    if m in ("lucro", "resultado", "ativo") and acao.get("estoque") in ("com", "sem") and not acao.get("procedimento"):
        partes.append("**considerando o estoque**" if acao["estoque"] == "com" else "**sem considerar o estoque**")
    if acao["intent"] == "consulta_lucratividade" and normalizar(acao.get("ordem")) == "menos":
        partes.append("(o **menos**)")
    if acao["intent"] == "consulta_financeiro" and acao.get("tipo_venda"):
        partes.append("(só **serviços**)" if acao["tipo_venda"] == "servicos" else "(só **produtos**)")
    if acao.get("produto") and acao["intent"] in ("consulta_financeiro", "consulta_estoque"):
        ids = motor.candidatos("produto", acao["produto"])
        partes.append(f"de **{motor.produto(ids[0])['nome'] if len(ids) == 1 else acao['produto']}**")
    if normalizar(acao.get("forma_pagamento")) in ("credito", "parcelado", "credito parcelado") and \
            acao.get("metrica", "").startswith("lista_"):
        partes.append("(só **no crédito**)")
    if acao.get("por_mes"):
        partes.append("(**média por mês**)")
    if acao.get("mes_a_mes"):
        partes.append("(**mês a mês**)")
    if acao["intent"] == "consulta_clientes" and acao.get("tipo_venda"):
        partes.append("(só **serviços**)" if acao["tipo_venda"] == "servicos" else "(só **produtos**)")
    if acao["intent"] == "consulta_clientes" and m not in ("inativos", "sessoes"):
        partes.append("(quem **menos**)" if normalizar(acao.get("ordem")) == "menos" else "(quem **mais**)")
    if m == "inativos":
        partes.append(f"há mais de **{res.get('dias')} dias**")
    if m == "ativo" and res.get("periodo") == "todo o histórico":
        partes.append("**hoje**")
    elif m in ("a_receber", "a_pagar") and res.get("periodo") == "todo o histórico":
        partes.append("**daqui para frente**")
    elif res.get("periodo") and "período: " + res["periodo"] in res["premissas"]:
        partes.append(_em(res["periodo"]).strip())
    return "🔎 Entendi: " + " ".join(partes)


# =====================================================================
# Tela: Chat
# =====================================================================

def _sem_formula(texto):
    """O Streamlit trata o texto entre dois '$' como fórmula matemática (ficava verde e
    embaralhado em 'R$ 10 ... R$ 20'). Escapar o '$' faz ele aparecer normal."""
    return texto.replace("$", "\\$") if texto else texto


def exportar_conversa(motor, observacao=""):
    """A conversa em Markdown: o que a dona escreveu, o que a IA entendeu (JSON) e o que o sistema
    respondeu. Serve para analisar erros e decidir se a correção vai no prompt, no motor ou na tela."""
    demo = S.get("banco", "").startswith("Demonstração")
    linhas = ["# Conversa exportada: Gestão do Estúdio", "",
              f"- Exportada em: {datetime.now():%d/%m/%Y %H:%M}",
              f"- Banco: {S.get('banco')}" + (f" (hoje = {motor.hoje():%d/%m/%Y})" if demo else ""),
              f"- Modelo da IA: {ia.MODELO}", ""]
    if observacao.strip():
        linhas += ["## O que deu errado (anotação)", "", observacao.strip(), ""]
    linhas += ["## Conversa", ""]
    for h in S.historico:
        if h["papel"] == "user":
            linhas += [f"**👤 Dona:** {h['texto']}", ""]
            if not h.get("ia"):
                linhas += ["_(resposta a uma pergunta do sistema ou botão: não passou pela IA)_", ""]
            else:
                info = h["ia"]
                extra = f" · contexto: `{info['contexto']}`" if info.get("contexto") else ""
                linhas += [f"<details><summary>IA entendeu ({info['origem']}, {info['tempo_s']} s){extra}</summary>", "",
                           "```json", json.dumps(info["acoes"], ensure_ascii=False, indent=1), "```", "</details>", ""]
        else:
            linhas += ["**🤖 Sistema:**", "", h["texto"], ""]
            if h.get("entendi"):
                linhas += [f"_🔎 Entendi: {h['entendi']}_", ""]
            if h.get("painel") is not None:
                linhas += ["_(botão 📊 Ver no painel)_", ""]
            if h.get("tabela"):
                tab = h["tabela"][:12]
                cols = list(tab[0].keys())
                linhas += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
                linhas += ["| " + " | ".join(str(x.get(c, "")) for c in cols) + " |" for x in tab]
                if len(h["tabela"]) > 12:
                    linhas.append(f"| … mais {len(h['tabela']) - 12} linhas |")
                linhas.append("")
            if h.get("legenda"):
                linhas += [f"_{h['legenda']}_", ""]
        linhas.append("---")
        linhas.append("")
    return "\n".join(linhas)


PERIODOS_PAINEL = ["Este mês", "Mês passado", "Últimos 3 meses", "Últimos 6 meses", "Últimos 12 meses", "Este ano",
                   "Tudo", "Escolher datas"]


def filtros_do_painel(acao):
    """Os filtros da pergunta, para o painel abrir já filtrado."""
    return {k: acao.get(k) for k in ("periodo_texto", "cliente", "procedimento", "produto") if acao.get(k)}


def _periodo_painel(motor, escolha, datas):
    hoje = motor.hoje()
    if escolha == "Escolher datas" and datas and len(datas) == 2:
        return datas[0], datas[1]
    if escolha == "Mês passado":
        a = (hoje.replace(day=1) - timedelta(days=1)).replace(day=1)
        return a, hoje.replace(day=1) - timedelta(days=1)
    if escolha.startswith("Últimos"):
        n = int(escolha.split()[1])
        ano, mes = hoje.year, hoje.month - (n - 1)
        while mes < 1:
            ano, mes = ano - 1, mes + 12
        return date(ano, mes, 1), hoje
    if escolha == "Este ano":
        return date(hoje.year, 1, 1), hoje
    if escolha == "Tudo":
        primeiro = motor._um("SELECT MIN(data) FROM vendas")[0]
        return (date.fromisoformat(primeiro) if primeiro else hoje.replace(day=1)), hoje
    return hoje.replace(day=1), hoje


def _aplicar_preset(motor):
    """Veio do botão 'Ver no painel': ajusta os filtros antes de desenhar a página."""
    preset = S.pop("painel_preset", None)
    if preset is None:
        return
    S.pn_cliente, S.pn_proc, S.pn_prod = "Todas", "Todos", "Todos"
    if preset.get("periodo_texto"):
        ini, fim, _ = resolver_periodo(preset["periodo_texto"], motor.hoje())
        if ini:
            S.pn_periodo, S.pn_datas = "Escolher datas", (ini, min(fim, motor.hoje()))
        else:
            S.pn_periodo = "Tudo"
    else:
        S.pn_periodo = "Tudo"
    for chave, campo, tipo in (("pn_cliente", "cliente", None), ("pn_proc", "procedimento", "procedimento"),
                               ("pn_prod", "produto", "produto")):
        termo = preset.get(campo)
        if not termo:
            continue
        if tipo:
            ids = motor.candidatos(tipo, termo)
            if len(ids) == 1:
                S[chave] = (motor.procedimento(ids[0]) if tipo == "procedimento" else motor.produto(ids[0]))["nome"]
        else:
            n = normalizar(termo)
            nomes = [r["nome"] for r in motor._todos("SELECT nome, nome_norm FROM clientes")
                     if r["nome_norm"] == n or r["nome_norm"].startswith(n + " ")]
            if len(nomes) == 1:
                S[chave] = nomes[0]


def tela_painel(motor):
    """Painel com filtros (período, cliente, procedimento, produto) e gráficos de barras."""
    st.title("📊 Painel")
    _aplicar_preset(motor)
    clientes = ["Todas"] + [r["nome"] for r in motor._todos("SELECT nome FROM clientes ORDER BY nome")]
    procs = ["Todos"] + [r["nome"] for r in motor._todos("SELECT nome FROM procedimentos ORDER BY nome")]
    prods = ["Todos"] + [r["nome"] for r in motor._todos("SELECT nome FROM produtos ORDER BY nome")]
    c1, c2, c3, c4 = st.columns(4)
    escolha = c1.selectbox("Período", PERIODOS_PAINEL, key="pn_periodo")
    cli = c2.selectbox("Cliente", clientes, key="pn_cliente")
    proc = c3.selectbox("Procedimento", procs, key="pn_proc")
    prod = c4.selectbox("Produto", prods, key="pn_prod")
    datas = None
    if escolha == "Escolher datas":
        datas = st.date_input("De / até", value=S.get("pn_datas") or (motor.hoje().replace(day=1), motor.hoje()),
                              format="DD/MM/YYYY", key="pn_datas")
    ini, fim = _periodo_painel(motor, escolha, datas)
    idc = motor._um("SELECT id FROM clientes WHERE nome = ?", cli)[0] if cli != "Todas" else None
    idp = motor._um("SELECT id FROM procedimentos WHERE nome = ?", proc)[0] if proc != "Todos" else None
    idr = motor._um("SELECT id FROM produtos WHERE nome = ?", prod)[0] if prod != "Todos" else None
    p = motor.painel(ini, fim, idc, idp, idr)
    dias = (fim - ini).days + 1
    ant = motor.painel(ini - timedelta(days=dias), ini - timedelta(days=1), idc, idp, idr)
    st.caption(f"De {ini:%d/%m/%Y} a {fim:%d/%m/%Y}. Comparado com os {dias} dias anteriores.")
    if p["filtro"]:
        st.info("Com filtro, as despesas do estúdio (aluguel, luz...) não entram: o **lucro** mostrado é a margem "
                "(o que entrou − o custo dos produtos).")

    def delta(a, b):
        return None if not b else f"{(a - b) / abs(b):+.0%}".replace(".", ",")

    k = st.columns(3) + st.columns(3)          # 3 por linha: com 6 lado a lado, os valores ficavam cortados
    k[0].metric("Faturamento", brl(p["faturamento"]), delta(p["faturamento"], ant["faturamento"]))
    k[1].metric("Lucro" if not p["filtro"] else "Margem", brl(p["lucro"]), delta(p["lucro"], ant["lucro"]))
    k[2].metric("Custo dos produtos", brl(p["custo"]), delta(p["custo"], ant["custo"]), delta_color="inverse")
    k[3].metric("Despesas", brl(p["despesas"]) if not p["filtro"] else "—",
                delta(p["despesas"], ant["despesas"]) if not p["filtro"] else None, delta_color="inverse")
    k[4].metric("Atendimentos", f"{p['atendimentos']}", delta(p["atendimentos"], ant["atendimentos"]))
    k[5].metric("Ticket médio", brl(p["ticket"]), delta(p["ticket"], ant["ticket"]))

    def barras(titulo, pares, formato="brl"):
        pares = [(a, b) for a, b in pares if b is not None]
        if len(pares) < 1 or not any(abs(b) > 0.005 for _, b in pares):
            st.caption(f"{titulo}: sem dados no período.")
            return
        desenhar_grafico({"titulo": titulo, "rotulos": [str(a) for a, _ in pares], "valores": [float(b) for _, b in pares],
                          "formato": formato})

    g1, g2 = st.columns(2)
    with g1:
        barras("Faturamento por mês", [(x["mes"], x["faturamento"]) for x in p["meses"]])
    with g2:
        barras("Lucro por mês" if not p["filtro"] else "Margem por mês", [(x["mes"], x["lucro"]) for x in p["meses"]])
    g1, g2 = st.columns(2)
    with g1:
        barras("Custo dos produtos por mês", [(x["mes"], x["custo"]) for x in p["meses"]])
    with g2:
        if not p["filtro"]:
            barras("Despesas por mês", [(x["mes"], x["despesas"]) for x in p["meses"]])
        else:
            barras("Produtos que mais custaram", [(x["nome"], x["custo"]) for x in p["por_produto"]])
    if not idp and p["por_procedimento"]:
        g1, g2 = st.columns(2)
        with g1:
            barras("Faturamento por procedimento", [(x["nome"], x["faturamento"]) for x in p["por_procedimento"]])
        with g2:
            barras("Margem por procedimento (faturamento − produtos)", [(x["nome"], x["lucro"]) for x in p["por_procedimento"]])
    g1, g2 = st.columns(2)
    with g1:
        if not idc:
            barras("Clientes que mais gastaram", [(x["nome"], x["valor"]) for x in p["por_cliente"]])
    with g2:
        if not p["filtro"]:
            barras("Produtos que mais custaram", [(x["nome"], x["custo"]) for x in p["por_produto"]])
    if not p["filtro"]:
        fl = motor.fluxo_previsto(3)
        barras("Caixa previsto no fim de cada mês (estimativa)", [(x["mes"], x["saldo"]) for x in fl["linhas"]])


def aplicar_tema(nome):
    """Cores do app (fundo, menu, caixas, texto e botões), com contraste conferido (aplicativo/temas.py)."""
    S.tema_cores = temas.TEMAS.get(nome)
    estilo = temas.css(nome)
    if estilo:
        st.markdown(estilo, unsafe_allow_html=True)


def _avatar(motor, nome, padrao):
    """Foto da dona / logomarca do estúdio (se houver). Para o chatbot, sem logomarca do estúdio vale a logo do
    sistema (a imagem da pasta logo/); sem nenhuma das duas, um emoji."""
    if nome == "logo":                       # o chatbot: só a logo do sistema (pasta logo/)
        logo = _logo_do_sistema()
        dados = logo.read_bytes() if logo else None
    else:
        dados = motor.imagem(nome)
    if not dados:
        return padrao
    try:
        from PIL import Image
        import io
        return Image.open(io.BytesIO(dados))
    except Exception:
        return padrao


def saudacao(motor):
    h = datetime.now().hour
    nome = motor.preferencia("nome")
    return ("Bom dia" if h < 12 else "Boa tarde" if h < 18 else "Boa noite") + (f", {nome}" if nome else "")


def aba_perfil(motor):
    """Nome, estabelecimento, foto, logomarca, cores e preferências do chat."""
    st.subheader("Perfil")
    with st.form("form_perfil"):
        c1, c2 = st.columns(2)
        nome = c1.text_input("Seu nome", value=motor.preferencia("nome", ""), placeholder="Ex.: Ana")
        estudio = c2.text_input("Nome do estabelecimento", value=motor.preferencia("estabelecimento", ""),
                                placeholder="Ex.: Studio Bella Pele")
        tema = st.selectbox("Cores do sistema", list(temas.TEMAS),
                            index=list(temas.TEMAS).index(motor.preferencia("tema", "Claro"))
                            if motor.preferencia("tema", "Claro") in temas.TEMAS else 0)
        if st.form_submit_button("Salvar perfil", type="primary"):
            motor.definir_preferencia("nome", nome.strip())
            motor.definir_preferencia("estabelecimento", estudio.strip())
            motor.definir_preferencia("tema", tema)
            st.toast("Perfil salvo.")
            st.rerun()
    c1, c2 = st.columns(2)
    for col, chave, titulo, ajuda in ((c1, "foto", "Foto de perfil", "Aparece no menu e nas suas mensagens do chat"),):
        with col:
            st.markdown(f"**{titulo}**")
            atual = motor.imagem(chave)
            if atual:
                st.image(atual, width=96)
            arquivo = st.file_uploader(ajuda, type=["png", "jpg", "jpeg", "webp"], key=f"up_{chave}")
            if arquivo is not None and st.button("Usar esta imagem", key=f"salvar_{chave}", type="primary"):
                try:
                    motor.salvar_imagem(chave, arquivo.getvalue(), arquivo.type)
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))
            if atual and st.button("Remover", key=f"remover_{chave}"):
                motor.apagar_imagem(chave)
                st.rerun()
    st.subheader("Chat")
    resumo = st.toggle("Resumo do dia ao abrir o chat", value=motor.preferencia("mostrar_resumo", "1") == "1",
                       help="Uma vez por dia: o que entra e sai hoje, o que vai acabar e as clientes atrasadas. "
                            "Às segundas, também o resumo da semana.")
    if resumo != (motor.preferencia("mostrar_resumo", "1") == "1"):
        motor.definir_preferencia("mostrar_resumo", int(resumo))
        st.toast("Preferências salvas.")


def aba_suporte(motor):
    st.subheader("Exportar a conversa")
    st.caption("Baixa a conversa com o que a IA entendeu em cada mensagem, para análise de erros.")
    obs = st.text_area("O que deu errado? (opcional)", key="obs_exportar",
                       placeholder="Ex.: perguntei o lucro de agosto e veio o de setembro")
    st.download_button("⬇️ Baixar conversa", exportar_conversa(motor, obs).encode("utf-8"),
                       file_name=f"conversa_{datetime.now():%Y-%m-%d_%H%M}.md", mime="text/markdown",
                       disabled=len(S.historico) <= 1)
    st.caption(f"Modelo de IA: OpenAI · {ia.MODELO}")


# estado da embalagem aberta, em três faixas (o que a dona consegue ver na prateleira)
ESTADOS_ABERTA = ["Quase cheia", "Metade", "Quase acabando", "Não tem aberta"]
FRACAO_ESTADO = {"Quase cheia": 0.9, "Metade": 0.5, "Quase acabando": 0.1, "Não tem aberta": 0.0}


def estado_da_aberta(motor, prod):
    """O estado que o sistema estima para a embalagem aberta: 70% ou mais = quase cheia; 30% a 70% = metade;
    menos de 30% = quase acabando."""
    pote = motor.pote_aberto(prod["id"])
    if not pote or pote["capacidade"] <= 0:
        return "Não tem aberta"
    resto = max(pote["capacidade"] - pote["consumo_estimado"], 0) / pote["capacidade"]
    if resto <= 0:
        return "Não tem aberta"
    return "Quase cheia" if resto >= 0.7 else "Metade" if resto >= 0.3 else "Quase acabando"


def situacao_estoque(motor):
    """Produto -> '🔴 acaba em ~5 dias' / '🟡 ~12 dias' / '🟢 ~2 meses' / '⚪ sem uso recente'."""
    dias = {x["produto"]: x["dias"] for x in motor.consultar({"intent": "consulta_estoque", "metrica": "acabando"})["resultado"]}
    res = {}
    for p in motor._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1"):
        d = dias.get(p["nome"])
        if motor.estoque_base(p) <= 0:
            res[p["nome"]] = "🔴 zerado"
        elif d is None:
            res[p["nome"]] = "⚪ sem uso recente"
        else:
            prazo = (f"~{d} dia{'s' if d != 1 else ''}" if d < 60 else f"~{round(d / 30)} meses" if d < 365
                     else "mais de 1 ano")
            res[p["nome"]] = ("🔴 " if d <= 7 else "🟡 " if d <= 14 else "🟢 ") + f"dura {prazo}"
    return res


def tela_inventario(motor):
    """Estoque: a contagem (o que tem na prateleira) e o histórico das embalagens que acabaram."""
    st.title("📦 Estoque")
    contagem, historico = st.tabs(["Contagem", "Histórico das embalagens"])
    with historico:
        aba_historico_embalagens(motor)
    with contagem:
        _contagem_do_estoque(motor)


def _contagem_do_estoque(motor):
    """Contagem do estoque: para cada produto, quantas embalagens fechadas e como está a aberta."""
    st.caption("A tabela mostra o que o sistema estima. Confira na prateleira e mude só o que estiver diferente: "
               "quantas embalagens **fechadas** e como está a **aberta** (quase cheia, metade, quase acabando). "
               "Depois, clique em **Salvar contagem**. A diferença entra como *correção de inventário*.")
    produtos = motor._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
    if not produtos:
        st.info("Ainda não há produtos cadastrados. Cadastre em 🗂️ Cadastro.")
        return
    sit = situacao_estoque(motor)
    ordem = {"🔴": 0, "🟡": 1, "🟢": 2, "⚪": 3}
    produtos = sorted(produtos, key=lambda p: (ordem.get(sit[p["nome"]][:1], 9), p["nome"]))
    linhas = []
    for p in produtos:
        avulso = p["controle"] == "unidade"
        linhas.append({"Produto": p["nome"], "Situação": sit[p["nome"]],
                       "Fechadas": int(p["embalagens_fechadas"]) if not avulso else int(round(p["quantidade_em_estoque"])),
                       "Aberta": estado_da_aberta(motor, p) if not avulso else "—",
                       "Total hoje": f"~{_q(round(motor.estoque_base(p)))} {p['unidade']}"})
    editado = st.data_editor(
        linhas, hide_index=True, width="stretch", height=38 * (len(linhas) + 1) + 4,
        key=f"inventario_{S.get('inv_versao', 0)}",
        column_config={
            "Produto": st.column_config.TextColumn(disabled=True, width="medium"),
            "Situação": st.column_config.TextColumn(disabled=True, width="medium"),
            "Fechadas": st.column_config.NumberColumn(min_value=0, step=1, width="medium",
                                                      help="Embalagens fechadas na prateleira (itens avulsos: quantas unidades)"),
            "Aberta": st.column_config.SelectboxColumn(options=ESTADOS_ABERTA + ["—"], width="medium",
                                                       help="Quase cheia (80% ou mais) · Metade (40% a 60%) · "
                                                            "Quase acabando (20% ou menos) · Não tem aberta"),
            "Total hoje": st.column_config.TextColumn(disabled=True, width="medium")})
    itens = []
    for p, e, orig in zip(produtos, editado, linhas):
        item = {"produto_id": p["id"]}
        if p["controle"] == "unidade":
            if e.get("Fechadas") is not None and e["Fechadas"] != orig["Fechadas"]:
                item["quantidade"] = e["Fechadas"]
        else:
            if e.get("Fechadas") is not None and e["Fechadas"] != orig["Fechadas"]:
                item["fechadas"] = e["Fechadas"]
            if e.get("Aberta") not in (None, "—") and e["Aberta"] != orig["Aberta"]:     # só se ela mudou o estado
                item["aberto"] = e["Aberta"]
        itens.append(item)
    previa = motor.previa_inventario(itens)
    if previa["linhas"]:
        st.markdown("**O que vai mudar**")
        st.dataframe([{"Produto": x["produto"], "Antes": f"{_q(round(x['antes'], 1))} {x['unidade']}",
                       "Depois": f"{_q(round(x['depois'], 1))} {x['unidade']}",
                       "Diferença": f"{'+' if x['diferenca'] > 0 else ''}{_q(round(x['diferenca'], 1))} {x['unidade']}",
                       "Valor": brl(x["valor"])} for x in previa["linhas"]], hide_index=True, width="stretch")
        total = previa["valor_total"]
        st.markdown(f"Diferença total: **{brl(total)}** "
                    f"({'tinha menos do que o sistema registrava' if total < 0 else 'tinha mais do que o sistema registrava'}).")
    if st.button("💾 Salvar contagem", type="primary", disabled=not previa["linhas"]):
        r = motor.aplicar_inventario(itens)
        S.inv_versao = S.get("inv_versao", 0) + 1
        responder(f"📋 Estoque atualizado: {len(r['linhas'])} produto(s) corrigido(s), diferença de {brl(r['valor_total'])} "
                  f"(entra como correção de inventário).")
        st.toast("Contagem salva.")
        st.rerun()
    if not previa["linhas"]:
        st.caption("Nada mudou ainda: o botão libera quando você alterar algum produto.")


def _valor_curto(v, formato):
    """Rótulo em cima da barra: 'R$ 6,4 mil', '12', '35 dias'."""
    if formato == "n":
        return f"{v:.0f}"
    if formato == "dias":
        return f"{v:.0f} dias"
    if abs(v) >= 1000:
        return f"R$ {v / 1000:.1f} mil".replace(".", ",")
    return brl(v)


def dados_grafico(acao, res):
    """Os dados de um gráfico de barras para a resposta, se ela couber num gráfico (senão, None)."""
    r, m, it = res.get("resultado"), acao.get("metrica"), acao.get("intent")
    pares, formato = [], "brl"
    if m == "fluxo_caixa" and isinstance(r, dict):
        pares = [(x["mes"], x["saldo"]) for x in r["linhas"]]
    elif res.get("serie"):
        pares = [(x["mes"], x["valor"]) for x in r["meses"]]
        formato = "n" if m == "atendimentos" else "brl"
    elif it == "consulta_lucratividade" and isinstance(r, list) and r:
        campo = {"mais_vendido": "atendimentos", "ranking": "lucro", "custo_procedimento": "custo_medio",
                 "preco_procedimento": "preco_medio"}.get(m)
        if campo:
            pares = [(x["procedimento"], x[campo]) for x in r]
            formato = "n" if campo == "atendimentos" else "brl"
    elif it == "consulta_clientes" and m in ("lucro", "valor", "visitas") and isinstance(r, list):
        campo = {"lucro": "lucro", "valor": "receita", "visitas": "atendimentos"}[m]
        pares = [(x["cliente"], x[campo]) for x in r[:10]]
        formato = "n" if m == "visitas" else "brl"
    elif it == "consulta_financeiro" and m == "maior_despesa" and isinstance(r, list):
        pares = [(x["descricao"].capitalize(), x["total"]) for x in r[:10]]
    elif it == "consulta_financeiro" and m in ("vendas_produtos", "perdas", "produtos_usados") and isinstance(r, dict):
        pares = [(x["produto"], x["valor"]) for x in r.get("produtos", [])[:10]]
    elif it == "consulta_financeiro" and m in ("a_receber", "a_pagar") and isinstance(r, dict):
        por_mes = {}
        for x in r.get("parcelas", []):
            chave = x["data"][:7]
            por_mes[chave] = por_mes.get(chave, 0) + x["valor"]
        meses = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
        pares = [(f"{meses[int(k[5:]) - 1]}/{k[2:4]}", v) for k, v in sorted(por_mes.items())]
    elif it == "consulta_financeiro" and m == "taxas" and isinstance(r, dict):
        pares = [(x["forma"], x["total"]) for x in r.get("por_forma", [])]
    elif it == "consulta_estoque" and m == "acabando" and isinstance(r, list):
        pares = [(x["produto"], x["dias"]) for x in r if x["dias"] is not None][:10]
        formato = "dias"
    elif it == "consulta_estoque" and m == "rendimento" and isinstance(r, dict) and len(r) > 1:
        pares = list(r.items())
        formato = "n"
    if len(pares) < 2:
        return None
    return {"titulo": ROTULOS.get(m, m or ""), "rotulos": [str(a) for a, _ in pares],
            "valores": [float(b) for _, b in pares], "formato": formato}


def desenhar_grafico(g):
    """Gráfico de barras verticais, na ordem dos dados, com o valor em cima de cada barra."""
    import altair as alt
    import pandas as pd
    df = pd.DataFrame({"x": g["rotulos"], "y": g["valores"],
                       "rotulo": [_valor_curto(v, g["formato"]) for v in g["valores"]]})
    c = S.get("tema_cores") or {}
    texto, destaque = c.get("texto", "#31333f"), c.get("destaque", "#e4577f")
    eixo_x = alt.X("x:N", sort=None, title=None, axis=alt.Axis(labelAngle=-35, labelLimit=140))
    barras = alt.Chart(df).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, color=destaque).encode(
        x=eixo_x, y=alt.Y("y:Q", title=None), tooltip=[alt.Tooltip("x:N", title=""), alt.Tooltip("rotulo:N", title="")])
    textos = alt.Chart(df).mark_text(dy=-7, fontSize=11, color=texto).encode(x=eixo_x, y="y:Q", text="rotulo:N")
    grafico = (barras + textos).properties(height=380, title=g["titulo"]).configure(background="transparent") \
        .configure_axis(labelColor=texto, titleColor=texto, gridColor=c.get("borda", "#e6e6e6"),
                        domainColor=c.get("borda", "#cccccc")) \
        .configure_title(color=texto).configure_view(stroke=None)
    st.altair_chart(grafico, width="stretch")


def texto_resumo_dia(itens):
    if not itens:
        return "Hoje está tudo tranquilo: nenhuma parcela, conta ou produto acabando para avisar."
    icone = {"agenda": "📅", "hoje": "✅", "ontem": "📈", "parcelas_entrada": "💳", "parcelas_saida": "💸", "fixas": "📅", "estoque": "📦",
             "clientes": "💬", "sessoes": "🗓️"}
    return f"**{S.get('saudacao', 'Bom dia')}! Resumo de hoje:**\n\n" + \
        "\n".join(f"- {icone.get(x['tipo'], '•')} {x['texto']}" for x in itens)


def texto_resumo_semana(r):
    a, b = r["atual"], r["anterior"]

    def var(x, y):
        if not y:
            return ""
        if abs(x - y) < 0.005:
            return " (igual à semana anterior)"
        d = (x - y) / abs(y)
        return f" ({'+' if d >= 0 else ''}{d:.0%} em relação à semana anterior)".replace(".", ",")

    linhas = []
    e = r.get("em_andamento")
    if e:                                         # pergunta no meio da semana: a atual até agora, e depois a passada
        linhas += [f"**Esta semana até agora** ({e['inicio']:%d/%m} a {e['fim']:%d/%m}): **{brl(e['faturamento'])}** em "
                   f"{e['atendimentos']} atendimento{'s' if e['atendimentos'] != 1 else ''}.", ""]
    linhas += [f"**Semana passada completa** ({r['inicio']:%d/%m} a {r['fim']:%d/%m}):" if e else
               f"**Resumo da semana** ({r['inicio']:%d/%m} a {r['fim']:%d/%m}):", "",
              f"- 💰 Faturamento: **{brl(a['faturamento'])}**{var(a['faturamento'], b['faturamento'])}",
              f"- 🧖 Atendimentos: **{a['atendimentos']}**{var(a['atendimentos'], b['atendimentos'])}",
              f"- 📊 Lucro considerando o estoque: **{brl(a['lucro'])}**"]
    if r["procedimento"]:
        linhas.append(f"- ⭐ Mais feito: {r['procedimento'][0]} ({r['procedimento'][1]}x)")
    if r["cliente"]:
        linhas.append(f"- 💖 Cliente que mais veio: {r['cliente']['cliente']} ({r['cliente']['atendimentos']}x)")
    return "\n".join(linhas)


def mostrar_resumos(motor):
    """Uma vez por dia, ao abrir o chat: o resumo do dia (só se houver novidade) e, às segundas, o da semana."""
    if motor.preferencia("mostrar_resumo", "1") != "1":
        return
    hoje = motor.hoje()
    marca = int(hoje.strftime("%Y%m%d"))
    visto = motor._um("SELECT valor FROM configuracao WHERE chave = 'ultimo_resumo'")
    if (visto and int(visto[0]) >= marca) or S.get("resumo_visto") == marca:
        return
    S.resumo_visto = marca
    motor.conn.execute("INSERT OR REPLACE INTO configuracao (chave, valor) VALUES ('ultimo_resumo', ?)", (marca,))
    motor.conn.commit()
    itens = [x for x in motor.resumo_dia()["itens"] if x["tipo"] != "fixas"]     # as contas já têm os botões acima
    if itens:
        responder(texto_resumo_dia(itens))
    if hoje.weekday() == 0:
        responder(texto_resumo_semana(motor.resumo_semana()))



def botoes(opcoes, chave):
    """Desenha os botões de uma pergunta. Texto curto: lado a lado; texto longo: um embaixo do outro,
    na largura toda (senão o texto fica espremido e não dá para ler). Devolve a opção clicada (ou None)."""
    if not opcoes:          # pergunta de resposta livre ("Qual o nome da cliente?"): sem botões
        return [None]
    longo = max((len(op["rotulo"]) for op in opcoes), default=0) > 16 or len(opcoes) > 3
    clicada = None
    if longo:
        for i, op in enumerate(opcoes):
            if st.button(op["rotulo"], key=f"{chave}_{i}", width="stretch"):
                clicada = op
    else:
        colunas = st.columns(len(opcoes))
        for i, op in enumerate(opcoes):
            if colunas[i].button(op["rotulo"], key=f"{chave}_{i}", width="stretch"):
                clicada = op
    return [clicada]


def tela_chat(motor):
    st.title(f"💬 {motor.preferencia('estabelecimento') or 'Chat do estúdio'}")
    S.saudacao = saudacao(motor)
    mostrar_resumos(motor)
    if motor.precisa_inventario() and not S.get("inv_dispensado"):
        c1, c2, c3 = st.columns([6, 2, 1])
        c1.info("📋 Começo de mês: que tal atualizar o estoque? Leva poucos minutos e deixa o estoque e o lucro certinhos.")
        if c2.button("Atualizar agora", key="inv_agora", type="primary"):
            S.ir_para = "Estoque"
            st.rerun()
        if c3.button("Agora não", key="inv_nao"):
            S.inv_dispensado = True
            st.rerun()

    for m in S.historico:
        with st.chat_message(m["papel"], avatar=_avatar(motor, "foto", "🙂") if m["papel"] == "user"
                             else _avatar(motor, "logo", "✨")):
            st.markdown(_sem_formula(m["texto"]))
            if m["tabela"]:
                st.dataframe(m["tabela"], hide_index=True, width="stretch")
            if m["legenda"]:
                st.caption(_sem_formula(m["legenda"]))
            if m.get("entendi"):
                st.caption(_sem_formula("🔎 " + m["entendi"].replace("**", "")))
            if m.get("painel") is not None and st.button("📊 Ver no painel", key=f"painel_{id(m)}"):
                S.painel_preset = m["painel"]
                S.ir_para = "Painel"
                st.rerun()

    # Botões das perguntas em aberto
    if S.get("consulta_pendente"):
        opcoes = S.consulta_pendente["opcoes"]
        for i, op in enumerate(botoes(opcoes, "cons")):
            if op:
                escolher_consulta(motor, op)
                st.rerun()
    if S.estado == "clareza" and S.pergunta and S.pergunta["campo"] == "itens" \
            and (S.atual or {}).get("acao", {}).get("intent") == "registrar_combo":
        # combo: marcar vários itens de uma vez (ou escrever com as quantidades)
        nomes = [x["nome"] for x in motor._todos("SELECT nome FROM procedimentos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")] + \
                [x["nome"] for x in motor._todos("SELECT nome FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")]
        c1, c2, c3 = st.columns([5, 1, 1])
        marcados = c1.multiselect("Itens do combo", nomes, key="itens_combo", label_visibility="collapsed",
                                  placeholder="Marque os itens (1 de cada) ou escreva com as quantidades abaixo")
        if c2.button("Usar", key="itens_ok", disabled=not marcados, type="primary"):
            falar_usuario(", ".join(marcados))
            S.atual["acao"]["itens"] = [{"nome": n, "quantidade": 1} for n in marcados]
            S.estado, S.pergunta = "livre", None
            preparar_atual(motor)
            st.rerun()
        if c3.button("Cancelar", key="cancelar_itens"):
            cancelar(motor)
            st.rerun()
    elif S.estado == "clareza" and S.pergunta:
        opcoes = S.pergunta["opcoes"]
        if len(opcoes) <= 4:
            for op in botoes(opcoes, "op"):
                if op:
                    aplicar_opcao(motor, op)
                    st.rerun()
            cancelar_col = st.container()
        else:   # muitas opções (ex.: produto não encontrado): destaque + lista
            destaque = [op for op in opcoes if "produto_novo" in op["valor"]]
            resto = [op for op in opcoes if op not in destaque]
            c1, c2, c3, c4 = st.columns([2, 3, 1, 1])
            if destaque and c1.button(destaque[0]["rotulo"], key="op_novo", type="primary"):
                aplicar_opcao(motor, destaque[0])
                st.rerun()
            escolha = c2.selectbox("Ou escolha", [op["rotulo"] for op in resto], index=None,
                                   placeholder="Escolha da lista", label_visibility="collapsed", key="op_lista")
            if c3.button("OK", key="op_ok", disabled=escolha is None):
                aplicar_opcao(motor, next(op for op in resto if op["rotulo"] == escolha))
                st.rerun()
            cancelar_col = c4
        if cancelar_col.button("Cancelar", key="cancelar_clareza"):
            cancelar(motor)
            st.rerun()
    elif S.estado in ("confirmacao", "correcao"):
        c1, c2, _ = st.columns([1, 1, 3])
        if c1.button("✅ Confirmar", key="confirmar", type="primary"):
            falar_usuario("Confirmar")
            confirmar(motor)
            st.rerun()
        if c2.button("Cancelar", key="cancelar"):
            falar_usuario("Cancelar")
            cancelar(motor)
            st.rerun()

    for pote in S.potes:
        with st.container(border=True):
            st.markdown(_sem_formula("🧴 " + pote["texto"]))
            c1, c2, _ = st.columns([1, 1, 3])
            if c1.button("Sim, acabou", key=f"pote_sim_{_chave(pote)}"):
                falar_usuario("Sim, acabou")
                responder_pote(motor, pote, "sim")
                st.rerun()
            if c2.button("Ainda não", key=f"pote_nao_{_chave(pote)}"):
                falar_usuario("Ainda não")
                responder_pote(motor, pote, "nao")
                st.rerun()

    for i, sug in enumerate(S.sugestoes):
        with st.container(border=True):
            st.markdown(_sem_formula("📏 " + sug["texto"]))
            c1, c2, _ = st.columns([1, 1, 3])
            if c1.button("Ajustar os procedimentos", key=f"sug_sim_{i}"):
                motor.aplicar_calibracao(sug)
                S.sugestoes.pop(i)
                responder("✅ Quantidades dos procedimentos ajustadas.")
                st.rerun()
            if c2.button("Ignorar", key=f"sug_nao_{i}"):
                S.sugestoes.pop(i)
                st.rerun()

    # Caixa do chat com microfone: ela digita OU clica no microfone, fala e conclui (ou cancela).
    # O áudio é transcrito pela OpenAI e segue o mesmo caminho do texto (com confirmação antes de gravar).
    entrada = st.chat_input("Escreva ou clique no microfone. Ex.: fiz limpeza na maria 180", accept_audio=True)
    if entrada:
        texto = entrada if isinstance(entrada, str) else (entrada.text or "")
        audio = None if isinstance(entrada, str) else entrada.audio
        if audio is not None and not texto.strip():
            try:
                with st.spinner("Ouvindo..."):
                    texto = ia.transcrever(audio.getvalue(), motor.conn)
            except Exception as erro:
                responder(f"⚠️ Não consegui entender o áudio ({erro}). Tente de novo ou digite.")
                st.rerun()
            if not texto:
                responder("⚠️ Não ouvi nada no áudio. Tente de novo, mais perto do microfone.")
                st.rerun()
            with st.spinner("Pensando..."):
                processar(motor, texto, mostrado=f"🎤 {texto}")
        elif texto.strip():
            with st.spinner("Pensando..."):
                processar(motor, texto)
        st.rerun()


# =====================================================================
# Tela: Configuração (produtos com estoque inicial -> procedimentos -> receitas)
# =====================================================================

UNIDADES = ["ml", "g", "U", "un"]
NOMES_UNIDADE = {"ml": "ml", "g": "g (gramas)", "U": "U (unidades de toxina)", "un": "un (itens contáveis)"}


def _preencher_com_ia(tipo, texto):
    try:
        with st.spinner("A IA está lendo a descrição..."):
            S[f"cfg_{tipo}"] = ia.interpretar_configuracao(texto, tipo)
        S[f"cfg_{tipo}_versao"] = S.get(f"cfg_{tipo}_versao", 0) + 1
    except Exception as erro:
        st.error(f"Não consegui usar a IA: {erro}. Preencha os campos à mão.")


EMBALAGENS = ["frasco", "pote", "bisnaga", "caixa", "pacote", "ampola", "unidade avulsa"]


def _confirmar(rotulo, texto, chave, tipo="secondary"):
    """Botão que pede confirmação antes (abre um balão com o aviso e o 'Confirmar')."""
    with st.popover(rotulo, width="content"):
        st.markdown(texto)
        return st.button("Confirmar", key=f"conf_{chave}", type="primary")


def gerenciar_cadastro(motor, tipo):
    """Excluir (sem histórico), arquivar (com histórico) e reativar um produto ou procedimento."""
    tabela, nome_tipo = ("produtos", "produto") if tipo == "produto" else ("procedimentos", "procedimento")
    ativos = motor._todos(f"SELECT id, nome FROM {tabela} WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
    arquivados = motor._todos(f"SELECT id, nome FROM {tabela} WHERE COALESCE(ativo, 1) = 0 ORDER BY nome")
    with st.expander(f"🗑️ Excluir ou arquivar um {nome_tipo}"):
        if not ativos:
            st.caption("Nada cadastrado.")
        else:
            escolhido = st.selectbox(nome_tipo.capitalize(), [x["nome"] for x in ativos], key=f"ger_{tipo}")
            pid = next(x["id"] for x in ativos if x["nome"] == escolhido)
            hist = motor.historico_produto(pid) if tipo == "produto" else motor.historico_procedimento(pid)
            if not hist["movimentos"]:
                st.caption(f"Ainda não foi usado: dá para excluir de vez.")
                if _confirmar("🗑️ Excluir", f"Excluir **{escolhido}** de vez? Isso não pode ser desfeito.", f"exc_{tipo}_{pid}"):
                    (motor.excluir_produto if tipo == "produto" else motor.excluir_procedimento)(pid)
                    st.toast(f"{escolhido} excluído.")
                    st.rerun()
            else:
                extra = ""
                if tipo == "produto":
                    p = motor.produto(pid)
                    if motor.estoque_base(p) > 0:
                        extra += f" O que ainda tem no estoque ({_q(round(motor.estoque_base(p), 1))} {p['unidade']}) sai como " \
                                 f"correção de inventário."
                    if hist["usado_em"]:
                        extra += f" Ele sai do que usam: {', '.join(hist['usado_em'])}."
                st.caption("Já tem histórico, então não dá para apagar (o lucro dos meses passados mudaria). Dá para "
                           "**arquivar**: some das listas e do chat, e o histórico continua.")
                if _confirmar("📦 Arquivar", f"Arquivar **{escolhido}**?{extra} Dá para reativar depois.", f"arq_{tipo}_{pid}"):
                    (motor.arquivar_produto if tipo == "produto" else motor.arquivar_procedimento)(pid)
                    st.toast(f"{escolhido} arquivado.")
                    st.rerun()
        if arquivados:
            st.markdown("**Arquivados**")
            for x in arquivados:
                c1, c2 = st.columns([4, 1], vertical_alignment="center")
                c1.markdown(x["nome"])
                if c2.button("Reativar", key=f"reat_{tipo}_{x['id']}", width="stretch"):
                    (motor.reativar_produto if tipo == "produto" else motor.reativar_procedimento)(x["id"])
                    st.rerun()


def aba_clientes(motor):
    """Clientes: a lista, e renomear, juntar repetidas e excluir (só quem não tem histórico)."""
    clientes = motor.clientes_cadastradas()
    st.caption("As clientes entram sozinhas pelo chat. Se um nome foi escrito diferente e virou uma cliente nova "
               "(ex.: \"Carol\" e \"Carol Lima\"), use **Juntar**: todo o histórico vai para uma só.")
    if not clientes:
        st.info("Nenhuma cliente ainda.")
        return
    st.dataframe([{"Cliente": c["nome"], "Atendimentos": c["atendimentos"],
                   "Última visita": f"{c['ultima'][8:10]}/{c['ultima'][5:7]}/{c['ultima'][:4]}" if c["ultima"] else "—",
                   "Faltas": c["faltas"]} for c in clientes], hide_index=True, width="stretch",
                 height=min(38 * (len(clientes) + 1) + 4, 420))
    nomes = [c["nome"] for c in clientes]
    ids = {c["nome"]: c["id"] for c in clientes}
    c1, c2, c3 = st.columns(3)
    with c1.container(border=True):
        st.markdown("**Renomear**")
        quem = st.selectbox("Cliente", nomes, key="ren_quem")
        novo = st.text_input("Nome certo", key="ren_novo")
        if st.button("Renomear", key="ren_ok", disabled=not novo.strip()):
            try:
                motor.renomear_cliente(ids[quem], novo)
                st.toast("Nome alterado.")
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))
    with c2.container(border=True):
        st.markdown("**Juntar repetidas**")
        origem = st.selectbox("Esta cliente...", nomes, key="jun_origem")
        destino = st.selectbox("...é a mesma que", [n for n in nomes if n != origem], key="jun_destino")
        if destino and _confirmar("Juntar", f"Todo o histórico de **{origem}** passa para **{destino}**, e "
                                            f"**{origem}** deixa de existir. Confirma?", "juntar"):
            motor.juntar_clientes(ids[origem], ids[destino])
            st.toast("Clientes juntadas.")
            st.rerun()
    with c3.container(border=True):
        st.markdown("**Excluir**")
        livres = [c["nome"] for c in clientes if not c["atendimentos"]]
        alvo = st.selectbox("Cliente sem atendimentos", livres or ["(nenhuma)"], key="exc_cli")
        st.caption("Quem já tem atendimentos não pode ser apagada (o histórico mudaria).")
        if livres and _confirmar("🗑️ Excluir", f"Excluir **{alvo}**?", "exc_cli_ok"):
            try:
                motor.excluir_cliente(ids[alvo])
                st.toast("Cliente excluída.")
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))


def aba_produtos(motor):
    st.markdown("Cadastre **um produto por vez**, olhando a prateleira. Já informe quanto tem dele: "
                "isso vira o estoque inicial (não entra no caixa).")
    with st.expander("✍️ Descrever com as suas palavras (a IA preenche o formulário)"):
        desc = st.text_area("Ex.: gel de limpeza, frasco de 500 ml, paguei 58, tenho 2 fechados e um pela metade",
                            key="desc_produto")
        if st.button("Preencher com IA", key="ia_produto") and desc.strip():
            _preencher_com_ia("produto", desc)
            st.rerun()

    p = S.get("cfg_produto", {}) or {}
    v = S.get("cfg_produto_versao", 0)
    un_ia = Motor.unidade_padrao(p.get("unidade")) if p.get("unidade") else None
    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        nome = c1.text_input("Nome do produto", value=p.get("nome") or "", key=f"pr_nome_{v}")
        emb_ia = (p.get("tipo_embalagem") or "frasco").strip().lower()
        opcoes_emb = EMBALAGENS + ([emb_ia] if emb_ia not in EMBALAGENS else [])
        tipo_emb = c2.selectbox("Embalagem", opcoes_emb, index=opcoes_emb.index(emb_ia), key=f"pr_emb_{v}")
        avulso = tipo_emb == "unidade avulsa"
        if avulso:
            unidade = "un"
            c3.selectbox("Medida", ["un"], format_func=NOMES_UNIDADE.get, disabled=True, key=f"pr_un_av_{v}")
        else:
            unidade = c3.selectbox("Medida", UNIDADES, format_func=NOMES_UNIDADE.get, key=f"pr_un_{v}",
                                   index=UNIDADES.index(un_ia) if un_ia in UNIDADES else 0)
        c1, c2, c3 = st.columns(3)
        if avulso:
            tamanho = 1.0
            preco = c1.number_input("Preço de 1 unidade (R$)", min_value=0.0, step=1.0, key=f"pr_preco_{v}",
                                    value=float(p.get("preco_embalagem") or 0))
            qtd = c2.number_input("Quantas unidades tem", min_value=0, step=1, key=f"pr_qtd_{v}",
                                  value=int(p.get("unidades_avulsas") or 0))
            fechadas, estado = 0, "Não tem aberta"
        else:
            c1, c2, c3, c4 = st.columns(4)        # as 4 informações da embalagem numa linha só
            tamanho = c1.number_input(f"Quanto vem em 1 {tipo_emb} ({unidade})", min_value=0.0, step=1.0,
                                      value=float(p.get("tamanho_embalagem") or 0), key=f"pr_tam_{v}")
            preco = c2.number_input(f"Preço de 1 {tipo_emb} (R$)", min_value=0.0, step=1.0, key=f"pr_preco_{v}",
                                    value=float(p.get("preco_embalagem") or 0))
            fechadas = c3.number_input(f"Quantos fechados tem", min_value=0, step=1, key=f"pr_fech_{v}",
                                       value=int(p.get("embalagens_fechadas") or 0))
            c2 = c4
            fr = float(p.get("fracao_aberta") or 0)
            estado_ia = min(FRACAO_ESTADO, key=lambda k: abs(FRACAO_ESTADO[k] - fr)) if fr else "Não tem aberta"
            estados = ["Não tem aberta", "Quase cheia", "Metade", "Quase acabando"]
            estado = c2.selectbox("Tem um aberto? Como está", estados, index=estados.index(estado_ia), key=f"pr_ab_{v}")
            qtd = 0
        apelidos = st.text_input("Outros nomes que você usa para ele (separe por vírgula)",
                                 value=", ".join(p.get("apelidos") or []), key=f"pr_apel_{v}")
        if st.button("Salvar produto", type="primary", key=f"pr_salvar_{v}"):
            fracao = FRACAO_ESTADO.get(estado)
            avulsas = qtd
            if unidade == "un" and not avulso and fracao:      # caixa de luvas pela metade: vira unidades soltas
                avulsas, fracao = int(round(fracao * tamanho)), None
            if preco == 0 and (fechadas or fracao or avulsas):
                st.warning("Sem o preço, o lucro dos procedimentos fica errado. Se não lembrar, use um valor aproximado.")
            try:
                motor.cadastrar_produto(nome, unidade, "unidade" if avulso else tipo_emb, tamanho, preco, fechadas,
                                        fracao, avulsas, [a for a in apelidos.split(",") if a.strip()])
                S.cfg_produto, S.cfg_produto_versao = {}, v + 1
                st.toast(f"'{nome}' cadastrado.")
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))

    produtos = motor._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
    if produtos:
        st.markdown(f"**Produtos cadastrados ({len(produtos)})**")
        st.dataframe([{"Produto": x["nome"],
                       "Embalagem": f"{x['tipo_embalagem']} de {_q(x['tamanho_embalagem'])} {x['unidade']}",
                       "Custo da embalagem": brl(x["custo_medio_unit"] * x["tamanho_embalagem"]),
                       "Estoque": f"{_q(motor.estoque_base(x))} {x['unidade']}"} for x in produtos],
                     hide_index=True, width="stretch")
    gerenciar_cadastro(motor, "produto")


def aba_formas_pagamento(motor):
    """Maquininhas (cada uma com débito, crédito à vista e a taxa de cada número de parcelas), pix/dinheiro e o
    cartão da dona.
    Também dá para mudar pelo chat: 'a taxa da Stone em 10x é 7%', 'meu cartão fecha dia 25 e vence dia 5'."""
    pct = lambda x: round(x * 100, 2)
    st.subheader("Maquininhas de cartão")
    st.caption("Cada venda guarda a taxa que valia no dia: mudar uma taxa não mexe no lucro das vendas antigas. "
               "Quando ela não diz em qual maquininha passou, vale a **padrão**. No crédito, o dinheiro entra em "
               "parcelas mensais a partir do mês seguinte.")
    maqs = motor.maquininhas()
    if not any(f["taxa"] for m in maqs for f in m["faixas"]):
        st.warning("Todas as taxas de cartão estão em 0%. Coloque as taxas das maquininhas (estão no app ou no contrato).")
    for m in maqs:
        titulo = f"{'⭐ ' if m['padrao'] else ''}{m['nome']}{' (padrão)' if m['padrao'] else ''}"
        with st.expander(titulo, expanded=len(maqs) == 1):
            mid = m["id"]
            st.markdown("**Taxas desta maquininha** (estão no app ou no contrato dela)")
            c1, c2 = st.columns(2)
            v_deb = c1.number_input("Débito (%)", 0.0, 50.0, float(pct(motor.taxa_de("debito", 1, mid))), 0.01, key=f"deb_{mid}")
            v_cr1 = c2.number_input("Crédito à vista, 1x (%)", 0.0, 50.0, float(pct(motor.taxa_de("credito", 1, mid))), 0.01,
                                    key=f"cr1_{mid}")
            st.markdown("**Crédito parcelado:** quanto a maquininha cobra quando a cliente parcela em cada número de vezes")
            c1, c2 = st.columns([2, 1], vertical_alignment="bottom")
            todas = c1.number_input("Atalho: a mesma taxa para todas as parcelas (%)", 0.0, 50.0, 0.0, 0.01, key=f"todas_{mid}")
            usar_todas = c2.button("Usar em todas", key=f"usar_todas_{mid}", width="stretch")
            if usar_todas:
                S[f"parc_{mid}_v"] = S.get(f"parc_{mid}_v", 0) + 1
                S[f"parc_{mid}_fixa"] = todas
            fixa = S.get(f"parc_{mid}_fixa")
            linhas = [{"Parcelado em": f"{n}x", "Taxa (%)": fixa if fixa is not None else pct(motor.taxa_de("credito", n, mid))}
                      for n in range(2, 13)]
            ed = st.data_editor(linhas, hide_index=True, width="stretch", key=f"parcelas_{mid}_{S.get(f'parc_{mid}_v', 0)}",
                                height=38 * 12 + 4,
                                column_config={"Parcelado em": st.column_config.TextColumn(disabled=True),
                                               "Taxa (%)": st.column_config.NumberColumn(min_value=0.0, max_value=50.0,
                                                                                         step=0.01, format="%.2f")})
            b1, b2 = st.columns(2)
            if b1.button("Salvar taxas", key=f"salvar_maq_{mid}", type="primary", width="stretch"):
                try:
                    motor.definir_taxa("debito", v_deb / 100, maquininha_id=mid)
                    motor.definir_taxa("credito", v_cr1 / 100, maquininha_id=mid)
                    motor.definir_faixas(mid, [(n, n, (x.get("Taxa (%)") or 0) / 100) for n, x in zip(range(2, 13), ed)])
                    S.pop(f"parc_{mid}_fixa", None)
                    st.toast("Taxas salvas.")
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))
            if not m["padrao"] and b2.button("Tornar padrão", key=f"padrao_{mid}", width="stretch"):
                motor.definir_maquininha_padrao(mid)
                st.rerun()
            if len(maqs) > 1 and _confirmar("🗑️ Excluir maquininha",
                                             f"Excluir a **{m['nome']}**? As vendas antigas continuam com a taxa que "
                                             f"pagaram." + (" Outra maquininha vira a padrão." if m["padrao"] else ""),
                                             f"exc_maq_{mid}"):
                motor.excluir_maquininha(mid)
                st.toast("Maquininha excluída.")
                st.rerun()
    with st.form("nova_maquininha", clear_on_submit=True):
        c1, c2 = st.columns([3, 1])
        nome = c1.text_input("Cadastrar outra maquininha", placeholder="Ex.: Stone, InfinitePay, Mercado Pago")
        padrao = c2.checkbox("Padrão")
        if st.form_submit_button("Cadastrar maquininha"):
            try:
                motor.cadastrar_maquininha(nome, padrao)
                st.toast("Maquininha cadastrada: agora coloque as taxas dela.")
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))

    st.subheader("Pix, dinheiro e boleto")
    outras = [f for f in motor.formas_pagamento() if f["forma"] in ("pix", "dinheiro", "boleto")]
    ed2 = st.data_editor([{"Forma": f["nome"], "Taxa (%)": pct(f["taxa"])} for f in outras], hide_index=True, width="stretch",
                         key="taxas_outras", column_config={"Forma": st.column_config.TextColumn(disabled=True),
                                                            "Taxa (%)": st.column_config.NumberColumn(min_value=0.0, max_value=50.0,
                                                                                                      step=0.01, format="%.2f")})
    if st.button("Salvar", key="salvar_outras"):
        for f, linha in zip(outras, ed2):
            motor.definir_taxa(f["forma"], (linha.get("Taxa (%)") or 0) / 100)
        st.toast("Taxas salvas.")
        st.rerun()

    st.subheader("O seu cartão de crédito (compras e despesas)")
    st.caption("Para as parcelas das suas compras no crédito caírem na fatura certa.")
    c1, c2, c3 = st.columns([1, 1, 1])
    f = c1.number_input("Fecha no dia", 0, 31, int(motor.cfg_ou("cartao_fechamento", 0) or 0), key="cartao_f")
    v = c2.number_input("Vence no dia", 0, 31, int(motor.cfg_ou("cartao_vencimento", 0) or 0), key="cartao_v")
    if c3.button("Salvar cartão", key="salvar_cartao", disabled=not (f and v)):
        motor.definir_cartao(f, v)
        st.toast("Cartão salvo.")
        st.rerun()



def aba_historico_embalagens(motor):
    """Quanto durou cada frasco, pote, caixa e pacote. São os dados que um modelo de previsão vai usar."""
    st.subheader("Quanto durou cada embalagem")
    st.caption("Cada frasco, pote, caixa ou pacote que acaba vira um registro: quando abriu, quando acabou e quantos "
               "atendimentos de cada procedimento ele atendeu. Com o tempo, esses dados permitem prever quanto "
               "cada coisa dura e quando comprar. Por isso é importante avisar quando uma embalagem acaba.")
    hist = motor.historico_embalagens()
    if not hist:
        st.info("Ainda não acabou nenhuma embalagem aberta depois que você começou a usar o sistema.")
        return
    produtos = sorted({h["produto"] for h in hist})
    escolha = st.selectbox("Produto", ["Todos"] + produtos, key="hist_produto")
    linhas = [h for h in hist if escolha == "Todos" or h["produto"] == escolha]
    tabela = [{"Produto": h["produto"], "Embalagem": h["embalagem"],
               "Abriu": _data_br(h["aberta_em"]), "Acabou": _data_br(h["acabou_em"]) if h["acabou_em"] else "-",
               "Dias": h["dias"], "Atendimentos": h["atendimentos"],
               "Por procedimento": ", ".join(f"{k}: {v}" for k, v in h["por_procedimento"].items()),
               "Rendeu": f"{h['rendimento']:.0%} do previsto".replace(".", ",") if h["rendimento"] else "-"}
              for h in reversed(linhas)]
    c1, c2, c3 = st.columns(3)
    c1.metric("Embalagens que acabaram", len(linhas))
    c2.metric("Atendimentos por embalagem (média)", f"{sum(h['atendimentos'] for h in linhas) / len(linhas):.0f}")
    dias = [h["dias"] for h in linhas if h["dias"] is not None]
    c3.metric("Dias por embalagem (média)", f"{sum(dias) / len(dias):.0f}" if dias else "-")
    st.dataframe(tabela, hide_index=True, width="stretch")
    st.caption("'Rendeu' compara com o que o procedimento prevê gastar: 110% = durou 10% mais do que o previsto.")
    csv_linhas = ["produto;embalagem;tamanho;aberta_em;acabou_em;dias;atendimentos;estimado_pela_receita;"
                  "rendimento;procedimento;atendimentos_do_procedimento"]
    for h in linhas:
        for proc, n in (h["por_procedimento"].items() or [("", 0)]):
            csv_linhas.append(";".join(str(x) for x in (
                h["produto"], h["embalagem"], h["tamanho"], h["aberta_em"], h["acabou_em"], h["dias"],
                h["atendimentos"], round(h["estimado_pela_receita"], 2), round(h["rendimento"] or 0, 4), proc, n)))
    st.download_button("⬇️ Baixar os dados (CSV, para o modelo de previsão)", "\n".join(csv_linhas).encode("utf-8-sig"),
                       file_name="historico_embalagens.csv", mime="text/csv")


def aba_procedimentos(motor):
    with st.expander("✍️ Descrever com as suas palavras (a IA preenche o formulário)"):
        desc = st.text_area("Ex.: botox, uns 1200 mas depende de quantas unidades", key="desc_proc")
        if st.button("Preencher com IA", key="ia_proc") and desc.strip():
            _preencher_com_ia("procedimento", desc)
            st.rerun()

    p = S.get("cfg_procedimento", {}) or {}
    v = S.get("cfg_procedimento_versao", 0)
    produtos = motor._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
    if not produtos:
        st.info("Cadastre primeiro os produtos (aba Produtos): todo procedimento precisa dizer o que usa.")
        return
    rotulo = {f"{x['nome']} ({x['unidade']})": x["id"] for x in produtos}
    with st.form(f"form_proc_{v}", clear_on_submit=True):
        c1, c2 = st.columns([2, 1])
        nome = c1.text_input("Nome do procedimento", value=p.get("nome") or "")
        preco = c2.number_input("Preço (R$)", min_value=0.0, step=5.0, value=float(p.get("preco") or 0))
        exige = st.checkbox("A quantidade de produto muda muito de cliente para cliente (ex.: botox)",
                            value=bool(p.get("exige_quantidade")))
        apelidos = st.text_input("Outros nomes que você usa (separe por vírgula)",
                                 value=", ".join(p.get("apelidos") or []))
        st.markdown("**O que este procedimento usa** (obrigatório)")
        st.caption("Registre tudo o que você usa, até o que parece pouco (spray, algodão, creme de finalização). "
                   "Se usa menos de 1 g ou 1 ml por atendimento, coloque 1. Material de limpeza da bancada não "
                   "entra aqui: é despesa. Na linha vazia do fim, acrescente mais produtos.")
        itens = st.data_editor(
            [{"Produto": None, "Quanto usa por atendimento": None, "Varia por cliente": False}],
            column_config={"Produto": st.column_config.SelectboxColumn("Produto", options=list(rotulo), required=True),
                           "Quanto usa por atendimento": st.column_config.NumberColumn(min_value=0.0, step=0.5),
                           "Varia por cliente": st.column_config.CheckboxColumn(
                               help="Marque no produto cuja quantidade muda a cada cliente (ex.: toxina no botox)")},
            num_rows="dynamic", hide_index=True, width="stretch", key=f"itens_proc_{v}")
        if st.form_submit_button("Salvar procedimento", type="primary"):
            try:
                lista = [{"produto_id": rotulo.get(i.get("Produto")), "quantidade": i.get("Quanto usa por atendimento"),
                          "variavel": bool(i.get("Varia por cliente"))} for i in itens]
                motor.cadastrar_procedimento(nome, preco, exige, [a for a in apelidos.split(",") if a.strip()],
                                             produtos=lista)
                S.cfg_procedimento, S.cfg_procedimento_versao = {}, v + 1
                st.toast(f"'{nome}' cadastrado.")
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))

    procs = motor._todos("SELECT * FROM procedimentos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
    if procs:
        st.markdown(f"**Procedimentos cadastrados ({len(procs)})**")
        st.dataframe([{"Procedimento": x["nome"], "Preço": brl(x["preco_padrao"]),
                       "Quantidade varia": "sim" if x["exige_quantidade"] else "não"} for x in procs],
                     hide_index=True, width="stretch")
    gerenciar_cadastro(motor, "procedimento")


def aba_receitas(motor):
    procs = motor._todos("SELECT * FROM procedimentos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
    produtos = motor._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
    if not procs or not produtos:
        st.info("Cadastre primeiro os produtos e os procedimentos.")
        return

    st.info("**Registre tudo o que você usa em cada procedimento**, até o que parece pouco "
            "(spray, algodão, creme de finalização). Se usa menos de 1 g ou 1 ml por atendimento, "
            "coloque 1.\n\nO que **não é usado na cliente** (álcool da bancada, papel toalha, "
            "produtos de limpeza) não entra aqui: registre como **despesa** no chat "
            "(ex.: *comprei álcool 25 reais*).")
    sem_uso = motor._todos("SELECT nome FROM produtos WHERE COALESCE(ativo, 1) = 1 AND id NOT IN (SELECT produto_id FROM receita_procedimento) "
                           "ORDER BY nome")
    if sem_uso:
        st.caption("Produtos que não estão em nenhum procedimento: " + ", ".join(p["nome"] for p in sem_uso) +
                   ". Tudo bem se você só vende esses produtos; se usa em algum procedimento, adicione acima.")
    faltando = motor.procedimentos_sem_receita()
    if faltando:
        st.warning("Procedimentos ainda sem produtos: " + ", ".join(p["nome"] for p in faltando))

    rotulo = {x["id"]: f"{x['nome']} ({x['unidade']})" for x in produtos}
    por_rotulo = {r: i for i, r in rotulo.items()}
    nomes_proc = [p["nome"] for p in procs]
    padrao = nomes_proc.index(faltando[0]["nome"]) if faltando else 0
    escolhido = st.selectbox("Procedimento", nomes_proc, index=padrao)
    proc = next(p for p in procs if p["nome"] == escolhido)

    atuais = motor._todos("SELECT * FROM receita_procedimento WHERE procedimento_id = ?", proc["id"])
    linhas = [{"Produto": rotulo[a["produto_id"]], "Quantidade por atendimento": a["quantidade"],
               "Varia por cliente": bool(a["variavel"])} for a in atuais] or \
             [{"Produto": None, "Quantidade por atendimento": None, "Varia por cliente": False}]
    st.caption("Uma linha por produto usado. A quantidade é na medida do produto (ml, g, U ou un). "
               "Se não souber exato, use uma estimativa: o sistema corrige com o tempo, "
               "pelas perguntas \"acabou o pote?\".")
    colunas = {
        "Produto": st.column_config.SelectboxColumn(options=list(rotulo.values()), required=True),
        "Quantidade por atendimento": st.column_config.NumberColumn(min_value=0.0, step=0.5, required=True),
        "Varia por cliente": st.column_config.CheckboxColumn(
            help="Marque só no produto cuja quantidade você informa a cada atendimento (ex.: unidades de toxina)"),
    }
    if not proc["exige_quantidade"]:
        colunas["Varia por cliente"] = None
    with st.form(f"form_add_receita_{proc['id']}", clear_on_submit=True):
        st.markdown(f"**➕ Adicionar produto ao procedimento {proc['nome']}**")
        c1, c2, c3 = st.columns([3, 2, 1])
        novo_prod = c1.selectbox("Produto", list(rotulo.values()), index=None, placeholder="Escolha o produto")
        nova_qtd = c2.number_input("Quanto usa por atendimento", min_value=0.0, step=0.5)
        if c3.form_submit_button("Adicionar", type="primary"):
            try:
                if novo_prod is None:
                    raise ValueError("Escolha o produto.")
                motor.adicionar_a_receita(proc["id"], por_rotulo[novo_prod], nova_qtd)
                st.toast(f"{novo_prod} adicionado ao procedimento {proc['nome']}.")
                st.rerun()
            except ValueError as erro:
                st.error(str(erro))
    st.caption("Ou edite a tabela abaixo (para acrescentar uma linha, clique na linha vazia do fim) "
               "e clique em Salvar.")
    editado = st.data_editor(linhas, column_config=colunas, num_rows="dynamic",
                             hide_index=True, width="stretch", key=f"receita_{proc['id']}")

    if st.button("Salvar", type="primary", key=f"salvar_receita_{proc['id']}"):
        validas = [l for l in editado if l.get("Produto")]
        try:
            motor.definir_receita(proc["id"], [(por_rotulo[l["Produto"]], l.get("Quantidade por atendimento"),
                                                bool(l.get("Varia por cliente")) and proc["exige_quantidade"])
                                               for l in validas])
            st.toast(f"Produtos de {proc['nome']} salvos.")
            st.rerun()
        except ValueError as erro:
            st.error(str(erro))

    with st.expander("O produto não está na lista?"):
        st.markdown("Cadastre só o básico agora. Ele entra **com estoque zero**: quando você fizer este "
                    "procedimento, o sistema vai avisar que falta, até você registrar a compra.")
        with st.form("form_produto_rapido", clear_on_submit=True):
            c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
            nome = c1.text_input("Nome")
            unidade = c2.selectbox("Medida", UNIDADES)
            tipo_emb = c3.text_input("Embalagem", value="frasco")
            tamanho = c4.number_input("Tamanho", min_value=0.0, step=1.0)
            if st.form_submit_button("Cadastrar com estoque zero"):
                try:
                    motor.cadastrar_produto(nome, unidade, tipo_emb, tamanho, 0)
                    st.toast(f"'{nome}' cadastrado com estoque zero. Agora ele aparece na lista.")
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))


def tela_agenda(motor):
    """Agenda manual: marcar horários e, depois, dizer se a cliente veio, faltou ou desmarcou."""
    st.title("📅 Agenda")
    hoje = motor.hoje()
    with st.expander("➕ Marcar horário", expanded=False):
        clientes = [r["nome"] for r in motor._todos("SELECT nome FROM clientes ORDER BY nome")]
        procs = ["(sem procedimento)"] + [r["nome"] for r in motor._todos("SELECT nome FROM procedimentos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")]
        v = S.get("ag_versao", 0)
        c1, c2 = st.columns(2)
        cli = c1.selectbox("Cliente", ["(cliente nova)"] + clientes, key=f"ag_cli_{v}")
        nova = c1.text_input("Nome da cliente nova", key=f"ag_nova_{v}") if cli == "(cliente nova)" else ""
        proc = c2.selectbox("Procedimento", procs, key=f"ag_proc_{v}")
        c1, c2, c3 = st.columns(3)
        dia = c1.date_input("Dia", value=hoje + timedelta(days=1), min_value=hoje, format="DD/MM/YYYY", key=f"ag_dia_{v}")
        sem_hora = c3.checkbox("Sem horário", key=f"ag_semh_{v}")
        hora = c2.time_input("Hora", value=None, step=900, key=f"ag_hora_{v}", disabled=sem_hora)
        obs = st.text_input("Observação (opcional)", key=f"ag_obs_{v}")
        if st.button("Marcar", type="primary", key=f"ag_marcar_{v}"):
            acao = {"intent": "registrar_agendamento", "data_texto": f"{dia:%d/%m/%Y}",
                    "hora": "sem" if sem_hora or hora is None else f"{hora:%H:%M}", "descricao": obs or None}
            if cli == "(cliente nova)":
                acao.update(cliente=nova, cliente_nova=True)
            else:
                acao["cliente_id"] = motor._um("SELECT id FROM clientes WHERE nome = ?", cli)[0]
            if proc != "(sem procedimento)":
                acao["procedimento_id"] = motor._um("SELECT id FROM procedimentos WHERE nome = ?", proc)[0]
            p = motor.preparar(acao)
            if p.pronta:
                motor.executar(p)
                S.ag_versao = v + 1
                st.toast("Horário marcado." + (" " + " ".join(p.avisos) if p.avisos else ""))
                st.rerun()
            else:
                st.warning(p.perguntas[0].texto if p.perguntas else "Confira os dados.")

    def acoes(h, chave):
        with st.container(horizontal=True, gap="small"):            # os três botões juntos, lado a lado
            for rotulo, status, k in (("✅ Veio", "realizado", "ok"), ("❌ Faltou", "faltou", "falta"),
                                      ("🗑️ Desmarcar", "cancelado", "canc")):
                if st.button(rotulo, key=f"{k}_{chave}", width="content"):
                    motor.conn.execute("UPDATE agendamentos SET status = ? WHERE id = ?", (status, h["id"]))
                    motor.conn.commit()
                    st.rerun()

    def linha(h):
        desc = f"**{h['hora'] or 'sem horário'}** · {h['cliente']}" + (f" · {h['procedimento']}" if h["procedimento"] else "")
        if h.get("observacao"):
            desc += f" · _{h['observacao']}_"
        if h["status"] != "agendado":
            desc += f" — {motor.STATUS_AGENDA[h['status']]}"
        return desc

    atrasados = [h for h in motor.agenda(hoje - timedelta(days=60), hoje - timedelta(days=1)) if h["status"] == "agendado"]
    if atrasados:
        st.subheader("Ficaram sem resposta")
        st.caption("Horários de dias anteriores: a cliente veio ou faltou? (Isso alimenta a análise de faltas.)")
        for h in atrasados:
            st.markdown(f"{h['data'][8:10]}/{h['data'][5:7]} · " + linha(h))
            acoes(h, f"a{h['id']}")
    dias_vista = st.radio("Mostrar", ["7 dias", "14 dias", "30 dias"], horizontal=True, key="ag_vista")
    n = int(dias_vista.split()[0])
    horarios = motor.agenda(hoje, hoje + timedelta(days=n - 1))
    if not horarios:
        st.info("Nenhum horário marcado nesse período. Marque aqui em cima ou pelo chat: “agenda a Carol pra quinta às 14h”.")
    nomes_dias = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
    for dia_iso in sorted({h["data"] for h in horarios}):
        d = date.fromisoformat(dia_iso)
        rotulo = "Hoje" if d == hoje else "Amanhã" if d == hoje + timedelta(days=1) else nomes_dias[d.weekday()]
        st.markdown(f"#### {rotulo}, {d:%d/%m}")
        for h in [x for x in horarios if x["data"] == dia_iso]:
            with st.container(border=True):
                st.markdown(linha(h))
                if h["status"] == "agendado":
                    acoes(h, f"h{h['id']}")


def tela_cadastro(motor):
    """O que é do estúdio: produtos, procedimentos, o que cada um usa e o histórico das embalagens."""
    st.title("🗂️ Cadastro do estúdio")
    n_prod = motor._um("SELECT COUNT(*) FROM produtos WHERE COALESCE(ativo, 1) = 1")[0]
    n_proc = motor._um("SELECT COUNT(*) FROM procedimentos WHERE COALESCE(ativo, 1) = 1")[0]
    sem_receita = len(motor.procedimentos_sem_receita())
    c1, c2, c3 = st.columns(3)
    c1.metric("Produtos", n_prod)
    c2.metric("Procedimentos", n_proc)
    c3.metric("Procedimentos sem produtos", sem_receita)
    if motor.configuracao_completa():
        st.success("Tudo pronto! O chat já pode ser usado. Volte aqui quando quiser cadastrar algo novo ou "
                   "ajustar o que um procedimento usa.")
    a1, a2, a3, a4 = st.tabs(["Produtos", "Procedimentos", "O que cada procedimento usa", "Clientes"])
    with a1:
        aba_produtos(motor)
    with a2:
        aba_procedimentos(motor)
    with a3:
        aba_receitas(motor)
    with a4:
        aba_clientes(motor)


def tela_configuracao(motor):
    """Preferências do sistema: perfil e cores, formas de pagamento, despesas fixas e suporte."""
    st.title("⚙️ Configurações")
    a0, a1, a2 = st.tabs(["Perfil e aparência", "Formas de pagamento", "Suporte"])
    with a0:
        aba_perfil(motor)
    with a1:
        aba_formas_pagamento(motor)
    with a2:
        aba_suporte(motor)


PAGINAS = [("Agenda", "📅 Agenda"), ("Painel", "📊 Painel"), ("Estoque", "📦 Estoque"), ("Cadastro", "🗂️ Cadastro")]
# o Chat fica no menu lateral (botão largo), não na barra de cima


def _ir(pagina):
    S.pagina = pagina


def barra_superior():
    """Navegação no topo: Chat, Painel, Estoque e Cadastro com o nome; Configurações só com a engrenagem, à direita.
    A página aberta fica destacada."""
    # uma linha só: a logo (a marca) à esquerda; os botões agrupados à direita
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.space("stretch")
        for pagina, rotulo in PAGINAS:
            st.button(rotulo, key=f"nav_{pagina}", on_click=_ir, args=(pagina,), width="content",
                      type="primary" if S.pagina == pagina else "secondary")
        st.button("⚙️", key="nav_Configuração", on_click=_ir, args=("Configuração",), help="Configurações",
                  width="content", type="primary" if S.pagina == "Configuração" else "secondary")


# =====================================================================
# Montagem da página
# =====================================================================

with st.sidebar:
    cabecalho = st.container()
    banco = st.radio("Dados", list(BANCOS), key="banco", horizontal=False)
    if S.get("banco_anterior") != banco:     # trocou de banco: começa conversa nova
        zerar_conversa()
        S.banco_anterior = banco

    # No banco de demonstração, "hoje" fica fixo no último dia dos dados fictícios, para as
    # respostas baterem com os gabaritos dos testes em qualquer dia em que se teste.
    hoje = DATA_DEMO if BANCOS[banco] == CAMINHO_DEMO else None

conexao = conectar(BANCOS[banco])
criar_banco(conexao)
motor = Motor(conexao, hoje=hoje)
pronto = motor.configuracao_completa()
aplicar_tema(motor.preferencia("tema", "Claro"))
with cabecalho:                       # foto (maior, redonda e centralizada), estabelecimento e saudação
    import base64, html
    foto = motor.imagem("foto")
    nome_est = html.escape(motor.preferencia('estabelecimento') or 'Gestão do Estúdio')
    partes = []
    if foto:
        tipo = "image/png" if foto[:4] == b"\x89PNG" else "image/jpeg"
        partes.append(f"<img src='data:{tipo};base64,{base64.b64encode(foto).decode()}' "
                      f"style='width:140px;height:140px;border-radius:50%;object-fit:cover;"
                      f"box-shadow:0 2px 8px rgba(0,0,0,.15);margin-bottom:.6rem'>")
    else:
        partes.append("<div style='font-size:3rem;line-height:1;margin-bottom:.4rem'>💆</div>")
    partes.append(f"<div style='font-size:1.25rem;font-weight:700'>{nome_est}</div>")
    if motor.preferencia("nome"):
        partes.append(f"<div style='opacity:1;margin-top:.15rem'>{html.escape(saudacao(motor))}!</div>")
    st.markdown("<div style='text-align:center;margin-bottom:1rem'>" + "".join(partes) + "</div>",
                unsafe_allow_html=True)


def _ir_para_configuracao():
    S.pagina = "Cadastro"


if "pagina" not in S:
    S.pagina = "Chat"
if S.get("ir_para"):                  # o chat pediu para abrir outra tela ("vou atualizar o estoque")
    S.pagina = S.pop("ir_para")

with st.sidebar:
    st.divider()
    if S.pagina == "Chat":
        if st.button("🧹 Limpar conversa", width="stretch"):
            zerar_conversa()
            st.rerun()
        st.download_button("⬇️ Exportar conversa", exportar_conversa(motor, "").encode("utf-8"), width="stretch",
                           file_name=f"conversa_{datetime.now():%Y-%m-%d_%H%M}.md", mime="text/markdown",
                           disabled=len(S.historico) <= 1,
                           help="Baixa a conversa com o que a IA entendeu em cada mensagem (para análise de erros)")
    # o botão do Chat (largo), no lugar onde ficava a assinatura
    st.button("💬 Chat", key="nav_Chat", on_click=_ir, args=("Chat",), width="stretch",
              type="primary" if S.pagina == "Chat" else "secondary")
    # assinatura de quem desenvolveu: no rodapé do menu lateral
    _cor = (temas.TEMAS.get(motor.preferencia("tema", "Claro")) or {}).get("suave", "#565a6a")
    # o bloco do menu ocupa a altura da tela e a assinatura é empurrada para o fim dele
    st.markdown(f"<style>@import url('https://fonts.googleapis.com/css2?family=Dancing+Script:wght@500;700&display=swap');"
                f"[data-testid='stSidebarUserContent'] [data-testid='stVerticalBlock']:has(.assinatura-jvlp)"
                f"{{min-height:calc(100vh - 6.6rem);}}"
                f"[data-testid='stElementContainer']:has(.assinatura-jvlp){{margin-top:auto;}}"
                f".assinatura-jvlp{{text-align:center;font-family:'Dancing Script','Brush Script MT','Segoe Script',cursive;"
                f"font-size:1.05rem;color:{_cor};margin-bottom:0}}"
                f".assinatura-jvlp b{{font-weight:700;font-size:1.2rem}}</style>"
                f"<div class='assinatura-jvlp'>developed by <b>jvlp</b></div>", unsafe_allow_html=True)

# largura: o chat fica no centro (conversa larga cansa a leitura); painel, estoque e cadastro usam a tela toda
_largura = "1150px" if S.pagina == "Chat" else "1500px"
st.markdown("<style>[data-testid='stMainBlockContainer'], [data-testid='stBottomBlockContainer']{max-width:" + _largura +
            ";padding-left:2rem;padding-right:2rem;} [data-testid='stMainBlockContainer']{padding-top:3.2rem;}"
            "[data-testid='stSidebarContent']{padding-bottom:3rem;}</style>", unsafe_allow_html=True)
barra_superior()

if S.pagina == "Chat" and not pronto:
    st.title("💬 Chat do estúdio")
    if BANCOS[banco] == CAMINHO_DEMO:
        st.info("O banco de demonstração está vazio. No terminal, rode:\n\n"
                "`python -m banco.codigo.gerar_dados_ficticios`\n\ne depois recarregue a página.")
    else:
        st.info("Antes de usar o chat, cadastre os produtos, os procedimentos e o que cada procedimento usa.")
    st.button("Ir para o cadastro", on_click=_ir_para_configuracao, type="primary")
elif S.pagina == "Chat":
    tela_chat(motor)
elif S.pagina == "Painel":
    tela_painel(motor)
elif S.pagina == "Agenda":
    tela_agenda(motor)
elif S.pagina == "Estoque":
    tela_inventario(motor)
elif S.pagina == "Cadastro":
    tela_cadastro(motor)
else:
    tela_configuracao(motor)
