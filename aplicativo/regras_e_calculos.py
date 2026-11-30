"""
regras_e_calculos.py - Motor de regras do sistema.

Recebe o que a IA entendeu da mensagem (um dicionário) e:
  1. prepara: resolve nomes e datas e verifica se ficou tudo claro
     (se não ficou, devolve perguntas em vez de chutar);
  2. executa: só depois da confirmação da dona, grava no banco e aplica
     as regras de estoque (potes, custo médio, ajustes);
  3. consulta: calcula respostas sem alterar nada.

Não usa IA: é Python e SQL puros, então os resultados são exatos.

Fluxo esperado no app:
    prep = motor.preparar(acao)
    while prep.perguntas:                 # verificação de clareza
        acao.update(resposta_da_dona)     # ex.: {"procedimento_id": 2}
        prep = motor.preparar(acao)
    if dona_confirmou(prep.resumo):       # confirmação
        resultado = motor.executar(prep)
"""

import calendar
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, date, timedelta
from difflib import SequenceMatcher

from banco.codigo.banco_de_dados import normalizar as norm

# ---------------------------------------------------------------
# Texto, datas e períodos
# ---------------------------------------------------------------
def similaridade(a, b):
    return SequenceMatcher(None, a, b).ratio()


DIAS_SEMANA = {"segunda": 0, "terca": 1, "quarta": 2, "quinta": 3, "sexta": 4, "sabado": 5, "domingo": 6}
MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6, "julho": 7,
         "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}


def _palavras(t):
    return set(t.replace("hj", "hoje").split())


DIAS_NOMES = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
DIAS_DA_SEMANA = {"segunda": 0, "seg": 0, "terca": 1, "ter": 1, "quarta": 2, "qua": 2, "quinta": 3, "qui": 3,
                  "sexta": 4, "sex": 4, "sabado": 5, "sab": 5, "domingo": 6, "dom": 6}


def resolver_data_futura(texto, hoje):
    """Data de um AGENDAMENTO (olha para a frente): 'quinta' = a próxima quinta; 'dia 5' = o próximo dia 5;
    'amanhã', 'depois de amanhã', '15/10'. Não entendeu → None."""
    t = norm(texto) or ""
    if not t:
        return None
    if "depois de amanha" in t:
        return hoje + timedelta(days=2)
    if "amanha" in t:
        return hoje + timedelta(days=1)
    if re.search(r"\bhoje\b", t):
        return hoje
    for nome, dia in DIAS_DA_SEMANA.items():
        if re.search(rf"\b{nome}\b", t):
            delta = (dia - hoje.weekday()) % 7
            delta = delta or 7                                   # "quinta" dita numa quinta = a da semana que vem
            return hoje + timedelta(days=delta)
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b", str(texto))    # o texto original (com a barra)
    if m:
        dia, mes = int(m.group(1)), int(m.group(2))
        ano = int(m.group(3)) if m.group(3) else hoje.year
        ano = ano + 2000 if ano < 100 else ano
        try:
            d = date(ano, mes, dia)
        except ValueError:
            return None
        return d if m.group(3) or d >= hoje else date(ano + 1, mes, dia)
    m = re.search(r"\bdia (\d{1,2})\b", t)
    if m:
        dia = int(m.group(1))
        ano, mes = hoje.year, hoje.month
        for _ in range(3):
            if dia <= calendar.monthrange(ano, mes)[1] and date(ano, mes, dia) >= hoje:
                return date(ano, mes, dia)
            ano, mes = _somar_meses(ano, mes, 1)
        return None
    return resolver_data(texto, hoje)


def resolver_hora(texto):
    """'14h', '14:30', 'às 9', '2 da tarde', 'meio-dia' → 'HH:MM'. Não entendeu → None."""
    t = str(texto or "").lower().replace("à", "a").replace("á", "a")      # o original: a normalização tira o ':
    if not t:
        return None
    if "meio dia" in t or "meio-dia" in t or "meiodia" in t:
        return "12:00"
    m = re.search(r"\b(\d{1,2})\s*(?:h|:|horas?\b)\s*(\d{2})?", t) or re.search(r"\b(?:as|a)\s+(\d{1,2})(?:[:h](\d{2}))?\b", t) \
        or re.search(r"\b(\d{1,2})(?::(\d{2}))?\s+(?:da|de)\s+(?:manh|tarde|noite)", t) \
        or re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?\s*", t)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if ("tarde" in t or "noite" in t) and h < 12:
        h += 12
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return f"{h:02d}:{mi:02d}"


def resolver_data(texto, hoje):
    """Converte 'hoje', 'ontem', 'sexta', '15/09'... em date. Sem texto → hoje. Não entendeu → None."""
    if texto is None or not str(texto).strip():
        return hoje
    m = re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", str(texto))
    if m:
        d, mes, ano = int(m.group(1)), int(m.group(2)), m.group(3)
        ano = int(ano) + (2000 if ano and len(ano) == 2 else 0) if ano else hoje.year
        try:
            return date(ano, mes, d)
        except ValueError:
            return None
    t = norm(texto) or ""
    p = _palavras(t)
    if "anteontem" in p:
        return hoje - timedelta(days=2)
    if "ontem" in p:
        return hoje - timedelta(days=1)
    if "hoje" in p:
        return hoje
    for nome, wd in DIAS_SEMANA.items():
        if nome in p:  # ocorrência mais recente (inclui hoje)
            return hoje - timedelta(days=(hoje.weekday() - wd) % 7)
    return None


def _pagto(forma, parcelas):
    """'crédito 4x', 'pix', 'débito'... para mostrar nas listas."""
    nomes = {"credito": "crédito", "debito": "débito", "pix": "pix", "dinheiro": "dinheiro", "boleto": "boleto"}
    if not forma:
        return "-"
    txt = nomes.get(forma, forma)
    return f"{txt} {parcelas}x" if forma == "credito" and (parcelas or 1) > 1 else txt


def pelo_som(texto):
    """Aproxima a escrita da pronúncia, para nomes em inglês escritos 'de ouvido'
    ('peeling' e 'piling', 'spa' e 'ispa', 'botox' e 'botoxi')."""
    t = norm(texto) or ""
    for de, para in (("ee", "i"), ("ea", "i"), ("oo", "u"), ("ll", "l"), ("ph", "f"), ("th", "t"), ("sh", "x"),
                     ("ck", "k"), ("y", "i"), ("w", "u"), ("ss", "s"), ("nn", "n"), ("mm", "m"), ("tt", "t")):
        t = t.replace(de, para)
    t = re.sub(r"(?<=[bcdfgkpt])i\b", "", t)          # "botoxi" -> "botox", "stripi" -> "strip"
    t = re.sub(r"\bi(?=s[bcdfgkpt])", "", t)          # "ispa" -> "spa"
    return t


def nome_valido(nome):
    """Parece nome de gente? Recusa pergunta, número e frase comprida ('registrou em 4x?')."""
    n = str(nome or "").strip()
    if not n or "?" in n or re.search(r"\d", n) or len(n.split()) > 5:
        return False
    primeira = (norm(n) or "").split()[0]
    return primeira not in {"registrou", "registra", "qual", "quanto", "quantos", "como", "foi", "nao", "sim",
                            "cancela", "cancelar", "e", "mas", "porque", "por", "o", "a", "os", "as", "isso"}


def _somar_data_meses(dia, n):
    """A mesma data n meses depois (31/01 + 1 mês = 28/02)."""
    ano, mes = _somar_meses(dia.year, dia.month, n)
    return date(ano, mes, min(dia.day, calendar.monthrange(ano, mes)[1]))


def _mes(ano, mes):
    return date(ano, mes, 1), date(ano, mes, calendar.monthrange(ano, mes)[1])


NOMES_MES = {n: m for m, n in MESES.items()}
NOMES_MES[3] = "março"
NUMEROS = {"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6,
           "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "quinze": 15,
           "vinte": 20, "trinta": 30, "sessenta": 60, "noventa": 90}
TODO_HISTORICO = ("desde o comeco", "desde o inicio", "desde sempre", "desde que comecei", "no total",
                  "ate hoje", "ate agora", "todo o periodo", "todo periodo", "o historico", "tudo")


def _somar_meses(ano, mes, n):
    """(ano, mes) deslocado n meses (n pode ser negativo)."""
    total = ano * 12 + (mes - 1) + n
    return total // 12, total % 12 + 1


def descrever_periodo(ini, fim):
    """Período por extenso: 'setembro de 2026', 'de março a agosto de 2026', 'de 14/09 a 20/09/2026'."""
    if ini is None and fim is None:
        return "todo o histórico"
    if ini == fim:
        return f"{ini:%d/%m/%Y}"
    mes_inteiro_ini = ini.day == 1
    mes_inteiro_fim = fim.day == calendar.monthrange(fim.year, fim.month)[1]
    if mes_inteiro_ini and mes_inteiro_fim:
        if (ini.year, ini.month) == (fim.year, fim.month):
            return f"{NOMES_MES[ini.month]} de {ini.year}"
        if ini.month == 1 and fim.month == 12 and ini.year == fim.year:
            return f"{ini.year}"
        if ini.year == fim.year:
            return f"de {NOMES_MES[ini.month]} a {NOMES_MES[fim.month]} de {fim.year}"
        return f"de {NOMES_MES[ini.month]} de {ini.year} a {NOMES_MES[fim.month]} de {fim.year}"
    if ini.year == fim.year:
        return f"de {ini:%d/%m} a {fim:%d/%m/%Y}"
    return f"de {ini:%d/%m/%Y} a {fim:%d/%m/%Y}"


def _ano_do_mes(mes, texto_ano, hoje):
    """Mês sem ano: o mais recente que já começou (em setembro, 'dezembro' é o do ano passado)."""
    if texto_ano:
        return int(texto_ano)
    return hoje.year if mes <= hoje.month else hoje.year - 1


def _trocar_numeros(t):
    """'ultimos quatro meses' -> 'ultimos 4 meses' (só logo depois de 'últimos', para 'dez' não virar 10
    em 'faturei em dez')."""
    return re.sub(r"\b(ultim[oa]s?) (\w+)\b",
                  lambda m: f"{m.group(1)} {NUMEROS.get(m.group(2), m.group(2))}", t)


def resolver_periodo(texto, hoje):
    """Retorna (inicio, fim, descricao). Sem texto → todo o histórico. Não entendeu → None.

    Regras combinadas com a dona:
      'últimos N meses'  = os N meses COMPLETOS antes do mês atual (em setembro, 4 meses = maio a agosto)
      'último mês'       = o mês anterior (igual a 'mês passado')
      'de março até agosto', 'entre março e agosto', 'desde março' → intervalo de meses
      'desde o começo', 'até hoje', 'no total' → todo o histórico
    """
    if texto is None or not str(texto).strip():
        return None, None, "todo o histórico"
    t = _trocar_numeros(norm(texto) or "")
    t = re.sub(r"\bmeses\b", "mes", t)
    p = _palavras(t)

    def pronto(ini, fim, rotulo=None):
        desc = descrever_periodo(ini, fim)
        return ini, fim, f"{rotulo} ({desc})" if rotulo else desc

    # 1) datas escritas: "de 01/09 a 15/09", "15/09"
    datas = re.findall(r"\d{1,2}/\d{1,2}(?:/\d{2,4})?", str(texto))
    if datas:
        ds = [resolver_data(x, hoje) for x in datas[:2]]
        if None in ds:
            return None
        ini, fim = (min(ds), max(ds)) if len(ds) == 2 else (ds[0], ds[0])
        return pronto(ini, fim)
    # "do dia 1 ao dia 15" (mês atual)
    m = re.search(r"dia (\d{1,2}) (?:ao|ate|a) (?:dia )?(\d{1,2})", t)
    if m:
        try:
            ini, fim = date(hoje.year, hoje.month, int(m.group(1))), date(hoje.year, hoje.month, int(m.group(2)))
        except ValueError:
            return None
        return pronto(min(ini, fim), max(ini, fim))

    # 2) intervalo de meses: "de marco ate agosto", "entre marco e agosto", "desde marco"
    achados = [(i, MESES[w]) for i, w in enumerate(t.split()) if w in MESES]
    anos = re.findall(r"20\d{2}", t)
    if len(achados) >= 2:
        m1, m2 = achados[0][1], achados[1][1]
        ano2 = _ano_do_mes(m2, anos[-1] if anos else None, hoje)
        ano1 = int(anos[0]) if len(anos) >= 2 else (ano2 if m1 <= m2 else ano2 - 1)
        return pronto(_mes(ano1, m1)[0], _mes(ano2, m2)[1])
    if len(achados) == 1 and re.search(r"\b(desde|a partir de)\b|\bate (hoje|agora)\b", t):
        m1 = achados[0][1]
        ini = _mes(_ano_do_mes(m1, anos[0] if anos else None, hoje), m1)[0]
        return ini, hoje, f"de {NOMES_MES[m1]} de {ini.year} até hoje ({hoje:%d/%m/%Y})"

    # "do último mês até esse", "do mês passado até agora": do começo do mês passado até hoje
    if re.search(r"\b(ultimo|passado|anterior)\b.*\bmes\b.*\bate\b|\bmes (passado|anterior)\b.*\bate\b", t) and \
            re.search(r"\bate (esse|este|agora|hoje|o atual)\b", t):
        ano, mes = _somar_meses(hoje.year, hoje.month, -1)
        ini = _mes(ano, mes)[0]
        return ini, hoje, f"de {NOMES_MES[mes]} de {ano} até hoje ({hoje:%d/%m/%Y})"

    # 3) todo o histórico
    if any(f in t for f in TODO_HISTORICO) or p & {"sempre", "historico", "geral"}:
        return None, None, "todo o histórico"

    if "hoje" in p:
        return pronto(hoje, hoje, "hoje")
    if "anteontem" in p:
        d = hoje - timedelta(days=2)
        return pronto(d, d, "anteontem")
    if "ontem" in p:
        d = hoje - timedelta(days=1)
        return pronto(d, d, "ontem")

    # 4) "últimos N dias / semanas / meses / anos"
    m = re.search(r"ultim[oa]s? (\d+) (dias?|semanas?|mes|anos?)", t)
    if m:
        n, un = int(m.group(1)), m.group(2)
        if un.startswith("dia"):
            return pronto(hoje - timedelta(days=n - 1), hoje, f"últimos {n} dias")
        if un.startswith("semana"):
            seg = hoje - timedelta(days=hoje.weekday())
            return pronto(seg - timedelta(days=7 * n), seg - timedelta(days=1), f"últimas {n} semanas")
        if un == "mes":
            a1, m1 = _somar_meses(hoje.year, hoje.month, -n)
            a2, m2 = _somar_meses(hoje.year, hoje.month, -1)
            return pronto(_mes(a1, m1)[0], _mes(a2, m2)[1])
        return pronto(date(hoje.year - n, 1, 1), date(hoje.year - 1, 12, 31))
    if re.search(r"\bultim[oa] (semana|mes|ano)\b", t):
        p = p | {"passado", "passada"}

    # futuro: "mês que vem", "próximo mês", "semana que vem", "ano que vem" (para parcelas a pagar/receber)
    if re.search(r"\b(que vem|proxim[oa])\b", t):
        if "semana" in p:
            seg = hoje - timedelta(days=hoje.weekday()) + timedelta(days=7)
            return pronto(seg, seg + timedelta(days=6), "semana que vem")
        if "ano" in p:
            return pronto(date(hoje.year + 1, 1, 1), date(hoje.year + 1, 12, 31))
        ano, mes = _somar_meses(hoje.year, hoje.month, 1)
        return pronto(*_mes(ano, mes))
    if "semana" in p:
        seg = hoje - timedelta(days=hoje.weekday())
        if p & {"passada", "passado"}:
            ini = seg - timedelta(days=7)
            return pronto(ini, ini + timedelta(days=6), "semana passada")
        return pronto(seg, seg + timedelta(days=6), "esta semana")
    if "mes" in p:
        if p & {"passado", "anterior"}:
            ano, mes = _somar_meses(hoje.year, hoje.month, -1)
            return pronto(*_mes(ano, mes))
        return pronto(*_mes(hoje.year, hoje.month))
    if "ano" in p:
        ano = hoje.year - 1 if p & {"passado", "anterior"} else hoje.year
        return pronto(date(ano, 1, 1), date(ano, 12, 31))
    if len(achados) == 1:
        mes = achados[0][1]
        return pronto(*_mes(_ano_do_mes(mes, anos[0] if anos else None, hoje), mes))
    if anos:
        ano = int(anos[0])
        return pronto(date(ano, 1, 1), date(ano, 12, 31))
    return None


# ---------------------------------------------------------------
# Motor de regras
# ---------------------------------------------------------------

INTENTS_REGISTRO = {"registrar_venda", "registrar_compra", "registrar_despesa",
                    "registrar_perda", "registrar_fim_pote", "registrar_contagem", "registrar_venda_produto",
                    "registrar_combo", "configurar_taxa", "alterar_cadastro", "corrigir_registro",
                    "registrar_antecipacao", "configurar_cartao", "configurar_despesa_fixa",
                    "registrar_agendamento", "atualizar_agendamento"}
INTENTS_CONSULTA = {"consulta_financeiro", "consulta_estoque", "consulta_lucratividade", "consulta_clientes",
                    "consulta_simulacao"}
PALAVRAS_EMBALAGEM = {"pote", "frasco", "caixa", "pacote", "bisnaga", "embalagem", "vidro", "potes",
                      "frascos", "caixas", "pacotes", "bisnagas", "embalagens"}


def brl(v):
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


FEMININOS = {"bisnaga", "caixa", "embalagem", "lata"}


def art(tipo_embalagem):
    """Artigo certo para a embalagem: 'o frasco', 'a bisnaga'."""
    return "a" if tipo_embalagem in FEMININOS else "o"


def _fmt(q):
    return f"{q:g}".replace(".", ",")


@dataclass
class Pergunta:
    campo: str
    texto: str
    opcoes: list = field(default_factory=list)   # [{"rotulo": str, "valor": dict para acao.update}]


@dataclass
class Preparacao:
    intent: str
    acao: dict
    dados: dict = field(default_factory=dict)
    perguntas: list = field(default_factory=list)
    resumo: str | None = None
    avisos: list = field(default_factory=list)

    @property
    def pronta(self):
        return not self.perguntas


@dataclass
class Execucao:
    mensagem: str
    alertas: list = field(default_factory=list)
    perguntas_pote: list = field(default_factory=list)   # [{"pote_id", "produto", "texto"}]
    sugestoes: list = field(default_factory=list)        # calibração de receita


class Motor:
    def __init__(self, conn, hoje=None):
        self.conn = conn
        self._hoje = hoje

    # ------------------------------------------------------------------ utilitários
    def hoje(self):
        return self._hoje or date.today()

    def cfg(self, chave):
        return self.conn.execute("SELECT valor FROM configuracao WHERE chave = ?", (chave,)).fetchone()[0]

    def _um(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()

    def _todos(self, sql, *args):
        return self.conn.execute(sql, args).fetchall()

    def produto(self, produto_id):
        return self._um("SELECT * FROM produtos WHERE id = ?", produto_id)

    def procedimento(self, proc_id):
        return self._um("SELECT * FROM procedimentos WHERE id = ?", proc_id)

    def _plausivel(self, valor, referencia):
        if not referencia:
            return True
        r = valor / referencia
        return self.cfg("plausivel_min") <= r <= self.cfg("plausivel_max")

    # ------------------------------------------------------------------ resolução de nomes
    def candidatos(self, tipo, termo):
        """Ids que casam com o termo: exato pelos apelidos; senão, o mais parecido (erro de digitação).

        Mais de um id = termo ambíguo (ex.: 'derma', 'sabonete') → o motor pergunta.
        """
        t = norm(termo)
        if not t:
            return []
        tabela = "produtos" if tipo == "produto" else "procedimentos"
        linhas = self._todos(f"SELECT a.termo_norm, a.referencia_id FROM apelidos a JOIN {tabela} x ON x.id = a.referencia_id "
                             f"WHERE a.tipo = ? AND COALESCE(x.ativo, 1) = 1", tipo)       # arquivados não são achados
        exatos = sorted({l["referencia_id"] for l in linhas if l["termo_norm"] == t})
        if exatos:
            return exatos
        # plural: "séruns" -> "sérum", "loções" -> "loção", "pincéis" -> "pincel", "luvas" -> "luva"
        for fim, troca in (("ns", "m"), ("oes", "ao"), ("aes", "ao"), ("eis", "el"), ("is", "l"), ("es", ""), ("s", "")):
            palavras = t.split()
            if palavras and palavras[0].endswith(fim) and len(palavras[0]) > len(fim) + 2:
                singular = " ".join([palavras[0][: -len(fim)] + troca] + palavras[1:])
                achados = sorted({l["referencia_id"] for l in linhas if l["termo_norm"] == singular})
                if achados:
                    return achados
        # "toxina de 100U", "gel 500ml": tira o tamanho da embalagem e tenta de novo
        sem_tamanho = re.sub(r"\b(de |com )?\d+ ?(u|ui|ml|g|gr|mg|un|unidades?)\b", " ", t)
        sem_tamanho = re.sub(r"\s+", " ", sem_tamanho).strip()
        if sem_tamanho and sem_tamanho != t:
            return self.candidatos(tipo, sem_tamanho)
        notas = {}
        for l in linhas:
            # compara também pelo som: "piling" = "peeling", "botoxi" = "botox" (termos em inglês escritos como se fala)
            s = max(similaridade(t, l["termo_norm"]), similaridade(pelo_som(t), pelo_som(l["termo_norm"])))
            notas[l["referencia_id"]] = max(notas.get(l["referencia_id"], 0), s)
        melhor = max(notas.values(), default=0)
        if melhor < self.cfg("similaridade_minima"):
            return []
        return sorted(i for i, s in notas.items() if s >= melhor - 0.03)

    def _escolher(self, prep, tipo, campo_id):
        """Resolve procedimento/produto da ação; se houver dúvida, adiciona uma pergunta."""
        tabela = "procedimentos" if tipo == "procedimento" else "produtos"
        acao = prep.acao
        if acao.get(campo_id):
            return self._um(f"SELECT * FROM {tabela} WHERE id = ?", acao[campo_id])
        termo = acao.get(tipo)
        todos = self._todos(f"SELECT id, nome FROM {tabela} ORDER BY id")
        if not termo:
            prep.perguntas.append(Pergunta(campo_id, f"Qual {tipo}?",
                                           [{"rotulo": r["nome"], "valor": {campo_id: r["id"]}} for r in todos]))
            return None
        ids = self.candidatos(tipo, termo)
        if len(ids) == 1:
            return self._um(f"SELECT * FROM {tabela} WHERE id = ?", ids[0])
        if ids:
            nomes = [self._um(f"SELECT nome FROM {tabela} WHERE id = ?", i)["nome"] for i in ids]
            prep.perguntas.append(Pergunta(
                campo_id, f"'{termo}' pode ser {' ou '.join(nomes)}. Qual foi?",
                [{"rotulo": n, "valor": {campo_id: i}} for n, i in zip(nomes, ids)]))
        else:
            opcoes = [{"rotulo": r["nome"], "valor": {campo_id: r["id"]}} for r in todos]
            texto = f"Não encontrei '{termo}' no cadastro. Qual {tipo} é?"
            if tipo == "produto" and prep.intent == "registrar_compra":
                opcoes.insert(0, {"rotulo": "➕ É um produto novo", "valor": {"produto_novo": True}})
                opcoes.insert(1, {"rotulo": "💸 É uma despesa (limpeza, escritório...)", "valor": {"virar_despesa": True}})
                texto = (f"Não encontrei '{termo}' no cadastro. É um produto usado nos procedimentos (novo ou "
                         f"um destes) ou é uma despesa, como material de limpeza?")
            prep.perguntas.append(Pergunta(campo_id, texto, opcoes))
        return None

    def _escolher_cliente(self, prep):
        acao = prep.acao
        if acao.get("cliente_id"):
            c = self._um("SELECT * FROM clientes WHERE id = ?", acao["cliente_id"])
            return {"id": c["id"], "nome": c["nome"], "nova": False}
        nome = acao.get("cliente")
        if not nome:
            prep.perguntas.append(Pergunta("cliente", "Qual o nome da cliente?"))
            return None
        if not nome_valido(nome):
            # "registrou em 4x?" respondido no lugar do nome já virou cliente: não pode mais
            prep.perguntas.append(Pergunta("cliente", f"'{nome.strip()}' não parece um nome. Qual o nome da cliente?"))
            return None
        if acao.get("cliente_nova"):
            return {"id": None, "nome": nome.strip().title(), "nova": True}
        n = norm(nome)
        linhas = self._todos("SELECT * FROM clientes")
        achados = [c for c in linhas if c["nome_norm"] == n] or \
                  [c for c in linhas if c["nome_norm"].split()[0] == n]
        if len(achados) == 1:
            return {"id": achados[0]["id"], "nome": achados[0]["nome"], "nova": False}
        if len(achados) > 1:
            prep.perguntas.append(Pergunta(
                "cliente_id", f"Tenho mais de uma cliente '{nome}'. Qual delas?",
                [{"rotulo": c["nome"], "valor": {"cliente_id": c["id"]}} for c in achados]
                + [{"rotulo": "Outra (cliente nova)", "valor": {"cliente_nova": True}}]))
            return None
        return {"id": None, "nome": nome.strip().title(), "nova": True}

    def _data(self, prep):
        d = resolver_data(prep.acao.get("data_texto"), self.hoje())
        if d is None:
            prep.perguntas.append(Pergunta("data_texto", f"Não entendi a data '{prep.acao.get('data_texto')}'. "
                                                         "Quando foi? (ex.: hoje, ontem, 15/09)"))
        return d

    # ------------------------------------------------------------------ estoque
    def pote_aberto(self, produto_id):
        return self._um("SELECT * FROM potes WHERE produto_id = ? AND status = 'aberto'", produto_id)

    # --- embalagens fechadas de tamanho diferente do padrão (o sérum que era de 50 ml e veio de 80 ml)
    @staticmethod
    def _diferentes(prod):
        """Tamanhos das embalagens fechadas que não são do tamanho padrão do cadastro."""
        try:
            return [float(x) for x in json.loads(prod["fechadas_diferentes"] or "[]")]
        except (KeyError, IndexError, TypeError, ValueError):
            return []

    def _tamanhos_fechadas(self, prod):
        """O tamanho de cada embalagem fechada: as diferentes primeiro, depois as do tamanho padrão."""
        dif = self._diferentes(prod)
        return dif + [prod["tamanho_embalagem"]] * max(prod["embalagens_fechadas"] - len(dif), 0)

    def _guardar_fechadas(self, produto_id, tamanhos, padrao):
        """Grava as fechadas a partir da lista de tamanhos (conta + as que são diferentes do padrão)."""
        dif = [x for x in tamanhos if abs(x - padrao) > 1e-9]
        self.conn.execute("UPDATE produtos SET embalagens_fechadas = ?, fechadas_diferentes = ? WHERE id = ?",
                          (len(tamanhos), json.dumps(dif) if dif else None, produto_id))

    def _tirar_fechadas(self, prod, n):
        """Tira n embalagens fechadas (as do tamanho padrão primeiro). Retorna os tamanhos tirados."""
        tam = self._tamanhos_fechadas(prod)
        padrao = [x for x in tam if abs(x - prod["tamanho_embalagem"]) <= 1e-9]
        outras = [x for x in tam if abs(x - prod["tamanho_embalagem"]) > 1e-9]
        tirados = []
        for _ in range(min(n, len(tam))):
            tirados.append(padrao.pop() if padrao else outras.pop(0))
        self._guardar_fechadas(prod["id"], outras + padrao, prod["tamanho_embalagem"])
        return tirados

    def _abrir_pote(self, prod, data):
        """Tira uma embalagem fechada e cria o pote aberto. Retorna o pote ou None se não houver.
        Abre primeiro as de tamanho diferente (normalmente as mais antigas, de antes da troca de tamanho)."""
        if prod["embalagens_fechadas"] < 1:
            return None
        tamanhos = self._tamanhos_fechadas(prod)
        capacidade = tamanhos.pop(0)
        self._guardar_fechadas(prod["id"], tamanhos, prod["tamanho_embalagem"])
        cur = self.conn.execute(
            "INSERT INTO potes (produto_id, capacidade, limite_proxima_pergunta, status, data_abertura) "
            "VALUES (?, ?, ?, 'aberto', ?)",
            (prod["id"], capacidade, capacidade, data.isoformat()))
        return self._um("SELECT * FROM potes WHERE id = ?", cur.lastrowid)

    def estoque_base(self, prod, limitar=True):
        """Quantidade estimada em unidades base. limitar=False não corta o pote aberto em zero."""
        if prod["controle"] == "unidade":
            return prod["quantidade_em_estoque"]
        pote = self.pote_aberto(prod["id"])
        resto = (pote["capacidade"] - pote["consumo_estimado"]) if pote else 0
        if limitar:
            resto = max(resto, 0)
        return sum(self._tamanhos_fechadas(prod)) + resto

    def _mov(self, produto_id, tipo, quantidade, valor, data, motivo=None, venda_id=None, pote_id=None):
        return self.conn.execute(
            "INSERT INTO movimentacoes_estoque (produto_id, tipo, quantidade, valor, motivo, venda_id, pote_id, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (produto_id, tipo, quantidade, round(valor, 4), motivo, venda_id, pote_id, data.isoformat()))

    def _qtd_base(self, prod, quantidade, unidade, padrao):
        """Converte quantidade+unidade em unidades base.

        padrao = 'embalagem' ou 'base': como interpretar quando a unidade não foi dita.
        Retorna (qtd_base, 'embalagem'|'base') ou None se a unidade não for reconhecida.
        """
        u = norm(unidade)
        base = norm(prod["unidade"])
        if u is None:
            modo = padrao
        elif u in PALAVRAS_EMBALAGEM or u == norm(prod["tipo_embalagem"]):
            modo = "embalagem"
        elif u == base or (base == "un" and u in {"un", "unidade", "unidades"}) or \
                (base == "u" and u in {"u", "unidades", "unidade"}):
            modo = "base"
        else:
            return None
        fator = prod["tamanho_embalagem"] if modo == "embalagem" else 1
        return quantidade * fator, modo

    def registrar_saldo_inicial(self, produto_nome, custo_embalagem, embalagens_fechadas=0,
                                fracao_aberta=None, quantidade_unidades=None, data=None):
        """Configuração inicial: o que já existe na prateleira. Define estoque e custo, NÃO mexe no caixa.

        Produto 'pote': embalagens_fechadas + (opcional) fração restante do pote aberto (0–1).
        Produto 'unidade': quantidade_unidades (em unidades base, ex.: 80 luvas).
        """
        data = data or self.hoje()
        prod = self._um("SELECT * FROM produtos WHERE nome = ?", produto_nome)
        custo_unit = custo_embalagem / prod["tamanho_embalagem"]
        self.conn.execute("UPDATE produtos SET custo_medio_unit = ? WHERE id = ?", (custo_unit, prod["id"]))
        if prod["controle"] == "unidade":
            total = quantidade_unidades or 0
            self.conn.execute("UPDATE produtos SET quantidade_em_estoque = ? WHERE id = ?", (total, prod["id"]))
            pote_id = None
        else:
            if quantidade_unidades:          # "tenho 230 luvas": 2 caixas fechadas + uma aberta com 30
                tam = prod["tamanho_embalagem"]
                embalagens_fechadas = int(quantidade_unidades // tam)
                resto = quantidade_unidades - embalagens_fechadas * tam
                fracao_aberta = resto / tam if resto > 1e-9 else None
            self.conn.execute("UPDATE produtos SET embalagens_fechadas = ? WHERE id = ?",
                              (embalagens_fechadas, prod["id"]))
            total = embalagens_fechadas * prod["tamanho_embalagem"]
            pote_id = None
            if fracao_aberta:
                cap = prod["tamanho_embalagem"]
                # pote já aberto antes do sistema: o consumo anterior é suposição, fica fora da calibração
                cur = self.conn.execute(
                    "INSERT INTO potes (produto_id, capacidade, consumo_estimado, limite_proxima_pergunta, "
                    "status, data_abertura, usado_em_calibracao) VALUES (?, ?, ?, ?, 'aberto', ?, 1)",
                    (prod["id"], cap, cap * (1 - fracao_aberta), cap, data.isoformat()))
                pote_id = cur.lastrowid
                total += cap * fracao_aberta
        if total > 0:
            self._mov(prod["id"], "saldo_inicial", total, total * custo_unit, data, pote_id=pote_id)
        self.conn.commit()

    # ------------------------------------------------------------------ configuração inicial (cadastro)
    @staticmethod
    def unidade_padrao(unidade):
        """Normaliza a unidade: 'ML' -> 'ml', 'unidades' -> 'un', 'u' -> 'U'."""
        u = norm(unidade) or ""
        return {"ml": "ml", "g": "g", "gr": "g", "gramas": "g", "u": "U", "ui": "U",
                "un": "un", "unidade": "un", "unidades": "un"}.get(u)

    def cadastrar_produto(self, nome, unidade, tipo_embalagem, tamanho_embalagem, preco_embalagem=0,
                          embalagens_fechadas=0, fracao_aberta=None, unidades_avulsas=0, apelidos=()):
        """Cadastra um produto e já registra o que existe dele na prateleira (saldo inicial).

        O controle é deduzido pela unidade: ml, g e U (toxina) = 'pote'; un = 'unidade'.
        Produto sem nada na prateleira (fechadas = 0 e sem aberto) entra com estoque zero:
        o custo passa a ser o da primeira compra.
        """
        nome = (nome or "").strip()
        un = self.unidade_padrao(unidade)
        erros = []
        if not nome:
            erros.append("o nome do produto")
        elif self._um("SELECT 1 FROM produtos WHERE lower(nome) = lower(?)", nome):
            erros.append(f"um nome diferente ('{nome}' já está cadastrado)")
        if un is None:
            erros.append("a unidade (ml, g, U ou un)")
        if not tamanho_embalagem or float(tamanho_embalagem) <= 0:
            erros.append("o tamanho da embalagem")
        if preco_embalagem is None or float(preco_embalagem) < 0:
            erros.append("o preço da embalagem")
        if fracao_aberta is not None and not 0 < float(fracao_aberta) <= 1:
            erros.append("quanto resta do pote aberto (entre 0 e 1)")
        if erros:
            raise ValueError("Falta informar ou corrigir: " + ", ".join(erros) + ".")
        # item avulso (embalagem de 1 unidade) é contado um a um; o resto é controlado por embalagem,
        # e cada embalagem aberta vira um registro de quanto durou (caixa de luvas, frasco de gel...)
        controle = "unidade" if un == "un" and float(tamanho_embalagem) == 1 else "pote"
        cur = self.conn.execute(
            "INSERT INTO produtos (nome, unidade, tipo_embalagem, tamanho_embalagem, controle) VALUES (?, ?, ?, ?, ?)",
            (nome, un, (tipo_embalagem or "embalagem").strip().lower(), float(tamanho_embalagem), controle))
        self._gravar_apelidos("produto", cur.lastrowid, [nome, *apelidos])
        tam = float(tamanho_embalagem)
        if controle == "unidade" or un == "un":
            self.registrar_saldo_inicial(nome, float(preco_embalagem),
                                         quantidade_unidades=int(embalagens_fechadas or 0) * tam + float(unidades_avulsas or 0))
        else:
            self.registrar_saldo_inicial(nome, float(preco_embalagem), embalagens_fechadas=int(embalagens_fechadas or 0),
                                         fracao_aberta=float(fracao_aberta) if fracao_aberta else None)
        return cur.lastrowid

    def cadastrar_procedimento(self, nome, preco, exige_quantidade=False, apelidos=(), produtos=None):
        """Cadastra o procedimento. Na tela, `produtos` é obrigatório: o que ele usa, com a quantidade
        por atendimento ([{'produto_id', 'quantidade', 'variavel'}]); sem isso o estoque e o lucro ficam errados."""
        nome = (nome or "").strip()
        if not nome:
            raise ValueError("Falta informar o nome do procedimento.")
        if produtos is not None:
            produtos = [x for x in produtos if x.get("produto_id") and x.get("quantidade")]
            if not produtos:
                raise ValueError("Informe pelo menos um produto que o procedimento usa, com a quantidade.")
            if any(float(x["quantidade"]) <= 0 for x in produtos):
                raise ValueError("A quantidade de cada produto precisa ser maior que zero.")
        if self._um("SELECT 1 FROM procedimentos WHERE lower(nome) = lower(?)", nome):
            raise ValueError(f"O procedimento '{nome}' já está cadastrado.")
        if preco is None or float(preco) < 0:
            raise ValueError("Falta informar o preço do procedimento.")
        cur = self.conn.execute("INSERT INTO procedimentos (nome, preco_padrao, exige_quantidade) VALUES (?, ?, ?)",
                                (nome, float(preco), int(bool(exige_quantidade))))
        proc_id = cur.lastrowid
        self._gravar_apelidos("procedimento", proc_id, [nome, *apelidos])
        for x in produtos or []:
            self.conn.execute("INSERT INTO receita_procedimento (procedimento_id, produto_id, quantidade, variavel) "
                              "VALUES (?, ?, ?, ?)", (proc_id, x["produto_id"], float(x["quantidade"]),
                                                      int(bool(x.get("variavel")))))
        self.conn.commit()
        return proc_id

    def adicionar_a_receita(self, procedimento_id, produto_id, quantidade, variavel=False):
        """Põe um produto na receita do procedimento (ou troca a quantidade, se já estiver nela)."""
        if quantidade is None or float(quantidade) <= 0:
            raise ValueError("Informe quanto do produto é usado por atendimento.")
        atual = self._um("SELECT id FROM receita_procedimento WHERE procedimento_id = ? AND produto_id = ?",
                         procedimento_id, produto_id)
        if atual:
            self.conn.execute("UPDATE receita_procedimento SET quantidade = ?, variavel = ? WHERE id = ?",
                              (float(quantidade), int(bool(variavel)), atual["id"]))
        else:
            self.conn.execute("INSERT INTO receita_procedimento (procedimento_id, produto_id, quantidade, variavel) "
                              "VALUES (?, ?, ?, ?)", (procedimento_id, produto_id, float(quantidade), int(bool(variavel))))
        self.conn.commit()

    def definir_receita(self, procedimento_id, linhas):
        """Troca a receita do procedimento. linhas = [(produto_id, quantidade, variavel), ...]."""
        if not linhas:
            raise ValueError("O procedimento precisa de pelo menos um produto.")
        for produto_id, qtd, _ in linhas:
            if qtd is None or float(qtd) <= 0:
                raise ValueError(f"Quantidade inválida para {self.produto(produto_id)['nome']}.")
        self.conn.execute("DELETE FROM receita_procedimento WHERE procedimento_id = ?", (procedimento_id,))
        self.conn.executemany(
            "INSERT INTO receita_procedimento (procedimento_id, produto_id, quantidade, variavel) VALUES (?, ?, ?, ?)",
            [(procedimento_id, p, float(q), int(bool(v))) for p, q, v in linhas])
        self.conn.commit()

    def procedimentos_sem_receita(self):
        return self._todos("SELECT * FROM procedimentos WHERE COALESCE(ativo, 1) = 1 AND id NOT IN "
                           "(SELECT DISTINCT procedimento_id FROM receita_procedimento) ORDER BY nome")

    def configuracao_completa(self):
        """O banco está pronto para o chat: tem procedimentos e todos têm receita."""
        tem_proc = self._um("SELECT COUNT(*) FROM procedimentos WHERE COALESCE(ativo, 1) = 1")[0] > 0
        return tem_proc and not self.procedimentos_sem_receita()

    def _gravar_apelidos(self, tipo, ref_id, termos):
        for termo in {norm(t) for t in termos if norm(t)}:
            self.conn.execute("INSERT INTO apelidos (termo_norm, tipo, referencia_id) VALUES (?, ?, ?)",
                              (termo, tipo, ref_id))

    # ------------------------------------------------------------------ preparar (verificação de clareza)
    def preparar(self, acao):
        acao = dict(acao)
        prep = Preparacao(intent=acao.get("intent"), acao=acao)
        metodo = {
            "registrar_venda": self._preparar_venda,
            "registrar_compra": self._preparar_compra,
            "registrar_despesa": self._preparar_despesa,
            "registrar_perda": self._preparar_perda,
            "registrar_fim_pote": self._preparar_fim_pote,
            "registrar_contagem": self._preparar_contagem,
            "registrar_venda_produto": self._preparar_venda_produto,
            "registrar_combo": self._preparar_combo,
            "configurar_taxa": self._preparar_taxa,
            "alterar_cadastro": self._preparar_alteracao,
            "corrigir_registro": self._preparar_correcao,
            "registrar_antecipacao": self._preparar_antecipacao,
            "configurar_cartao": self._preparar_cartao,
            "configurar_despesa_fixa": self._preparar_despesa_fixa,
            "registrar_agendamento": self._preparar_agendamento,
            "atualizar_agendamento": self._preparar_atualizar_agendamento,
        }.get(prep.intent)
        if metodo is None:
            raise ValueError(f"preparar() só trata registros; recebeu {prep.intent!r}")
        metodo(prep)
        self._pagamento(prep)
        return prep

    FORMAS = {"credito": "credito", "cartao de credito": "credito", "cartao": "credito", "debito": "debito",
              "cartao de debito": "debito", "pix": "pix", "dinheiro": "dinheiro", "especie": "dinheiro",
              "boleto": "boleto", "a vista": "dinheiro", "credito a vista": "credito",
              "credito_parcelado": "credito_parcelado", "credito parcelado": "credito_parcelado",
              "parcelado": "credito_parcelado", "cartao parcelado": "credito_parcelado"}
    VENDAS = ("registrar_venda", "registrar_venda_produto", "registrar_combo")

    # --- maquininhas e taxas
    def maquininhas(self):
        """As maquininhas, com as faixas de taxa de cada uma."""
        lista = []
        for m in self._todos("SELECT * FROM maquininhas ORDER BY padrao DESC, nome"):
            faixas = [dict(f) for f in self._todos("SELECT * FROM taxas_maquininha WHERE maquininha_id = ? "
                                                   "ORDER BY forma DESC, parcelas_min", m["id"])]
            lista.append({**dict(m), "faixas": faixas})
        return lista

    def maquininha_padrao(self):
        r = self._um("SELECT id FROM maquininhas ORDER BY padrao DESC, id LIMIT 1")
        return r[0] if r else None

    def maquininha_por_nome(self, nome):
        """'passei na stone' -> id da Stone (ou None)."""
        n = norm(nome)
        if not n:
            return None
        import difflib
        todas = {norm(r["nome"]): r["id"] for r in self._todos("SELECT id, nome FROM maquininhas")}
        for k, v in todas.items():
            if k == n or k.startswith(n) or n.startswith(k):
                return v
        parecida = difflib.get_close_matches(n, list(todas), n=1, cutoff=0.75)
        return todas[parecida[0]] if parecida else None

    def cadastrar_maquininha(self, nome, padrao=False):
        """Maquininha nova, com as faixas de sempre (débito, crédito 1x, crédito 2 a 12x), todas em 0%."""
        nome = (nome or "").strip()
        if not nome:
            raise ValueError("Informe o nome da maquininha.")
        if self.maquininha_por_nome(nome) and norm(self._um("SELECT nome FROM maquininhas WHERE id = ?",
                                                            self.maquininha_por_nome(nome))[0]) == norm(nome):
            raise ValueError(f"Já existe a maquininha {nome}.")
        mid = self.conn.execute("INSERT INTO maquininhas (nome, padrao) VALUES (?, 0)", (nome[0].upper() + nome[1:],)).lastrowid
        for forma, a, b in (("debito", 1, 1), ("credito", 1, 1), ("credito", 2, 12)):
            self.conn.execute("INSERT INTO taxas_maquininha (maquininha_id, forma, parcelas_min, parcelas_max, taxa) "
                              "VALUES (?, ?, ?, ?, 0)", (mid, forma, a, b))
        if padrao:
            self.definir_maquininha_padrao(mid)
        self.conn.commit()
        return mid

    def definir_maquininha_padrao(self, mid):
        self.conn.execute("UPDATE maquininhas SET padrao = CASE WHEN id = ? THEN 1 ELSE 0 END", (mid,))
        self.conn.commit()

    def definir_faixas(self, mid, faixas):
        """Troca as faixas do crédito parcelado de uma maquininha: [(de, até, taxa), ...] (taxa 0.045 ou 4.5)."""
        self.conn.execute("DELETE FROM taxas_maquininha WHERE maquininha_id = ? AND forma = 'credito' AND parcelas_min >= 2",
                          (mid,))
        for a, b, tx in faixas:
            tx = float(tx) / 100 if float(tx) >= 1 else float(tx)
            if int(a) < 2 or int(b) < int(a) or not 0 <= tx < 1:
                raise ValueError("Faixa inválida: parcelas de 2 em diante, e taxa entre 0% e 100%.")
            self.conn.execute("INSERT INTO taxas_maquininha (maquininha_id, forma, parcelas_min, parcelas_max, taxa) "
                              "VALUES (?, 'credito', ?, ?, ?)", (mid, int(a), int(b), tx))
        self.conn.commit()

    def taxa_de(self, forma, parcelas=1, maquininha_id=None):
        """Taxa para a forma de pagamento. Cartão (débito/crédito): pela maquininha (a padrão, se não disser)
        e pela faixa de parcelas. Pix, dinheiro e boleto: pelo cadastro das formas de pagamento."""
        n = max(int(parcelas or 1), 1)
        if forma == "credito_parcelado":
            forma, n = "credito", max(n, 2)
        if forma in ("debito", "credito"):
            mid = maquininha_id or self.maquininha_padrao()
            r = self._um("SELECT taxa FROM taxas_maquininha WHERE maquininha_id = ? AND forma = ? "
                         "AND ? BETWEEN parcelas_min AND parcelas_max", mid, forma, 1 if forma == "debito" else n)
            return r[0] if r else 0.0
        r = self._um("SELECT taxa FROM formas_pagamento WHERE forma = ?", forma or "")
        return r[0] if r else 0.0

    def formas_pagamento(self):
        """As formas com a taxa de hoje (cartão: a da maquininha padrão), para as telas e a consulta de taxas."""
        lista = [dict(r) for r in self._todos("SELECT * FROM formas_pagamento ORDER BY ordem")]
        for f in lista:
            if f["forma"] in ("debito", "credito", "credito_parcelado"):
                f["taxa"] = self.taxa_de(f["forma"], 2 if f["forma"] == "credito_parcelado" else 1)
        return lista

    def definir_taxa(self, forma, taxa, maquininha_id=None, parcelas=None):
        """Muda uma taxa (vale para as vendas daqui para frente). Cartão: na maquininha (a padrão, se não disser);
        crédito parcelado com nº de parcelas: só a faixa daquele nº; sem nº: todas as faixas do parcelado."""
        taxa = float(taxa)
        if taxa >= 1:            # "4,9" quer dizer 4,9%
            taxa /= 100
        if not 0 <= taxa < 1:
            raise ValueError("A taxa precisa estar entre 0% e 100%.")
        if forma in ("debito", "credito", "credito_parcelado"):
            mid = maquininha_id or self.maquininha_padrao()
            n = int(parcelas or 0)
            if forma == "debito":
                onde, args = "forma = 'debito'", []
            elif forma == "credito" and n <= 1:
                onde, args = "forma = 'credito' AND parcelas_min = 1", []
            elif n >= 2:
                onde, args = "forma = 'credito' AND ? BETWEEN parcelas_min AND parcelas_max", [n]
            else:
                onde, args = "forma = 'credito' AND parcelas_min >= 2", []
            self.conn.execute(f"UPDATE taxas_maquininha SET taxa = ? WHERE maquininha_id = ? AND {onde}", (taxa, mid, *args))
        else:
            self.conn.execute("UPDATE formas_pagamento SET taxa = ? WHERE forma = ?", (taxa, forma))
        self.conn.commit()

    def _total_do_registro(self, prep):
        d = prep.dados
        if prep.intent == "registrar_venda":
            return float(d.get("valor") or 0) * d.get("vezes", 1)
        if prep.intent == "registrar_compra":
            return float(d.get("total") or 0)
        return float(d.get("valor") or 0)

    def interpretar_pagamentos(self, texto):
        """'100 no pix e 80 no crédito em 2x', 'metade no pix e o resto no cartão', '200 de entrada e o resto em 3x'."""
        partes = []
        texto = re.sub(r"(\d)[,.](\d)", r"\1p\2", str(texto or ""))
        for pedaco in re.split(r",|;|\+|\be\b", texto):
            p = norm(pedaco) or ""
            if not p.strip():
                continue
            parte = {}
            n = re.search(r"(\d+)\s*(?:x|vezes)\b", p)
            if n:
                parte["parcelas"] = int(n.group(1))
                p = p.replace(n.group(0), " ")
            v = re.search(r"\b(\d+(?:p\d+)?)\b", p)
            if "metade" in p:
                parte["fracao"] = 0.5
            elif v:
                parte["valor"] = float(v.group(1).replace("p", "."))
            for chave, forma in (("pix", "pix"), ("dinheiro", "dinheiro"), ("especie", "dinheiro"), ("debito", "debito"),
                                 ("credito", "credito"), ("cartao", "credito"), ("parcel", "credito")):
                if chave in p:
                    parte["forma"] = forma
                    break
            if "entrada" in p and "forma" not in parte:
                parte["forma"] = "dinheiro"
            if parte.get("parcelas") and "forma" not in parte:
                parte["forma"] = "credito"
            if parte:
                partes.append(parte)
        return partes

    def _dividir(self, partes, total, mid_padrao):
        """Resolve as partes de um pagamento dividido. Devolve (lista, erro)."""
        exemplo = " Como foi dividido? (ex.: 100 no pix e 80 no crédito em 2x)"
        lista, resto = [], None
        for p in partes:
            forma = self.FORMAS.get(norm(p.get("forma")) or "", None)
            if forma is None:
                return None, f"Não entendi a forma de pagamento de uma das partes.{exemplo}"
            n = max(int(float(p.get("parcelas") or 1)), 1)
            if forma == "credito_parcelado":
                forma = "credito"
                if n < 2:
                    return None, f"Em quantas vezes foi a parte no crédito?{exemplo}"
            mid = (self.maquininha_por_nome(p["maquininha"]) if p.get("maquininha") else None) or mid_padrao
            item = {"forma": forma, "n": n if forma == "credito" else 1, "maquininha_id": mid}
            if p.get("valor") is not None:
                item["valor"] = float(p["valor"])
            elif p.get("fracao") is not None:
                item["valor"] = total * float(p["fracao"])
            elif resto is None:
                resto = item
            else:
                return None, f"Faltou o valor de uma das partes.{exemplo}"
            lista.append(item)
        fixo = sum(x.get("valor", 0) for x in lista)
        if resto is not None:
            resto["valor"] = total - fixo
        if any(x["valor"] <= 0 for x in lista) or abs(sum(x["valor"] for x in lista) - total) > 0.01:
            return None, (f"As partes somam {brl(sum(x.get('valor', 0) for x in lista))}, mas o total é {brl(total)}."
                          + exemplo)
        for x in lista:
            x["taxa"] = self.taxa_de(x["forma"], x["n"], x["maquininha_id"] if x["forma"] in ("debito", "credito") else None)
        return lista, None

    def _descrever_parte(self, forma, n, valor=None, taxa=0.0, mid=None, total=None):
        """'no pix', 'R$ 100,00 no pix', 'no crédito em 3x de R$ 400,00'. total = valor de onde saem as parcelas."""
        base = valor if valor is not None else total
        cada = f" de {brl(base / n)}" if forma == "credito" and n > 1 and base else ""
        nomes = {"pix": "no pix", "dinheiro": "em dinheiro", "debito": "no débito", "boleto": "no boleto",
                 "credito": f"no crédito em {n}x{cada}" if n > 1 else "no crédito"}
        txt = (f"{brl(valor)} " if valor is not None else "") + nomes.get(forma, forma)
        if mid and forma in ("debito", "credito") and len(self.maquininhas()) > 1:
            txt += f" ({self._um('SELECT nome FROM maquininhas WHERE id = ?', mid)[0]})"
        if taxa:
            txt += f", taxa de {taxa * 100:.2f}%".replace(".", ",")
        return txt

    def _primeira_fatura(self, data):
        """Vencimento da fatura em que cai uma compra feita no cartão DA DONA em `data`."""
        f, v = int(self.cfg_ou("cartao_fechamento", 0) or 0), int(self.cfg_ou("cartao_vencimento", 0) or 0)
        if not f or not v:
            return _somar_data_meses(data, 1)
        dia = lambda ano, mes, d: date(ano, mes, min(d, calendar.monthrange(ano, mes)[1]))
        fecha = dia(data.year, data.month, f)
        if data > fecha:                                    # comprou depois do fechamento: vai para a próxima fatura
            ano, mes = _somar_meses(data.year, data.month, 1)
            fecha = dia(ano, mes, f)
        ano, mes = (fecha.year, fecha.month) if v > f else _somar_meses(fecha.year, fecha.month, 1)
        return dia(ano, mes, v)

    def definir_cartao(self, fechamento, vencimento):
        for chave, dia in (("cartao_fechamento", fechamento), ("cartao_vencimento", vencimento)):
            dia = int(dia)
            if not 1 <= dia <= 31:
                raise ValueError("O dia precisa estar entre 1 e 31.")
            self.conn.execute("INSERT OR REPLACE INTO configuracao (chave, valor) VALUES (?, ?)", (chave, dia))
        self.conn.commit()

    def _pagamento(self, prep):
        """Forma de pagamento e parcelas (vendas, combos, compras e despesas). No crédito, o dinheiro entra/sai
        em parcelas mensais; nas compras no cartão da dona, pela data da fatura. Pode ser dividido em partes."""
        if prep.intent not in ("registrar_venda", "registrar_venda_produto", "registrar_combo",
                               "registrar_compra", "registrar_despesa") or not prep.resumo:
            return
        a, d = prep.acao, prep.dados
        saida = prep.intent in ("registrar_compra", "registrar_despesa")
        venda_paga = prep.intent in self.VENDAS and not d.get("combo_item_id") and float(d.get("valor") or 0) > 0

        def perguntar(pergunta):
            prep.resumo = None
            prep.perguntas.append(pergunta)

        mid = None
        if a.get("maquininha") and not saida:
            mid = self.maquininha_por_nome(a["maquininha"])
            if mid is None:
                return perguntar(Pergunta("maquininha", f"Não tenho a maquininha '{a['maquininha']}' cadastrada. Qual foi?",
                                          [{"rotulo": m["nome"], "valor": {"maquininha": m["nome"]}} for m in self.maquininhas()]))
        mid = mid or (self.maquininha_padrao() if not saida else None)

        partes = a.get("pagamentos")
        if isinstance(partes, str):
            partes = self.interpretar_pagamentos(partes)
        if partes and len(partes) > 1 and venda_paga:
            divisao, erro = self._dividir(partes, self._total_do_registro(prep), mid)
            if erro:
                return perguntar(Pergunta("pagamentos", erro))
            d["divisao"] = divisao
            texto = " — pago: " + " + ".join(self._descrever_parte(x["forma"], x["n"], x["valor"], x["taxa"], x["maquininha_id"])
                                             for x in divisao)
            prep.resumo = prep.resumo.replace(". Confirma?", f"{texto}. Confirma?", 1)
            return
        if partes and len(partes) == 1:
            a = {**a, "forma_pagamento": partes[0].get("forma") or a.get("forma_pagamento"),
                 "parcelas": partes[0].get("parcelas") or a.get("parcelas")}

        n = max(int(float(a.get("parcelas") or 1)), 1)
        forma = self.FORMAS.get(norm(a.get("forma_pagamento")) or "", None)
        if forma is None and n > 1:
            forma = "credito"
        if forma is None and norm(a.get("forma_pagamento")) == "dividido" and venda_paga:
            return perguntar(Pergunta("pagamentos", "Como foi dividido? (ex.: 100 no pix e 80 no crédito em 2x, "
                                                    "ou 200 de entrada e o resto em 3x)"))
        if venda_paga and forma is None and int(self.cfg_ou("exigir_forma_pagamento", 1)):
            # toda venda precisa dizer como a cliente pagou: o caixa e a taxa dependem disso
            return perguntar(Pergunta("forma_pagamento", "Como a cliente pagou?", [
                {"rotulo": "Pix", "valor": {"forma_pagamento": "pix"}},
                {"rotulo": "Dinheiro", "valor": {"forma_pagamento": "dinheiro"}},
                {"rotulo": "Débito", "valor": {"forma_pagamento": "debito"}},
                {"rotulo": "Crédito à vista", "valor": {"forma_pagamento": "credito", "parcelas": 1}},
                {"rotulo": "Crédito parcelado", "valor": {"forma_pagamento": "credito_parcelado"}},
                {"rotulo": "Dividido (ex.: parte no pix, parte no cartão)", "valor": {"forma_pagamento": "dividido"}}]))
        if forma == "credito_parcelado":
            if n < 2:
                return perguntar(Pergunta("parcelas", "Em quantas vezes?"))
            forma = "credito"
        if saida and forma == "credito" and not int(self.cfg_ou("cartao_fechamento", 0) or 0):
            dias = re.findall(r"\d{1,2}", str(a.get("cartao") or ""))
            if len(dias) >= 2:
                self.definir_cartao(dias[0], dias[1])
            else:
                return perguntar(Pergunta("cartao", "Para as parcelas caírem na fatura certa: em que dia o seu cartão "
                                                    "fecha e em que dia vence? (ex.: fecha dia 5, vence dia 12)"))
        d["pagamento"] = (forma, n)
        d["maquininha_id"] = mid if forma in ("debito", "credito") and not saida else None
        if forma != "credito" or d.get("combo_item_id"):
            if venda_paga and forma:
                taxa = self.taxa_de(forma, n, d["maquininha_id"])
                texto = " — " + self._descrever_parte(forma, n, None, taxa, d["maquininha_id"])
                prep.resumo = prep.resumo.replace(". Confirma?", f"{texto}. Confirma?", 1)
            return
        taxa = self.taxa_de(forma, n, d["maquininha_id"]) if prep.intent in self.VENDAS else 0
        primeira = self._primeira_fatura(d["data"]) if saida else _somar_data_meses(d["data"], 1)
        quando = f"1ª parcela em {primeira:%d/%m/%Y}" if n > 1 else \
            f"o dinheiro {'sai' if saida else 'entra'} em {primeira:%d/%m/%Y}"
        texto = (f" — {self._descrever_parte(forma, n, None, taxa, d['maquininha_id'], self._total_do_registro(prep))}"
                 f" ({quando})")
        prep.resumo = prep.resumo.replace(". Confirma?", f"{texto}. Confirma?", 1)

    def _preparar_venda(self, prep):
        a, d = prep.acao, prep.dados
        if a.get("virar_combo"):
            # "3 limpezas" era um combo: as sessões ficam de crédito
            prep.intent = "registrar_combo"
            prep.acao = {"intent": "registrar_combo", "cliente": a.get("cliente"), "cliente_id": a.get("cliente_id"),
                         "valor": a.get("valor"), "data_texto": a.get("data_texto"), "parcelas": a.get("parcelas"),
                         "forma_pagamento": a.get("forma_pagamento"),
                         "itens": [{"procedimento": a.get("procedimento"), "quantidade": a.get("quantidade")}]}
            return self._preparar_combo(prep)
        proc = self._escolher(prep, "procedimento", "procedimento_id")
        cliente = self._escolher_cliente(prep)
        data = self._data(prep)
        if proc is None:
            return
        d.update(procedimento_id=proc["id"], cliente=cliente, data=data)
        variavel = self._um("SELECT r.*, p.nome AS produto, p.unidade FROM receita_procedimento r "
                            "JOIN produtos p ON p.id = r.produto_id WHERE procedimento_id = ? AND variavel = 1",
                            proc["id"])
        # quantidade variável (ex.: unidades de toxina)
        if proc["exige_quantidade"]:
            if a.get("quantidade") is None:
                prep.perguntas.append(Pergunta(
                    "quantidade", f"Quantas {variavel['unidade']} de {variavel['produto'].lower()} foram usadas?"))
            else:
                d["quantidade_variavel"] = float(a["quantidade"])
        # sessão de um combo já pago: registra com R$ 0 e desconta do crédito da cliente
        if cliente and not cliente["nova"] and a.get("usar_combo") is not False:
            credito = self.credito_combo(cliente["id"], proc["id"])
            if credito and a.get("usar_combo") is None:
                prep.perguntas.append(Pergunta(
                    "usar_combo", f"{cliente['nome']} tem {credito['restam']} × {proc['nome'].lower()} do combo de "
                                  f"{date.fromisoformat(credito['data_combo']):%d/%m/%Y}. Usar 1 sessão do combo?",
                    [{"rotulo": f"Sim, do combo (restam {credito['restam'] - 1} depois)", "valor": {"usar_combo": credito["id"]}},
                     {"rotulo": "Não, foi um atendimento pago", "valor": {"usar_combo": False}}]))
                return
            if credito and a.get("usar_combo"):
                d.update(combo_item_id=credito["id"], valor=0.0, vezes=1, restam_depois=credito["restam"] - 1)
                if prep.perguntas or data is None:
                    return
                prep.resumo = (f"Sessão do combo: {proc['nome']} para {cliente['nome']} — R$ 0,00 (já pago no combo; "
                               f"restam {credito['restam'] - 1} depois desta) — {data:%d/%m/%Y}. Confirma?")
                return
        # "3 limpezas": 3 atendimentos agora, ou um combo com sessões ao longo do tempo?
        vezes = 1
        if not proc["exige_quantidade"] and a.get("quantidade") and float(a["quantidade"]) > 1:
            n = int(round(float(a["quantidade"])))
            if a.get("repetir") is None:
                prep.perguntas.append(Pergunta(
                    "repetir", f"Foram {n} × {proc['nome'].lower()}. São {n} atendimentos feitos agora ou um combo "
                               f"(sessões que a cliente vai fazer ao longo do tempo)?",
                    [{"rotulo": f"{n} atendimentos agora", "valor": {"repetir": n}},
                     {"rotulo": "Um combo de sessões", "valor": {"virar_combo": True}}]))
                return
            vezes = int(a["repetir"])
        d["vezes"] = vezes
        # valor
        valor = a.get("valor")
        if valor is not None and vezes > 1:
            # 540 para 3 limpezas de 180 é o total; 180 é o de cada (se ela não disse)
            valor = float(valor)
            if a.get("tipo_valor") in ("unitario", "cada"):
                pass
            elif a.get("tipo_valor") == "total" or valor >= proc["preco_padrao"] * (vezes - 0.5):
                valor = valor / vezes
            a = {**a, "valor": valor}
        if valor is None:
            if proc["exige_quantidade"]:
                prep.perguntas.append(Pergunta("valor", f"Quanto foi o {proc['nome'].lower()}?"))
            else:
                d["valor"], d["valor_padrao"] = proc["preco_padrao"], True
        else:
            valor = float(valor)
            if not proc["exige_quantidade"] and not a.get("valor_confirmado") and \
                    not self._plausivel(valor, proc["preco_padrao"]):
                prep.perguntas.append(Pergunta(
                    "valor_confirmado",
                    f"{brl(valor)} mesmo? O valor de costume de {proc['nome'].lower()} é {brl(proc['preco_padrao'])}.",
                    [{"rotulo": f"Sim, {brl(valor)}", "valor": {"valor_confirmado": True}},
                     {"rotulo": f"Não, foi {brl(proc['preco_padrao'])}",
                      "valor": {"valor": proc["preco_padrao"], "valor_confirmado": True}}]))
            d["valor"] = valor
        if prep.perguntas or cliente is None:
            return
        extra = f", {_fmt(d['quantidade_variavel'])} {variavel['unidade']}" if "quantidade_variavel" in d else ""
        vezes_txt = f"{vezes} × " if vezes > 1 else ""
        cada = f" cada ({brl(d['valor'] * vezes)} no total)" if vezes > 1 else ""
        prep.resumo = (f"Venda: {vezes_txt}{proc['nome']}{extra} para {cliente['nome']}"
                       f"{' (cliente nova)' if cliente['nova'] else ''} — {brl(d['valor'])}{cada}"
                       f"{' (preço padrão, não foi informado)' if d.get('valor_padrao') else ''}"
                       f" — {data:%d/%m/%Y}. Confirma?")

    UNIDADES_NOVO = [("ml (líquido)", "ml"), ("g (creme, pó)", "g"), ("U (toxina)", "U"), ("unidade (itens)", "un")]

    def _produto_novo(self, prep):
        """Compra de produto que não existe: pergunta só o mínimo (medida e embalagem).

        Nada é gravado aqui: o produto só é cadastrado (com estoque zero) quando a compra for confirmada.
        """
        a = prep.acao
        nome = (a.get("produto") or "").strip()
        if not nome:
            prep.perguntas.append(Pergunta("produto", "Qual o nome do produto novo?"))
            return None
        nome = nome[0].upper() + nome[1:]
        un = self.unidade_padrao(a.get("novo_unidade"))
        if un is None:
            prep.perguntas.append(Pergunta(
                "novo_unidade", f"{nome} é um produto novo. Como ele é medido?",
                [{"rotulo": r, "valor": {"novo_unidade": v}} for r, v in self.UNIDADES_NOVO]))
            return None
        emb = norm(a.get("novo_embalagem")) or ""
        num = re.search(r"\d+(?:[.,]\d+)?", emb)
        unidades_ditas = [self.unidade_padrao(w) for w in re.findall(r"[a-z]+", emb) if self.unidade_padrao(w)]
        if unidades_ditas and unidades_ditas[0] != "un":
            un = unidades_ditas[0]          # "pote de 250 g": a medida dita na embalagem vale mais
        palavras = [w for w in emb.split() if w.isalpha() and not self.unidade_padrao(w)
                    and w not in {"de", "com", "do", "da", "um", "uma"}]
        if un == "un" and not num and (not palavras or palavras[0] in {"avulso", "avulsa", "solto", "solta"}) \
                and unidades_ditas:
            tamanho, tipo = 1.0, "unidade"
        elif num and palavras:
            tamanho, tipo = float(num.group(0).replace(",", ".")), palavras[0]
        else:
            exemplo = "caixa com 100" if un == "un" else f"frasco de 300 {un}"
            prep.perguntas.append(Pergunta(
                "novo_embalagem", f"Como {nome} vem? Diga a embalagem e o tamanho (ex.: {exemplo})."))
            return None
        if tipo.endswith("s") and tipo[:-1] in PALAVRAS_EMBALAGEM:
            tipo = tipo[:-1]
        prep.dados["produto_novo"] = {"nome": nome, "unidade": un, "tipo_embalagem": tipo, "tamanho": tamanho}
        return {"id": None, "nome": nome, "unidade": un, "tipo_embalagem": tipo, "tamanho_embalagem": tamanho,
                "controle": "unidade" if un == "un" and tamanho == 1 else "pote", "custo_medio_unit": 0,
                "embalagens_fechadas": 0, "quantidade_em_estoque": 0}

    def _preparar_compra(self, prep):
        a, d = prep.acao, prep.dados
        if a.get("virar_despesa"):
            # "comprei álcool": não é usado na cliente, então não é estoque: vira despesa
            total = a.get("valor")
            if total is not None and a.get("tipo_valor") in ("cada", "unitario") and a.get("quantidade"):
                total = float(total) * float(a["quantidade"])
            prep.intent = "registrar_despesa"
            prep.acao = {"intent": "registrar_despesa", "descricao": a.get("produto"), "valor": total,
                         "data_texto": a.get("data_texto"), "data": a.get("data")}
            return self._preparar_despesa(prep)
        if a.get("produto_novo"):
            prod = self._produto_novo(prep)
        else:
            prod = self._escolher(prep, "produto", "produto_id")
        data = self._data(prep)
        if prod is None:
            return
        qtd = a.get("quantidade")
        if qtd is None:
            qtd = 1
            prep.avisos.append("quantidade não informada: considerei 1 embalagem")
        conv = self._qtd_base(prod, float(qtd), a.get("unidade"), padrao="embalagem")
        if conv is None:
            prep.perguntas.append(Pergunta("unidade", f"Não entendi a unidade '{a.get('unidade')}'. "
                                                      f"Foram {qtd} {prod['tipo_embalagem']}(s) ou {qtd} {prod['unidade']}?"))
            return
        qtd_base, modo = conv
        # "comprei um sérum de 80 ml": a embalagem desta compra pode ter outro tamanho
        tam_compra = prod["tamanho_embalagem"]
        if a.get("tamanho") and not d.get("produto_novo") and prod["controle"] == "pote":
            tam_compra = float(a["tamanho"])
        if modo == "embalagem":
            n_emb = qtd_base / prod["tamanho_embalagem"]
            qtd_base = n_emb * tam_compra
        else:
            n_emb = qtd_base / tam_compra
        if abs(tam_compra - prod["tamanho_embalagem"]) > 1e-9 and a.get("tamanho_padrao") is None:
            te, un = prod["tipo_embalagem"], prod["unidade"]
            prep.perguntas.append(Pergunta(
                "tamanho_padrao", f"O {te} de {prod['nome'].lower()} veio de {_fmt(tam_compra)} {un}, e o cadastro diz "
                                  f"{_fmt(prod['tamanho_embalagem'])} {un}. É o novo tamanho de sempre ou foi só desta vez?",
                [{"rotulo": f"Novo tamanho de sempre ({_fmt(tam_compra)} {un})", "valor": {"tamanho_padrao": True}},
                 {"rotulo": "Só desta vez", "valor": {"tamanho_padrao": False}}]))
            return
        d["tam_compra"], d["tamanho_padrao"] = tam_compra, bool(a.get("tamanho_padrao"))
        if prod["controle"] == "pote" and abs(n_emb - round(n_emb)) > 1e-9:
            prep.perguntas.append(Pergunta("quantidade", f"Quantas embalagens ({prod['tipo_embalagem']}) de "
                                                         f"{prod['nome']} foram compradas?"))
            return
        valor = a.get("valor")
        if valor is None:
            prep.perguntas.append(Pergunta("valor", f"Quanto custou a compra de {prod['nome'].lower()}?"))
            return
        valor = float(valor)
        ref_emb = prod["custo_medio_unit"] * d.get("tam_compra", prod["tamanho_embalagem"])
        tipo = a.get("tipo_valor")
        if tipo is None:
            if n_emb == 1:
                tipo = "total"
            else:
                pl_total = self._plausivel(valor / n_emb, ref_emb)
                pl_unit = self._plausivel(valor, ref_emb)
                if pl_unit and ref_emb:   # "cada" é plausível → ambiguidade real, perguntar
                    prep.perguntas.append(Pergunta(
                        "tipo_valor",
                        f"{brl(valor)} foi o preço de cada {prod['tipo_embalagem']} ou o total da compra?",
                        [{"rotulo": f"{brl(valor)} cada (total {brl(valor * n_emb)})", "valor": {"tipo_valor": "unitario"}},
                         {"rotulo": f"{brl(valor)} no total ({brl(valor / n_emb)} cada)", "valor": {"tipo_valor": "total"}}]))
                    return
                tipo = "total"
        total = valor * n_emb if tipo == "unitario" else valor
        custo_emb = total / n_emb
        if ref_emb and not a.get("valor_confirmado") and not self._plausivel(custo_emb, ref_emb):
            prep.perguntas.append(Pergunta(
                "valor_confirmado",
                f"{brl(custo_emb)} por {prod['tipo_embalagem']} mesmo? Você costuma pagar cerca de {brl(ref_emb)}.",
                [{"rotulo": "Sim, está certo", "valor": {"valor_confirmado": True}}]))
            return
        d.update(produto_id=prod["id"], qtd_base=qtd_base, n_emb=n_emb, total=total, data=data)
        if prep.perguntas:
            return
        novo = ""
        if d.get("produto_novo"):
            novo = (f"Produto novo: {prod['nome']} ({prod['tipo_embalagem']} de {_fmt(prod['tamanho_embalagem'])} "
                    f"{prod['unidade']}) — vou cadastrar com estoque zero. ")
        tamanho = ""
        if abs(d["tam_compra"] - prod["tamanho_embalagem"]) > 1e-9:
            tamanho = (f" de {_fmt(d['tam_compra'])} {prod['unidade']}"
                       f"{' (novo tamanho de sempre)' if d['tamanho_padrao'] else ' (só desta vez)'}")
        prep.resumo = (f"{novo}Compra: {_fmt(n_emb)} {prod['tipo_embalagem']}(s){tamanho} de {prod['nome']} — "
                       f"{brl(custo_emb)} cada, {brl(total)} no total — {data:%d/%m/%Y}. Confirma?")

    def _preparar_despesa(self, prep):
        a, d = prep.acao, prep.dados
        data = self._data(prep)
        if not a.get("descricao"):
            prep.perguntas.append(Pergunta("descricao", "Essa despesa foi com o quê?"))
        if a.get("valor") is None:
            prep.perguntas.append(Pergunta("valor", f"Quanto foi {('a despesa de ' + a['descricao']) if a.get('descricao') else 'a despesa'}?"))
        if prep.perguntas:
            return
        d.update(descricao=a["descricao"], valor=float(a["valor"]), data=data)
        prep.resumo = f"Despesa: {a['descricao']} — {brl(d['valor'])} — {data:%d/%m/%Y}. Confirma?"

    def _preparar_perda(self, prep):
        a, d = prep.acao, prep.dados
        prod = self._escolher(prep, "produto", "produto_id")
        data = self._data(prep)
        if prod is None:
            return
        qtd = a.get("quantidade")
        if qtd is None:
            prep.perguntas.append(Pergunta(
                "quantidade", f"Quanto de {prod['nome'].lower()} foi perdido?",
                [{"rotulo": f"1 {prod['tipo_embalagem']} inteiro(a)",
                  "valor": {"quantidade": 1, "unidade": prod["tipo_embalagem"]}}]))
            return
        qtd = float(qtd)
        if prod["controle"] == "pote" and a.get("unidade") is None and qtd < 1:
            pote = self.pote_aberto(prod["id"])
            if pote is None:
                prep.perguntas.append(Pergunta("quantidade", f"Não há {prod['tipo_embalagem']} aberto de "
                                                             f"{prod['nome']} registrado. Quanto foi perdido?"))
                return
            qtd_base, modo = qtd * pote["capacidade"], "base"
        else:
            conv = self._qtd_base(prod, qtd, a.get("unidade"),
                                  padrao="embalagem" if prod["controle"] == "pote" and prod["unidade"] != "un" else "base")
            if conv is None:
                prep.perguntas.append(Pergunta("unidade", f"Não entendi a unidade '{a.get('unidade')}'."))
                return
            qtd_base, modo = conv
        # Perda maior do que existe em estoque: provavelmente a unidade foi entendida errado
        estoque = max(self.estoque_base(prod), 0)
        if qtd_base > estoque + 1e-9 and not a.get("quantidade_confirmada"):
            opcoes = []
            if modo == "embalagem" and prod["unidade"] == "un":
                opcoes.append({"rotulo": f"Foram {_fmt(qtd)} {prod['unidade']}",
                               "valor": {"unidade": prod["unidade"]}})
            opcoes.append({"rotulo": f"Sim, {_fmt(qtd_base)} {prod['unidade']}",
                           "valor": {"quantidade_confirmada": True}})
            prep.perguntas.append(Pergunta(
                "quantidade_confirmada",
                f"Perda de {_fmt(qtd_base)} {prod['unidade']} de {prod['nome'].lower()}? "
                f"Pelo sistema você tem cerca de {_fmt(round(estoque, 1))} {prod['unidade']}.", opcoes))
            return
        d.update(produto_id=prod["id"], qtd_base=qtd_base, modo=modo, motivo=a.get("motivo"), data=data)
        custo = qtd_base * prod["custo_medio_unit"]
        prep.resumo = (f"Perda: {_fmt(qtd_base)} {prod['unidade']} de {prod['nome']}"
                       f"{' (' + a['motivo'] + ')' if a.get('motivo') else ''} — custo estimado {brl(custo)}"
                       f" — {data:%d/%m/%Y}. Confirma?")

    def _preparar_fim_pote(self, prep):
        prod = self._escolher(prep, "produto", "produto_id")
        data = self._data(prep)
        if prod is None:
            return
        prep.dados.update(produto_id=prod["id"], data=data)
        if prod["controle"] != "pote":
            resto = prod["quantidade_em_estoque"]
            conta = (f"pelo sistema ainda havia {_fmt(round(resto, 1))} {prod['unidade']}" if resto > 0 else
                     "pelo sistema já tinha acabado" if resto == 0 else
                     f"pelo sistema faltavam {_fmt(round(-resto, 1))} {prod['unidade']} (usou mais do que tinha registrado)")
            prep.resumo = f"Acabou {prod['nome']} ({conta}): zero o estoque. Confirma?"
            return
        a_ = art(prod["tipo_embalagem"])
        if self.pote_aberto(prod["id"]) is None:
            if prod["embalagens_fechadas"] < 1:
                prep.avisos.append(f"Pelo sistema não há {prod['nome']} em estoque. Comprou e não registrou?")
                return
            # produto usado fora das receitas (ou aberto sem o sistema saber): baixa de uma embalagem inteira
            prep.dados["abrir_antes"] = True
            prep.resumo = (f"Não havia {prod['tipo_embalagem']} abert{a_} de {prod['nome']} registrad{a_}: "
                           f"dou baixa de 1 {prod['tipo_embalagem']} inteir{a_} (usad{a_}). Confirma?")
            return
        prep.resumo = (f"Acabou {a_} {prod['tipo_embalagem']} de {prod['nome']}: "
                       f"finalizo e abro {'a próxima' if a_ == 'a' else 'o próximo'}. Confirma?")

    # ------------------------------------------------------------------ executar (após confirmação)
    def executar(self, prep):
        if not prep.pronta:
            raise ValueError("Ainda há perguntas pendentes: não é possível gravar.")
        if prep.resumo is None:
            return Execucao("Nada foi alterado. " + " ".join(prep.avisos))
        metodo = {
            "registrar_venda": self._executar_venda,
            "registrar_compra": self._executar_compra,
            "registrar_despesa": self._executar_despesa,
            "registrar_perda": self._executar_perda,
            "registrar_fim_pote": self._executar_fim_pote,
            "registrar_contagem": self._executar_contagem,
            "registrar_venda_produto": self._executar_venda_produto,
            "registrar_combo": self._executar_combo,
            "configurar_taxa": self._executar_taxa,
            "alterar_cadastro": self._executar_alteracao,
            "corrigir_registro": self._executar_correcao,
            "registrar_antecipacao": self._executar_antecipacao,
            "configurar_cartao": self._executar_cartao,
            "configurar_despesa_fixa": self._executar_despesa_fixa,
            "registrar_agendamento": self._executar_agendamento,
            "atualizar_agendamento": self._executar_atualizar_agendamento,
        }[prep.intent]
        resultado = metodo(prep)
        self._gravar_pagamento(prep)
        self.conn.commit()
        return resultado

    def _lancar_parte(self, tabela, rid, descricao, sentido, forma, n, valor, taxa, data):
        """Uma parte de um pagamento: a taxa (vira despesa) e, no crédito, as parcelas."""
        if taxa > 0 and valor > 0:
            # a maquininha fica com a taxa: é despesa. No crédito ela já vem descontada das parcelas (não sai
            # do caixa de novo); à vista, a venda entra inteira no caixa e a taxa sai como despesa
            nomes = {"credito": "crédito", "debito": "débito", "pix": "pix", "dinheiro": "dinheiro"}
            self.conn.execute("INSERT INTO despesas (descricao, valor, data, forma_pagamento, origem, origem_id) "
                              "VALUES (?, ?, ?, ?, ?, ?)",
                              (f"taxa da maquininha ({nomes.get(forma, forma)})", valor * taxa, data.isoformat(),
                               "retida" if forma == "credito" else None, tabela, rid))
        if forma != "credito" or valor <= 0:
            return
        liquido = valor * (1 - taxa)
        primeira = self._primeira_fatura(data) if sentido == "saida" else _somar_data_meses(data, 1)
        for k in range(1, n + 1):
            self.conn.execute("INSERT INTO parcelas (origem, origem_id, descricao, sentido, numero, total, valor, data, "
                              "data_origem) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (tabela, rid, descricao, sentido, k, n, liquido / n,
                               _somar_data_meses(primeira, k - 1).isoformat(), data.isoformat()))

    def _gravar_pagamento(self, prep):
        """Grava a forma de pagamento no registro e, se for no crédito, as parcelas (ou as partes, se dividido)."""
        d = prep.dados
        if "registro" not in d or ("pagamento" not in d and "divisao" not in d):
            return
        tabela, ids, valor, sentido, descricao = d["registro"]
        if not ids:
            return
        venda = sentido == "entrada" and tabela in ("vendas", "vendas_produtos", "combos")
        if d.get("divisao"):
            for i in ids:
                self.conn.execute(f"UPDATE {tabela} SET forma_pagamento = 'dividido', parcelas = 1 WHERE id = ?", (i,))
            for x in d["divisao"]:
                self.conn.execute("INSERT INTO pagamentos (origem, origem_id, forma, parcelas, valor, maquininha_id, taxa, data) "
                                  "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (tabela, ids[0], x["forma"], x["n"], x["valor"],
                                                                     x["maquininha_id"], x["taxa"], d["data"].isoformat()))
                self._lancar_parte(tabela, ids[0], descricao, sentido, x["forma"], x["n"], x["valor"], x["taxa"], d["data"])
            return
        forma, n = d["pagamento"]
        mid = d.get("maquininha_id")
        taxa = self.taxa_de(forma, n, mid) if venda else 0.0
        for i in ids:
            self.conn.execute(f"UPDATE {tabela} SET forma_pagamento = ?, parcelas = ? WHERE id = ?", (forma, n, i))
            if venda:
                self.conn.execute(f"UPDATE {tabela} SET taxa_pagamento = ?, maquininha_id = ? WHERE id = ?", (taxa, mid, i))
        if forma == "credito" or (taxa > 0 and valor > 0):
            self._lancar_parte(tabela, ids[0], descricao, sentido, forma, n, valor, taxa, d["data"])

    def _executar_venda(self, prep):
        d = prep.dados
        cli = d["cliente"]
        if cli["nova"]:
            cur = self.conn.execute("INSERT INTO clientes (nome, nome_norm, data_cadastro) VALUES (?, ?, ?)",
                                    (cli["nome"], norm(cli["nome"]), d["data"].isoformat()))
            cli_id = cur.lastrowid
        else:
            cli_id = cli["id"]
        vezes = d.get("vezes", 1)
        res = Execucao("Venda registrada." if vezes == 1 else f"{vezes} atendimentos registrados.")
        ids = []
        potes_tocados = set()
        for _ in range(vezes):
            cur = self.conn.execute("INSERT INTO vendas (cliente_id, procedimento_id, valor, data, combo_item_id) "
                                    "VALUES (?, ?, ?, ?, ?)", (cli_id, d["procedimento_id"], d["valor"],
                                                               d["data"].isoformat(), d.get("combo_item_id")))
            venda_id = cur.lastrowid
            ids.append(venda_id)
            if cli_id:
                self._marcar_agendamento_realizado(cli_id, d["data"], venda_id)
            if d.get("combo_item_id"):
                self.conn.execute("UPDATE combo_itens SET usados = usados + 1 WHERE id = ?", (d["combo_item_id"],))
                res.mensagem = f"Sessão do combo registrada. Restam {d['restam_depois']}."
            for linha in self._todos("SELECT * FROM receita_procedimento WHERE procedimento_id = ?", d["procedimento_id"]):
                qtd = d["quantidade_variavel"] if linha["variavel"] and "quantidade_variavel" in d else linha["quantidade"]
                pote_id = self._consumir(linha["produto_id"], qtd, d["data"], res, venda_id=venda_id)
                if pote_id:
                    potes_tocados.add(pote_id)
        self._checar_potes(potes_tocados, res)
        d["registro"] = ("vendas", ids, d["valor"] * vezes, "entrada",
                         f"{self.procedimento(d['procedimento_id'])['nome']} ({cli['nome']})")
        return res

    def _consumir(self, produto_id, qtd, data, res, venda_id=None, tipo="consumo", motivo=None):
        """Baixa estoque de um uso/perda parcial. Retorna o id do pote usado (se houver)."""
        prod = self.produto(produto_id)
        custo = qtd * prod["custo_medio_unit"]
        pote_id = None
        if prod["controle"] == "unidade":
            antes = prod["quantidade_em_estoque"]
            novo = antes - qtd
            self.conn.execute("UPDATE produtos SET quantidade_em_estoque = ? WHERE id = ?", (novo, produto_id))
            if antes > 0 >= novo:        # a conta chegou a zero: confere com ela (erro humano acontece)
                res.perguntas_pote.append(self._pergunta_fim_unidade(prod))
            elif novo < 0:
                res.alertas.append(f"Pelo sistema você não tem {prod['nome']} em estoque. Comprou e não registrou?")
        else:
            pote = self.pote_aberto(produto_id) or self._abrir_pote(prod, data)
            if pote is None:
                res.alertas.append(f"Pelo sistema você não tem {prod['nome']} em estoque. Comprou e não registrou?")
            else:
                pote_id = pote["id"]
                self.conn.execute(
                    "UPDATE potes SET consumo_estimado = consumo_estimado + ?, "
                    "qtd_procedimentos = qtd_procedimentos + ? WHERE id = ?",
                    (qtd, 1 if tipo == "consumo" else 0, pote_id))
        self._mov(produto_id, tipo, qtd, custo, data, motivo=motivo, venda_id=venda_id, pote_id=pote_id)
        return pote_id

    def _checar_potes(self, pote_ids, res):
        for pid in pote_ids:
            p = self._um("SELECT p.*, pr.nome, pr.tipo_embalagem FROM potes p JOIN produtos pr "
                         "ON pr.id = p.produto_id WHERE p.id = ?", pid)
            if p["status"] == "aberto" and not p["aguardando_resposta"] and \
                    p["consumo_estimado"] >= p["limite_proxima_pergunta"] - 1e-9:
                self.conn.execute("UPDATE potes SET aguardando_resposta = 1 WHERE id = ?", (pid,))
                res.perguntas_pote.append({
                    "pote_id": pid, "produto": p["nome"],
                    "texto": f"Pelas minhas contas {art(p['tipo_embalagem'])} {p['tipo_embalagem']} de {p['nome'].lower()} "
                             f"já deveria ter acabado. Acabou?"})

    def _executar_compra(self, prep):
        d = prep.dados
        if d.get("produto_novo"):
            n = d["produto_novo"]
            d["produto_id"] = self.cadastrar_produto(n["nome"], n["unidade"], n["tipo_embalagem"], n["tamanho"], 0)
        prod = self.produto(d["produto_id"])
        atual = max(self.estoque_base(prod), 0)
        novo_custo = ((atual * prod["custo_medio_unit"] + d["total"]) / (atual + d["qtd_base"])
                      if atual > 0 else d["total"] / d["qtd_base"])
        if prod["controle"] == "pote":
            tam_compra = d.get("tam_compra", prod["tamanho_embalagem"])
            tamanhos = self._tamanhos_fechadas(prod) + [tam_compra] * int(round(d["n_emb"]))
            padrao = prod["tamanho_embalagem"]
            if d.get("tamanho_padrao") and abs(tam_compra - padrao) > 1e-9:
                # o tamanho de sempre mudou: as fechadas antigas guardam o tamanho delas
                padrao = tam_compra
                self.conn.execute("UPDATE produtos SET tamanho_embalagem = ? WHERE id = ?", (padrao, prod["id"]))
            self._guardar_fechadas(prod["id"], tamanhos, padrao)
            self.conn.execute("UPDATE produtos SET custo_medio_unit = ? WHERE id = ?", (novo_custo, prod["id"]))
        else:
            self.conn.execute("UPDATE produtos SET quantidade_em_estoque = quantidade_em_estoque + ?, "
                              "custo_medio_unit = ? WHERE id = ?", (d["qtd_base"], novo_custo, prod["id"]))
        cur = self._mov(prod["id"], "compra", d["qtd_base"], d["total"], d["data"])
        d["registro"] = ("movimentacoes_estoque", [cur.lastrowid], d["total"], "saida", f"compra de {prod['nome']}")
        prod = self.produto(prod["id"])
        res = Execucao(f"Compra registrada. Custo médio de {prod['nome']} agora: "
                       f"{brl(novo_custo * prod['tamanho_embalagem'])} por {prod['tipo_embalagem']} de "
                       f"{_fmt(prod['tamanho_embalagem'])} {prod['unidade']}.")
        if not self._um("SELECT 1 FROM receita_procedimento WHERE produto_id = ?", prod["id"]):
            aviso = (f"{prod['nome']} ainda não está em nenhum procedimento. Se você só vende esse produto, tudo "
                     f"bem; se usa em algum procedimento, adicione em 🗂️ Cadastro → O que cada procedimento usa.")
            if prod["controle"] == "pote":
                aviso += f" Se não, quando acabar é só avisar ('acabou o {prod['nome'].lower()}')."
            res.alertas.append(aviso)
        return res

    def _executar_fim_pote(self, prep):
        d = prep.dados
        prod = self.produto(d["produto_id"])
        if prod["controle"] != "pote":
            return self._zerar_unidade(prod, d["data"])
        pote = self.pote_aberto(d["produto_id"])
        if pote is None and d.get("abrir_antes"):
            pote = self._abrir_pote(self.produto(d["produto_id"]), d["data"])
        return self._finalizar_pote(pote, "uso", d["data"])

    # ------------------------------------------------------------------ venda de produto (para levar para casa)
    def _preparar_venda_produto(self, prep):
        """'vendi um protetor pra ana por 120'. A cliente é opcional; a quantidade padrão é 1 embalagem."""
        a, d = prep.acao, prep.dados
        prod = self._escolher(prep, "produto", "produto_id")
        cliente = self._escolher_cliente(prep) if a.get("cliente") or a.get("cliente_id") else None
        data = self._data(prep)
        if a.get("valor") is None:
            prep.perguntas.append(Pergunta("valor", f"Por quanto você vendeu{' ' + prod['nome'].lower() if prod else ''}?"))
        if prod is None or prep.perguntas or data is None:
            return
        qtd = float(a.get("quantidade") or 1)
        conv = self._qtd_base(prod, qtd, a.get("unidade"), padrao="embalagem")
        if conv is None:
            prep.perguntas.append(Pergunta("unidade", f"Foram {_fmt(qtd)} {prod['tipo_embalagem']}(s) de {prod['nome']}?"))
            return
        base = conv[0]
        emb = base / prod["tamanho_embalagem"]
        valor = float(a["valor"])
        if emb > 1 + 1e-9 and a.get("tipo_valor") in ("cada", "unitario"):
            valor *= emb
        elif emb > 1 + 1e-9 and a.get("tipo_valor") not in ("total",):
            prep.perguntas.append(Pergunta(
                "tipo_valor", f"{brl(float(a['valor']))} é o valor de cada {prod['tipo_embalagem']} ou o total?",
                [{"rotulo": f"{brl(float(a['valor']))} cada (total {brl(float(a['valor']) * emb)})", "valor": {"tipo_valor": "unitario"}},
                 {"rotulo": f"{brl(float(a['valor']))} no total", "valor": {"tipo_valor": "total"}}]))
            return
        disponivel = max(self.estoque_base(prod), 0)
        if base > disponivel + 1e-9:
            prep.avisos.append(f"pelo sistema só há {_fmt(round(disponivel, 1))} {prod['unidade']} de {prod['nome']}: "
                               f"comprou e não registrou? A venda é registrada, e o estoque baixa só o que havia")
        custo = min(base, disponivel) * prod["custo_medio_unit"]
        d.update(produto_id=prod["id"], cliente=cliente, data=data, base=base, embalagens=emb, valor=valor, custo=custo)
        para = f" para {cliente['nome']}{' (cliente nova)' if cliente['nova'] else ''}" if cliente else ""
        abaixo = f" Atenção: é menos do que o produto custou ({brl(custo)})." if valor < custo - 0.005 else ""
        prep.resumo = (f"Venda de produto: {_fmt(round(emb, 2))} {prod['tipo_embalagem']}(s) de {prod['nome']}{para} — "
                       f"{brl(valor)} — {data:%d/%m/%Y}.{abaixo} Confirma?")

    def _gravar_cliente(self, cli, data):
        """Id da cliente (cadastra se for nova). cli: {'id', 'nome', 'nova'} ou None."""
        if not cli:
            return None
        if cli["nova"]:
            return self.conn.execute("INSERT INTO clientes (nome, nome_norm, data_cadastro) VALUES (?, ?, ?)",
                                     (cli["nome"], norm(cli["nome"]), data.isoformat())).lastrowid
        return cli["id"]

    def _baixar_venda_produto(self, prod, base, embalagens, valor, data, cliente_id=None, combo_id=None):
        """Grava a venda do produto e tira do estoque (fechadas primeiro; se faltar, da aberta).
        Retorna o custo do que saiu (custo médio)."""
        # vendeu embalagens inteiras e há fechadas: sai o tamanho REAL dos potes que saíram (pode haver potes
        # de tamanhos diferentes na prateleira, ex.: o antigo de 200 ml e o novo de 150 ml)
        k = int(round(embalagens or 0))
        tirados_antes = None
        if prod["controle"] == "pote" and k >= 1 and abs((embalagens or 0) - k) < 1e-9 and prod["embalagens_fechadas"] >= k:
            tirados_antes = self._tirar_fechadas(prod, k)
            base = sum(tirados_antes)
        disponivel = max(self.estoque_base(prod), 0) + (base if tirados_antes else 0)
        falta = min(base, disponivel)
        custo = falta * prod["custo_medio_unit"]
        venda_id = self.conn.execute(
            "INSERT INTO vendas_produtos (cliente_id, produto_id, quantidade, embalagens, valor, custo, data, combo_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (cliente_id, prod["id"], base, embalagens, valor, custo,
                                                data.isoformat(), combo_id)).lastrowid
        if prod["controle"] == "unidade":
            self.conn.execute("UPDATE produtos SET quantidade_em_estoque = quantidade_em_estoque - ? WHERE id = ?",
                              (falta, prod["id"]))
        elif tirados_antes is not None:
            pass                                             # as fechadas já saíram, com o tamanho de cada uma
        else:
            tam = prod["tamanho_embalagem"]
            fechadas = min(int(falta // tam + 1e-9), prod["embalagens_fechadas"])
            tirado = sum(self._tirar_fechadas(prod, fechadas))
            resto = max(falta - tirado, 0)
            pote = self.pote_aberto(prod["id"])
            if resto > 1e-9 and pote:
                self.conn.execute("UPDATE potes SET consumo_estimado = consumo_estimado + ? WHERE id = ?",
                                  (resto, pote["id"]))
        if falta > 1e-9:
            self.conn.execute("INSERT INTO movimentacoes_estoque (produto_id, tipo, quantidade, valor, motivo, data, "
                              "venda_produto_id) VALUES (?, 'venda', ?, ?, 'venda para a cliente', ?, ?)",
                              (prod["id"], falta, custo, data.isoformat(), venda_id))
        return custo

    def _executar_venda_produto(self, prep):
        d = prep.dados
        prod = self.produto(d["produto_id"])
        cli_id = self._gravar_cliente(d["cliente"], d["data"])
        custo = self._baixar_venda_produto(prod, d["base"], d["embalagens"], d["valor"], d["data"], cli_id)
        vid = self._um("SELECT MAX(id) FROM vendas_produtos")[0]
        d["registro"] = ("vendas_produtos", [vid], d["valor"], "entrada", f"venda de {prod['nome']}")
        lucro = d["valor"] - custo
        if lucro < -0.005:
            return Execucao(f"Venda registrada. {prod['nome']} custou {brl(custo)}: você perdeu {brl(-lucro)} "
                            f"nessa venda (vendeu abaixo do custo).")
        return Execucao(f"Venda registrada. {prod['nome']} custou {brl(custo)}: você ganhou {brl(lucro)} nessa venda.")

    # ------------------------------------------------------------------ combo (várias sessões pagas de uma vez)
    def interpretar_itens(self, texto):
        """'3 limpezas, 2 peelings e 1 protetor' -> [{'nome': 'limpezas', 'quantidade': 3}, ...]."""
        itens = []
        texto = re.sub(r"(\d)[,.](\d)", r"\1p\2", str(texto or ""))     # "2,5" vira "2p5" (norm tira a vírgula)
        for pedaco in re.split(r",|;|\+|\be\b", texto):
            pedaco = (norm(pedaco) or "").strip()
            if not pedaco:
                continue
            m = re.match(r"(\d+(?:p\d+)?|um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez)\s*(?:x\s*)?"
                         r"(?:(ml|g|gr|u|ui|un|unidades?)\b\s*)?(.+)", pedaco)
            if m:
                q = NUMEROS.get(m.group(1), m.group(1))
                q = float(str(q).replace("p", "."))
                unidade, nome = m.group(2), m.group(3)
            else:
                q, unidade, nome = 1, None, pedaco
            nome = re.sub(r"^(de|sessoes? de|sessao de)\s+", "", nome.strip())
            item = {"nome": nome, "quantidade": int(q) if float(q).is_integer() else q}
            if unidade:
                item["unidade"] = unidade
            itens.append(item)
        return itens

    def _resolver_item(self, nome, tipo=None):
        """Um item do combo: procedimento ou produto. Retorna ('procedimento'|'produto', linha) ou None."""
        ordem = [tipo] if tipo else ["procedimento", "produto"]
        for tp in ordem:
            ids = self.candidatos(tp, nome)
            if not ids and str(nome).endswith("s"):          # "limpezas", "peelings"
                ids = self.candidatos(tp, str(nome)[:-1])
            if len(ids) == 1:
                return tp, (self.procedimento(ids[0]) if tp == "procedimento" else self.produto(ids[0]))
            if len(ids) > 1:
                return None
        return None

    def _preco_referencia(self, tipo, linha):
        """Para dividir o valor do combo: preço de tabela (procedimento) ou preço médio de venda (produto)."""
        if tipo == "procedimento":
            return linha["preco_padrao"]
        r = self._um("SELECT SUM(valor) / SUM(embalagens) FROM vendas_produtos WHERE produto_id = ? AND combo_id IS NULL",
                     linha["id"])[0]
        return r or linha["custo_medio_unit"] * linha["tamanho_embalagem"] * 2

    def _preparar_combo(self, prep):
        """'vendi um combo pra vania de 5000 em 5x: 3 limpezas, 2 peelings e um protetor'.

        O valor inteiro entra no faturamento hoje, dividido entre os itens pelos preços de referência.
        As sessões ficam de crédito; os produtos saem do estoque agora.
        """
        a, d = prep.acao, prep.dados
        cliente = self._escolher_cliente(prep)
        data = self._data(prep)
        brutos = a.get("itens") or []
        if isinstance(brutos, str):
            brutos = self.interpretar_itens(brutos)
        if not brutos:
            prep.perguntas.append(Pergunta("itens", "O que tem no combo? Escreva tudo de uma vez "
                                                    "(ex.: 3 limpezas, 2 peelings e 1 protetor) ou marque na lista."))
            return
        itens = []
        for it in brutos:
            nome = it.get("procedimento") or it.get("produto") or it.get("nome")
            tipo = "procedimento" if it.get("procedimento") else "produto" if it.get("produto") else None
            achado = self._resolver_item(nome, tipo) or (self._resolver_item(nome) if tipo else None)
            if achado is None:
                prep.perguntas.append(Pergunta("itens", f"Não entendi '{nome}' no combo. Escreva de novo todos os "
                                                        f"itens (ex.: 3 limpezas, 2 peelings e 1 protetor)."))
                return
            tp, linha = achado
            itens.append({"tipo": tp, "id": linha["id"], "nome": linha["nome"],
                          "quantidade": max(int(float(it.get("quantidade") or 1)), 1),
                          "ref": self._preco_referencia(tp, linha)})
        if a.get("valor") is None:
            prep.perguntas.append(Pergunta("valor", "Quanto foi o combo inteiro?"))
            return
        if cliente is None or data is None:
            return
        valor = float(a["valor"])
        soma_ref = sum(i["ref"] * i["quantidade"] for i in itens) or 1
        for i in itens:
            i["valor_cada"] = valor * i["ref"] / soma_ref
        parcelas = max(int(a.get("parcelas") or 1), 1)
        d.update(cliente=cliente, data=data, itens=itens, valor=valor, parcelas=parcelas,
                 forma_pagamento=a.get("forma_pagamento") or ("credito" if parcelas > 1 else None))
        pag = ""          # a forma de pagamento entra no fim do resumo (ver _pagamento)
        lista = "; ".join(f"{i['quantidade']} × {i['nome']} ({brl(i['valor_cada'])} cada)" for i in itens)
        prep.resumo = (f"Combo para {cliente['nome']}{' (cliente nova)' if cliente['nova'] else ''} — {brl(valor)}{pag} "
                       f"— {data:%d/%m/%Y}: {lista}. As sessões ficam de crédito para usar depois"
                       f"{' e os produtos saem do estoque agora' if any(i['tipo'] == 'produto' for i in itens) else ''}. "
                       f"Confirma?")

    def _executar_combo(self, prep):
        d = prep.dados
        cli_id = self._gravar_cliente(d["cliente"], d["data"])
        servicos = sum(i["valor_cada"] * i["quantidade"] for i in d["itens"] if i["tipo"] == "procedimento")
        descricao = ", ".join(f"{i['quantidade']} {i['nome']}" for i in d["itens"])
        combo_id = self.conn.execute(
            "INSERT INTO combos (cliente_id, descricao, valor, valor_servicos, data, parcelas, forma_pagamento) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (cli_id, descricao, d["valor"], servicos, d["data"].isoformat(),
                                             d["parcelas"], d["forma_pagamento"])).lastrowid
        for i in d["itens"]:
            if i["tipo"] == "procedimento":
                self.conn.execute("INSERT INTO combo_itens (combo_id, procedimento_id, quantidade, valor_por_sessao) "
                                  "VALUES (?, ?, ?, ?)", (combo_id, i["id"], i["quantidade"], i["valor_cada"]))
            else:
                prod = self.produto(i["id"])
                self._baixar_venda_produto(prod, i["quantidade"] * prod["tamanho_embalagem"], i["quantidade"],
                                           i["valor_cada"] * i["quantidade"], d["data"], cli_id, combo_id)
        d["registro"] = ("combos", [combo_id], d["valor"], "entrada", f"combo de {d['cliente']['nome']}")
        sessoes = sum(i["quantidade"] for i in d["itens"] if i["tipo"] == "procedimento")
        return Execucao(f"Combo registrado. {d['cliente']['nome']} tem {sessoes} sessões para usar.")

    def credito_combo(self, cliente_id, procedimento_id):
        """A sessão de combo mais antiga ainda não usada dessa cliente para esse procedimento."""
        return self._um("SELECT ci.*, c.data AS data_combo, ci.quantidade - ci.usados AS restam FROM combo_itens ci "
                        "JOIN combos c ON c.id = ci.combo_id WHERE c.cliente_id = ? AND ci.procedimento_id = ? "
                        "AND ci.usados < ci.quantidade ORDER BY c.data, ci.id", cliente_id, procedimento_id)

    def sessoes_pendentes(self, cliente=None):
        """Sessões de combo que ainda não foram feitas (de uma cliente ou de todas)."""
        linhas = self._todos("SELECT cl.nome AS cliente, p.nome AS procedimento, ci.quantidade, ci.usados, c.data "
                             "FROM combo_itens ci JOIN combos c ON c.id = ci.combo_id "
                             "JOIN clientes cl ON cl.id = c.cliente_id JOIN procedimentos p ON p.id = ci.procedimento_id "
                             "WHERE ci.usados < ci.quantidade ORDER BY cl.nome, c.data")
        res = [{"cliente": l["cliente"], "procedimento": l["procedimento"], "restam": l["quantidade"] - l["usados"],
                "compradas": l["quantidade"], "data_combo": l["data"]} for l in linhas]
        if cliente:
            n = norm(cliente)
            res = [x for x in res if (norm(x["cliente"]) or "").startswith(n)]
        return res

    # ------------------------------------------------------------------ fim e contagem de produto por unidade
    INVENTARIO = "COALESCE(motivo, '') LIKE 'contagem%'"
    FRACOES = {"cheia": 1.0, "cheio": 1.0, "3/4": 0.75, "mais da metade": 0.75, "metade": 0.5, "1/4": 0.25,
               "menos da metade": 0.25, "quase no fim": 0.1, "quase vazia": 0.1, "acabou": 0.0, "vazia": 0.0,
               "vazio": 0.0, "nao tem aberta": 0.0, "nao tem": 0.0, "quase cheia": 0.9, "quase cheio": 0.9,
               "quase acabando": 0.1}

    def _depois_do_inventario(self, prod, item):
        """Como fica o produto com o que ela contou: {'real'} (avulso) ou {'fechadas', 'aberto'} (embalagens)."""
        if prod["controle"] == "unidade":
            return {"real": float(item["quantidade"])} if item.get("quantidade") is not None else {}
        d = {}
        if item.get("fechadas") is not None:
            d["fechadas"] = int(item["fechadas"])
        pote = self.pote_aberto(prod["id"])
        cap = pote["capacidade"] if pote else prod["tamanho_embalagem"]
        if item.get("aberto_qtd") is not None:
            d["aberto"] = min(float(item["aberto_qtd"]), cap)
        elif item.get("aberto") not in (None, "", "(sem mudança)"):
            d["aberto"] = self.FRACOES.get(norm(item["aberto"]) or "", 0.0) * cap
        return d

    def previa_inventario(self, itens):
        """Mostra o que muda com a contagem, sem gravar nada.
        itens: [{'produto_id', 'fechadas', 'aberto' ('cheia'/'metade'/...), 'aberto_qtd', 'quantidade'}]."""
        linhas = []
        for item in itens:
            prod = self.produto(item["produto_id"])
            d = self._depois_do_inventario(prod, item)
            if not d:
                continue
            antes = self.estoque_base(prod)
            if "real" in d:
                depois = d["real"]
            else:
                pote = self.pote_aberto(prod["id"])
                resto = max(pote["capacidade"] - pote["consumo_estimado"], 0) if pote else 0
                fechadas = (d["fechadas"] * prod["tamanho_embalagem"] if "fechadas" in d
                            else sum(self._tamanhos_fechadas(prod)))
                depois = fechadas + d.get("aberto", resto)
            dif = depois - antes
            if abs(dif) < 1e-9:
                continue
            linhas.append({"produto_id": prod["id"], "produto": prod["nome"], "unidade": prod["unidade"],
                           "antes": antes, "depois": depois, "diferenca": dif,
                           "valor": dif * prod["custo_medio_unit"], "dados": d})
        return {"linhas": linhas, "valor_total": sum(x["valor"] for x in linhas)}

    def aplicar_inventario(self, itens, data=None):
        """Atualização completa do estoque: aplica a contagem de todos os produtos de uma vez."""
        data = data or self.hoje()
        previa = self.previa_inventario(itens)
        for l in previa["linhas"]:
            prep = Preparacao(intent="registrar_contagem", acao={},
                              dados={"produto_id": l["produto_id"], "data": data, **l["dados"]})
            self._executar_contagem(prep)
        self.conn.execute("INSERT OR REPLACE INTO configuracao (chave, valor) VALUES ('ultimo_inventario', ?)",
                          (data.isoformat(),))
        self.conn.commit()
        return previa

    def precisa_inventario(self):
        """Lembrete: nos primeiros 7 dias do mês, se ainda não fez a contagem deste mês."""
        hoje = self.hoje()
        if hoje.day > 7 or not self._um("SELECT 1 FROM produtos"):
            return False
        ultimo = self._um("SELECT valor FROM configuracao WHERE chave = 'ultimo_inventario'")
        return not ultimo or str(ultimo[0])[:7] < hoje.isoformat()[:7]

    def _pergunta_fim_unidade(self, prod):
        return {"tipo": "unidade", "chave": f"u{prod['id']}", "pote_id": None, "produto_id": prod["id"],
                "produto": prod["nome"],
                "texto": f"Pelas minhas contas acabou o estoque de {prod['nome'].lower()}. Acabou mesmo?"}

    def _zerar_unidade(self, prod, data, motivo="acabou (confirmado)"):
        """Zera o estoque de um produto por unidade. A diferença para a conta vira ajuste."""
        resto = prod["quantidade_em_estoque"]
        if abs(resto) > 1e-9:
            self._mov(prod["id"], "ajuste", resto, resto * prod["custo_medio_unit"], data, motivo=motivo)
        self.conn.execute("UPDATE produtos SET quantidade_em_estoque = 0 WHERE id = ?", (prod["id"],))
        if resto > 0:
            msg = f"Registrei que acabou {prod['nome']} (usou {_fmt(round(resto, 1))} {prod['unidade']} a mais que a conta)."
        elif resto < 0:
            msg = f"Registrei que acabou {prod['nome']} (a conta estava {_fmt(round(-resto, 1))} {prod['unidade']} abaixo de zero)."
        else:
            msg = f"Registrei que acabou {prod['nome']}."
        return Execucao(msg)

    def responder_fim_unidade(self, produto_id, resposta, data=None):
        """Resposta à pergunta 'acabou o estoque de luvas?'. resposta: 'sim', 'nao' ou None (vaga)."""
        prod = self.produto(produto_id)
        r = norm(resposta)
        if r in {"sim", "s"}:
            res = self._zerar_unidade(prod, data or self.hoje())
            self.conn.commit()
            return res
        if r in {"nao", "n"}:
            return Execucao(f"Certo. Quando puder, me diga quantas sobraram (ex.: 'tenho 30 "
                            f"{prod['nome'].split()[0].lower()}') que eu corrijo o estoque.")
        return Execucao("", perguntas_pote=[self._pergunta_fim_unidade(prod)])

    def _preparar_contagem(self, prep):
        """'tenho 80 luvas', 'o gel tá com uns 300 ml', 'sobrou meio pote de argila', 'tenho 2 frascos de tônico'.

        Produto por unidade: a quantidade contada vira o estoque.
        Produto de pote, na medida do produto (ml, g, U): é o que sobra no pote ABERTO.
        Produto de pote, em embalagens: a parte inteira são as FECHADAS; a fração ('meio'), o aberto.
        A diferença para a conta do sistema vira ajuste (entra no custo dos produtos usados).
        """
        a, d = prep.acao, prep.dados
        prod = self._escolher(prep, "produto", "produto_id")
        data = self._data(prep)
        if prod is None:
            return
        if a.get("quantidade") is None:
            prep.perguntas.append(Pergunta("quantidade", f"Quanto tem de {prod['nome'].lower()}?"))
            return
        qtd = float(a["quantidade"])
        un, te = prod["unidade"], prod["tipo_embalagem"]
        d.update(produto_id=prod["id"], data=data)
        if prod["controle"] == "unidade":
            conv = self._qtd_base(prod, qtd, a.get("unidade"), padrao="base")
            if conv is None:
                prep.perguntas.append(Pergunta("unidade", f"São {_fmt(qtd)} {te}(s) ou {_fmt(qtd)} {un}?"))
                return
            d["real"] = conv[0]
            antes = prod["quantidade_em_estoque"]
            prep.resumo = (f"Contagem de {prod['nome']}: pela conta do sistema {_fmt(round(antes, 1))} {un}, você contou "
                           f"{_fmt(round(d['real'], 1))} {un}. Corrijo o estoque? Confirma?")
            return
        conv = self._qtd_base(prod, qtd, a.get("unidade"), padrao="base")
        if conv is None:
            prep.perguntas.append(Pergunta("unidade", f"São {_fmt(qtd)} {te}(s) ou {_fmt(qtd)} {un}?"))
            return
        pote = self.pote_aberto(prod["id"])
        aberto_antes = max(pote["capacidade"] - pote["consumo_estimado"], 0) if pote else 0
        if conv[1] == "embalagem":
            fechadas, frac = int(qtd), qtd - int(qtd)
            d["fechadas"] = fechadas
            texto = f"{fechadas} {te}(s) fechad{art(te)}(s)"
            if frac > 1e-9:
                d["aberto"] = frac * prod["tamanho_embalagem"]
                texto += f" + {_fmt(round(d['aberto'], 1))} {un} n{art(te)} abert{art(te)}"
            else:
                texto += f" (o que sobra n{art(te)} abert{art(te)} não muda)"
        elif un == "un":      # "tenho 150 luvas": caixas fechadas + o que sobra na aberta
            tam = prod["tamanho_embalagem"]
            d["fechadas"] = int(conv[0] // tam)
            d["aberto"] = conv[0] - d["fechadas"] * tam
            texto = f"{_fmt(round(conv[0], 1))} {un} ({d['fechadas']} {te}(s) fechad{art(te)}(s) + {_fmt(round(d['aberto'], 1))} n{art(te)} abert{art(te)})"
        else:
            if conv[0] > prod["tamanho_embalagem"] + 1e-9:
                prep.perguntas.append(Pergunta(
                    "quantidade", f"{art(te).upper()} {te} de {prod['nome'].lower()} tem {_fmt(prod['tamanho_embalagem'])} {un}. "
                                  f"Quanto sobra n{art(te)} {te} abert{art(te)}, em {un}?"))
                return
            d["aberto"] = conv[0]
            texto = f"{_fmt(round(conv[0], 1))} {un} n{art(te)} {te} abert{art(te)}"
        prep.resumo = (f"Contagem de {prod['nome']}: pela conta do sistema {self.descrever_estoque(prod)}; "
                       f"você contou {texto}. Corrijo o estoque? Confirma?")

    def _executar_contagem(self, prep):
        d = prep.dados
        prod = self.produto(d["produto_id"])
        custo, data = prod["custo_medio_unit"], d["data"]
        if prod["controle"] == "unidade":
            dif = prod["quantidade_em_estoque"] - d["real"]        # >0: usou mais que a conta
            if abs(dif) > 1e-9:
                self._mov(prod["id"], "ajuste", dif, dif * custo, data, motivo="contagem")
            self.conn.execute("UPDATE produtos SET quantidade_em_estoque = ? WHERE id = ?", (d["real"], prod["id"]))
            return Execucao(f"Estoque de {prod['nome']} corrigido para {_fmt(round(d['real'], 1))} {prod['unidade']}.")
        if "aberto" in d:
            pote = self.pote_aberto(prod["id"]) or self._abrir_pote(self.produto(prod["id"]), data)
            if pote is None:        # não havia nenhuma embalagem: a que ela contou entra como estava na prateleira
                cur = self.conn.execute(
                    "INSERT INTO potes (produto_id, capacidade, limite_proxima_pergunta, status, data_abertura, "
                    "usado_em_calibracao) VALUES (?, ?, ?, 'aberto', ?, 1)",
                    (prod["id"], prod["tamanho_embalagem"], prod["tamanho_embalagem"], data.isoformat()))
                pote = self._um("SELECT * FROM potes WHERE id = ?", cur.lastrowid)
                self._mov(prod["id"], "ajuste", -prod["tamanho_embalagem"], -prod["tamanho_embalagem"] * custo, data,
                          motivo="contagem (embalagem não registrada)", pote_id=pote["id"])
            resto_antes = pote["capacidade"] - pote["consumo_estimado"]
            dif = resto_antes - d["aberto"]
            if abs(dif) > 1e-9:
                self._mov(prod["id"], "ajuste", dif, dif * custo, data, motivo="contagem (pote aberto)", pote_id=pote["id"])
            novo_consumo = pote["capacidade"] - d["aberto"]
            self.conn.execute("UPDATE potes SET consumo_estimado = ?, limite_proxima_pergunta = MAX(limite_proxima_pergunta, ?), "
                              "aguardando_resposta = 0 WHERE id = ?", (novo_consumo, pote["capacidade"], pote["id"]))
        if "fechadas" in d:
            prod = self.produto(prod["id"])        # o aberto pode ter saído de uma fechada
            dif = sum(self._tamanhos_fechadas(prod)) - d["fechadas"] * prod["tamanho_embalagem"]
            if abs(dif) > 1e-9:
                self._mov(prod["id"], "ajuste", dif, dif * custo, data, motivo="contagem (embalagens fechadas)")
            self._guardar_fechadas(prod["id"], [prod["tamanho_embalagem"]] * d["fechadas"], prod["tamanho_embalagem"])
        return Execucao(f"Estoque de {prod['nome']} corrigido: {self.descrever_estoque(self.produto(prod['id']))}.")

    def _preparar_taxa(self, prep):
        """'a taxa do débito agora é 1,9%', 'a taxa da Stone em 10x é 7%'. Vale para as vendas daqui para frente."""
        a, d = prep.acao, prep.dados
        formas = {f["forma"]: f for f in self.formas_pagamento()}
        forma = self.FORMAS.get(norm(a.get("forma_pagamento")) or "", None)
        n = int(float(a.get("parcelas") or 0))
        if forma == "credito" and n > 1:
            forma = "credito_parcelado"
        if forma not in formas:
            prep.perguntas.append(Pergunta("forma_pagamento", "Qual forma de pagamento mudou de taxa?",
                                           [{"rotulo": f["nome"], "valor": {"forma_pagamento": f["forma"]}}
                                            for f in formas.values()]))
            return
        cartao = forma in ("debito", "credito", "credito_parcelado")
        mid, nome_maq = None, None
        if cartao:
            if a.get("maquininha"):
                mid = self.maquininha_por_nome(a["maquininha"])
                if mid is None and not a.get("criar_maquininha"):
                    nome = a["maquininha"].strip().title()
                    prep.perguntas.append(Pergunta("maquininha", f"Não tenho a maquininha {nome} cadastrada. Cadastro agora?",
                                                   [{"rotulo": f"Cadastrar a {nome}", "valor": {"criar_maquininha": True}}] +
                                                   [{"rotulo": f"Não, é a {m['nome']}", "valor": {"maquininha": m["nome"]}}
                                                    for m in self.maquininhas()]))
                    return
            mid = mid or (None if a.get("criar_maquininha") else self.maquininha_padrao())
            nome_maq = a["maquininha"].strip().title() if mid is None else \
                self._um("SELECT nome FROM maquininhas WHERE id = ?", mid)[0]
        if a.get("taxa") is None:
            prep.perguntas.append(Pergunta("taxa", f"Qual a nova taxa do {formas[forma]['nome'].lower()}, em %?"))
            return
        nova = float(a["taxa"])
        nova = nova / 100 if nova >= 1 else nova
        if not 0 <= nova < 0.5:
            prep.perguntas.append(Pergunta("taxa", f"{nova * 100:.2f}% parece alto. Qual a taxa, em %?".replace(".", ",")))
            return
        atual = self.taxa_de(forma, n or (2 if forma == "credito_parcelado" else 1), mid) if mid else (
            self.taxa_de(forma) if not cartao else 0.0)
        d.update(forma=forma, taxa=nova, maquininha_id=mid, parcelas=n or None, criar=nome_maq if mid is None and cartao else None)
        fmt = lambda x: f"{x * 100:.2f}%".replace(".", ",")
        onde = ""
        if cartao:
            faixa = ""
            if forma == "credito_parcelado" and mid:
                fx = self._um("SELECT parcelas_min, parcelas_max FROM taxas_maquininha WHERE maquininha_id = ? AND forma = 'credito' "
                              "AND ? BETWEEN parcelas_min AND parcelas_max", mid, n or 2)
                faixa = f" de {fx[0]} a {fx[1]}x" if fx and n else " (todas as faixas)" if not n else ""
            onde = f"{faixa} na {nome_maq}" + (" (maquininha nova)" if d["criar"] else "")
        prep.resumo = (f"Taxa do {formas[forma]['nome'].lower()}{onde}: de {fmt(atual)} para {fmt(nova)}. Vale para as "
                       f"vendas de agora em diante; as antigas continuam com a taxa da época. Confirma?")

    def _executar_taxa(self, prep):
        d = prep.dados
        mid = d.get("maquininha_id")
        if d.get("criar"):
            mid = self.cadastrar_maquininha(d["criar"])
        self.definir_taxa(d["forma"], d["taxa"], maquininha_id=mid, parcelas=d.get("parcelas"))
        return Execucao("Taxa atualizada." + (f" Maquininha {d['criar']} cadastrada (as outras taxas dela estão em 0%: "
                                              f"confira em ⚙️ → Formas de pagamento)." if d.get("criar") else ""))

    # ------------------------------------------------------------------ corrigir, cancelar e estornar registros
    ALVOS = ("venda", "venda_produto", "combo", "compra", "despesa")

    def _anotar(self, acao, tabela, registro_id, antes, depois=None):
        """Histórico: toda correção guarda como era e como ficou."""
        conv = lambda x: json.dumps(dict(x) if x is not None else None, ensure_ascii=False, default=str)
        self.conn.execute("INSERT INTO alteracoes (momento, acao, tabela, registro_id, antes, depois) VALUES (?, ?, ?, ?, ?, ?)",
                          (datetime.now().isoformat(timespec="seconds"), acao, tabela, registro_id, conv(antes),
                           conv(depois) if depois is not None else None))

    def _candidatos_registro(self, alvo, a):
        """Registros que casam com o que ela disse (mais recentes primeiro): [(id, rótulo)]."""
        filtros, args = [], []
        per = resolver_periodo(a.get("data_texto"), self.hoje()) if a.get("data_texto") else None
        if per and per[0]:
            filtros.append("t.data BETWEEN ? AND ?")
            args += [per[0].isoformat(), per[1].isoformat()]
        if a.get("cliente") and alvo in ("venda", "venda_produto", "combo"):
            n = norm(a["cliente"])
            filtros.append("(c.nome_norm = ? OR c.nome_norm LIKE ?)")
            args += [n, n + " %"]
        if a.get("_id"):
            filtros.append("t.id = ?")
            args.append(a["_id"])
        onde = (" AND " + " AND ".join(filtros)) if filtros else ""
        if alvo == "venda":
            if a.get("procedimento"):
                ids = self.candidatos("procedimento", a["procedimento"]) or [0]
                onde += f" AND t.procedimento_id IN ({','.join('?' * len(ids))})"
                args += ids
            linhas = self._todos(f"SELECT t.id, t.data, t.valor, p.nome AS item, c.nome AS cli FROM vendas t "
                                 f"JOIN procedimentos p ON p.id = t.procedimento_id JOIN clientes c ON c.id = t.cliente_id "
                                 f"WHERE 1=1 {onde} ORDER BY t.data DESC, t.id DESC LIMIT 8", *args)
            return [(l["id"], f"{l['data'][8:10]}/{l['data'][5:7]} · {l['item']} · {l['cli']} · {brl(l['valor'])}") for l in linhas]
        if alvo == "venda_produto":
            if a.get("produto"):
                ids = self.candidatos("produto", a["produto"]) or [0]
                onde += f" AND t.produto_id IN ({','.join('?' * len(ids))})"
                args += ids
            linhas = self._todos(f"SELECT t.id, t.data, t.valor, p.nome AS item, c.nome AS cli FROM vendas_produtos t "
                                 f"JOIN produtos p ON p.id = t.produto_id LEFT JOIN clientes c ON c.id = t.cliente_id "
                                 f"WHERE t.combo_id IS NULL {onde} ORDER BY t.data DESC, t.id DESC LIMIT 8", *args)
            return [(l["id"], f"{l['data'][8:10]}/{l['data'][5:7]} · {l['item']} · {l['cli'] or 'sem cliente'} · "
                              f"{brl(l['valor'])}") for l in linhas]
        if alvo == "combo":
            linhas = self._todos(f"SELECT t.id, t.data, t.valor, t.descricao AS item, c.nome AS cli FROM combos t "
                                 f"JOIN clientes c ON c.id = t.cliente_id WHERE 1=1 {onde} ORDER BY t.data DESC, t.id DESC LIMIT 8",
                                 *args)
            return [(l["id"], f"{l['data'][8:10]}/{l['data'][5:7]} · combo {l['item']} · {l['cli']} · {brl(l['valor'])}")
                    for l in linhas]
        if alvo == "compra":
            if a.get("produto"):
                ids = self.candidatos("produto", a["produto"]) or [0]
                onde += f" AND t.produto_id IN ({','.join('?' * len(ids))})"
                args += ids
            linhas = self._todos(f"SELECT t.id, t.data, t.valor, t.quantidade, p.nome AS item, p.tamanho_embalagem AS tam, "
                                 f"p.tipo_embalagem AS te FROM movimentacoes_estoque t JOIN produtos p ON p.id = t.produto_id "
                                 f"WHERE t.tipo = 'compra' {onde.replace('c.nome_norm', 'NULL')} "
                                 f"ORDER BY t.data DESC, t.id DESC LIMIT 8", *args)
            return [(l["id"], f"{l['data'][8:10]}/{l['data'][5:7]} · compra de {_fmt(round(l['quantidade'] / l['tam'], 2))} "
                              f"{l['te']}(s) de {l['item']} · {brl(l['valor'])}") for l in linhas]
        if alvo == "despesa":
            if a.get("descricao"):
                onde += " AND lower(t.descricao) LIKE ?"
                args.append(f"%{(a['descricao'] or '').lower()}%")
            linhas = self._todos(f"SELECT t.id, t.data, t.valor, t.descricao AS item FROM despesas t "
                                 f"WHERE COALESCE(t.origem, '') = '' {onde} ORDER BY t.data DESC, t.id DESC LIMIT 8", *args)
            return [(l["id"], f"{l['data'][8:10]}/{l['data'][5:7]} · {l['item']} · {brl(l['valor'])}") for l in linhas]
        return []

    def _preparar_correcao(self, prep):
        """'errei, a limpeza da Ana de ontem foi 150', 'apaga a última venda', 'a Ana desistiu do combo, devolvi 500'."""
        a, d = prep.acao, prep.dados
        alvo, acao = a.get("alvo"), a.get("correcao")
        if alvo not in self.ALVOS:
            prep.perguntas.append(Pergunta("alvo", "O que você quer corrigir?", [
                {"rotulo": "Um atendimento", "valor": {"alvo": "venda"}},
                {"rotulo": "Uma venda de produto", "valor": {"alvo": "venda_produto"}},
                {"rotulo": "Um combo", "valor": {"alvo": "combo"}},
                {"rotulo": "Uma compra", "valor": {"alvo": "compra"}},
                {"rotulo": "Uma despesa", "valor": {"alvo": "despesa"}}]))
            return
        if acao not in ("editar", "cancelar", "estornar"):
            prep.perguntas.append(Pergunta("correcao", "O que fazer com ele?", [
                {"rotulo": "Corrigir um dado", "valor": {"correcao": "editar"}},
                {"rotulo": "Apagar (foi registrado por engano)", "valor": {"correcao": "cancelar"}},
                {"rotulo": "Devolver dinheiro à cliente", "valor": {"correcao": "estornar"}}]))
            return
        if acao == "estornar" and alvo not in ("venda", "venda_produto", "combo"):
            prep.perguntas.append(Pergunta("correcao", "Devolução só existe para vendas. Quer apagar o registro?",
                                           [{"rotulo": "Apagar", "valor": {"correcao": "cancelar"}}]))
            return
        rid = a.get("registro_id")
        if not rid:
            cands = self._candidatos_registro(alvo, a)
            if not cands:
                prep.avisos.append("não encontrei esse registro")
                prep.perguntas.append(Pergunta("data_texto", "Não encontrei esse registro. De que dia ele é?"))
                return
            if len(cands) > 1 and not a.get("ultimo"):
                prep.perguntas.append(Pergunta("registro_id", "Qual destes?",
                                               [{"rotulo": r, "valor": {"registro_id": i}} for i, r in cands[:6]]))
                return
            rid = cands[0][0]
        achado = self._candidatos_registro(alvo, {"_id": rid})
        rotulo = achado[0][1] if achado else f"registro {rid}"
        d.update(alvo=alvo, acao=acao, registro_id=rid)
        if acao == "cancelar":
            erro = self._pode_cancelar(alvo, rid)
            if erro:
                prep.perguntas.append(Pergunta("correcao", erro + " Quer fazer outra coisa?", [
                    {"rotulo": "Devolver dinheiro à cliente", "valor": {"correcao": "estornar"}}] if alvo == "combo" else []))
                return
            efeito = {"venda": "Os produtos usados voltam ao estoque; parcelas e taxa somem.",
                      "venda_produto": "O produto volta ao estoque; parcelas e taxa somem.",
                      "combo": "As sessões, os produtos e as parcelas do combo somem.",
                      "compra": "O produto sai do estoque e o custo médio volta ao que era; parcelas somem.",
                      "despesa": "As parcelas dela (se houver) somem."}[alvo]
            prep.resumo = f"Apagar {rotulo}. {efeito} Confirma?"
            return
        if acao == "estornar":
            pago = self._valor_pago(alvo, rid)
            valor = float(a["valor"]) if a.get("valor") is not None else None
            if valor is None:
                prep.perguntas.append(Pergunta("valor", f"Quanto você devolveu? (foi pago {brl(pago)})"))
                return
            if valor <= 0 or valor > pago + 0.005:
                prep.perguntas.append(Pergunta("valor", f"O valor devolvido precisa ser até {brl(pago)}. Quanto foi?"))
                return
            d["valor"] = valor
            extra = " As sessões que ainda não foram feitas são canceladas." if alvo == "combo" else ""
            prep.resumo = (f"Devolução de {brl(valor)} de {rotulo}. Sai do faturamento e do caixa hoje.{extra} Confirma?")
            return
        # editar
        mudancas = {}
        if a.get("valor") is not None:
            mudancas["valor"] = float(a["valor"])
        if a.get("nova_data"):
            nd = resolver_data(a["nova_data"], self.hoje())
            dia = re.fullmatch(r"(?:dia\s*)?(\d{1,2})", str(a["nova_data"]).strip().lower())
            if nd is None and dia:              # "no dia 10": dia 10 deste mês (ou do mês passado, se ainda não chegou)
                hoje = self.hoje()
                try:
                    nd = date(hoje.year, hoje.month, int(dia.group(1)))
                    if nd > hoje:
                        ano, mes = _somar_meses(hoje.year, hoje.month, -1)
                        nd = date(ano, mes, int(dia.group(1)))
                except ValueError:
                    nd = None
            if nd is None:
                prep.perguntas.append(Pergunta("nova_data", "Não entendi a data nova. Qual é (dd/mm)?"))
                return
            mudancas["data"] = nd
        if a.get("forma_pagamento") or a.get("parcelas"):
            mudancas["forma_pagamento"] = a.get("forma_pagamento")
            mudancas["parcelas"] = a.get("parcelas")
        if a.get("descricao_nova"):
            mudancas["descricao"] = a["descricao_nova"]
        if not mudancas:
            prep.perguntas.append(Pergunta("valor", "O que muda? Diga o valor certo (ou a data, ou a forma de pagamento)."))
            return
        if alvo == "combo":
            prep.perguntas.append(Pergunta("correcao", "Combo não se edita: dá para apagar (se nenhuma sessão foi feita) "
                                                       "ou devolver dinheiro.", [
                {"rotulo": "Apagar", "valor": {"correcao": "cancelar"}},
                {"rotulo": "Devolver dinheiro", "valor": {"correcao": "estornar"}}]))
            return
        if alvo == "compra" and "valor" in mudancas:     # mudar o valor refaz a compra (recalcula o custo médio)
            erro = self._pode_cancelar("compra", rid)
            if erro:
                prep.perguntas.append(Pergunta("correcao", erro.replace("não dá para apagar", "não dá para mudar o valor")))
                return
        d["mudancas"] = mudancas
        partes = []
        if "valor" in mudancas:
            partes.append(f"valor para {brl(mudancas['valor'])}")
        if "data" in mudancas:
            partes.append(f"data para {mudancas['data']:%d/%m/%Y}")
        if "forma_pagamento" in mudancas:
            partes.append(f"pagamento para {mudancas['forma_pagamento'] or ''}{' ' + str(mudancas['parcelas']) + 'x' if mudancas.get('parcelas') else ''}".strip())
        if "descricao" in mudancas:
            partes.append(f"descrição para '{mudancas['descricao']}'")
        prep.resumo = f"Corrigir {rotulo}: " + ", ".join(partes) + ". Confirma?"

    def _valor_pago(self, alvo, rid):
        tabela = {"venda": "vendas", "venda_produto": "vendas_produtos", "combo": "combos"}[alvo]
        pago = self._um(f"SELECT valor FROM {tabela} WHERE id = ?", rid)[0]
        ja = self._um("SELECT COALESCE(SUM(valor), 0) FROM estornos WHERE origem = ? AND origem_id = ?", tabela, rid)[0]
        return pago - ja

    def _pode_cancelar(self, alvo, rid):
        """None se pode; senão, o motivo."""
        if alvo == "combo":
            usados = self._um("SELECT COALESCE(SUM(usados), 0) FROM combo_itens WHERE combo_id = ?", rid)[0]
            if usados:
                return f"Esse combo já teve {usados} sessão(ões) feita(s): não dá para apagar."
        if alvo == "compra":
            m = self._um("SELECT * FROM movimentacoes_estoque WHERE id = ?", rid)
            prod = self.produto(m["produto_id"])
            if prod["controle"] == "unidade":
                if prod["quantidade_em_estoque"] + 1e-9 < m["quantidade"]:
                    return "Parte dessa compra já foi usada: não dá para apagar. Se o estoque estiver errado, faça uma contagem."
            else:
                n = int(round(m["quantidade"] / prod["tamanho_embalagem"]))
                if prod["embalagens_fechadas"] < n:
                    return ("Parte dessa compra já foi aberta ou usada: não dá para apagar. Se o estoque estiver errado, "
                            "faça uma contagem.")
        return None

    def _devolver_movimento(self, m):
        """Desfaz o efeito de uma saída de estoque (consumo ou venda) e apaga a movimentação."""
        prod = self.produto(m["produto_id"])
        q = m["quantidade"]
        if prod["controle"] == "unidade":
            self.conn.execute("UPDATE produtos SET quantidade_em_estoque = quantidade_em_estoque + ? WHERE id = ?",
                              (q, prod["id"]))
        elif m["tipo"] == "venda" and abs(q / prod["tamanho_embalagem"] - round(q / prod["tamanho_embalagem"])) < 1e-9:
            k = int(round(q / prod["tamanho_embalagem"]))       # embalagens fechadas vendidas voltam fechadas
            self._guardar_fechadas(prod["id"], self._tamanhos_fechadas(prod) + [prod["tamanho_embalagem"]] * k,
                                   prod["tamanho_embalagem"])
        else:
            pote = self._um("SELECT * FROM potes WHERE id = ?", m["pote_id"]) if m["pote_id"] else self.pote_aberto(prod["id"])
            if pote and pote["status"] == "aberto":
                self.conn.execute("UPDATE potes SET consumo_estimado = MAX(consumo_estimado - ?, 0), "
                                  "qtd_procedimentos = MAX(qtd_procedimentos - ?, 0) WHERE id = ?",
                                  (q, 1 if m["tipo"] == "consumo" else 0, pote["id"]))
            elif pote:
                # a embalagem já acabou: o uso real dela já foi confirmado, então o custo fica (vira ajuste)
                self._mov(prod["id"], "ajuste", q, m["valor"], date.fromisoformat(m["data"]),
                          motivo="cancelamento (a embalagem já tinha acabado)", pote_id=pote["id"])
        self.conn.execute("DELETE FROM movimentacoes_estoque WHERE id = ?", (m["id"],))

    def _apagar_pagamento(self, tabela, rid):
        self.conn.execute("DELETE FROM pagamentos WHERE origem = ? AND origem_id = ?", (tabela, rid))
        self.conn.execute("DELETE FROM parcelas WHERE origem = ? AND origem_id = ?", (tabela, rid))
        self.conn.execute("DELETE FROM despesas WHERE origem = ? AND origem_id = ?", (tabela, rid))

    def _cancelar(self, alvo, rid):
        if alvo == "venda":
            v = self._um("SELECT * FROM vendas WHERE id = ?", rid)
            self._anotar("cancelar", "vendas", rid, v)
            for m in self._todos("SELECT * FROM movimentacoes_estoque WHERE venda_id = ?", rid):
                self._devolver_movimento(m)
            if v["combo_item_id"]:
                self.conn.execute("UPDATE combo_itens SET usados = MAX(usados - 1, 0) WHERE id = ?", (v["combo_item_id"],))
            self._apagar_pagamento("vendas", rid)
            # o horário da agenda que apontava para esta venda volta a ficar "sem resposta" (veio ou faltou?)
            self.conn.execute("UPDATE agendamentos SET venda_id = NULL, status = 'agendado' WHERE venda_id = ?", (rid,))
            self.conn.execute("DELETE FROM vendas WHERE id = ?", (rid,))
        elif alvo == "venda_produto":
            v = self._um("SELECT * FROM vendas_produtos WHERE id = ?", rid)
            self._anotar("cancelar", "vendas_produtos", rid, v)
            for m in self._todos("SELECT * FROM movimentacoes_estoque WHERE venda_produto_id = ?", rid):
                self._devolver_movimento(m)
            self._apagar_pagamento("vendas_produtos", rid)
            self.conn.execute("DELETE FROM vendas_produtos WHERE id = ?", (rid,))
        elif alvo == "combo":
            cb = self._um("SELECT * FROM combos WHERE id = ?", rid)
            self._anotar("cancelar", "combos", rid, cb)
            for vp in self._todos("SELECT id FROM vendas_produtos WHERE combo_id = ?", rid):
                for m in self._todos("SELECT * FROM movimentacoes_estoque WHERE venda_produto_id = ?", vp["id"]):
                    self._devolver_movimento(m)
                self.conn.execute("DELETE FROM vendas_produtos WHERE id = ?", (vp["id"],))
            self.conn.execute("DELETE FROM combo_itens WHERE combo_id = ?", (rid,))
            self._apagar_pagamento("combos", rid)
            self.conn.execute("DELETE FROM combos WHERE id = ?", (rid,))
        elif alvo == "despesa":
            dsp = self._um("SELECT * FROM despesas WHERE id = ?", rid)
            self._anotar("cancelar", "despesas", rid, dsp)
            self._apagar_pagamento("despesas", rid)
            self.conn.execute("DELETE FROM despesas WHERE id = ?", (rid,))
        elif alvo == "compra":
            m = self._um("SELECT * FROM movimentacoes_estoque WHERE id = ?", rid)
            prod = self.produto(m["produto_id"])
            self._anotar("cancelar", "movimentacoes_estoque", rid, m)
            estoque = self.estoque_base(prod)
            resto = estoque - m["quantidade"]
            # custo médio como se a compra não tivesse existido
            custo = ((prod["custo_medio_unit"] * estoque - m["valor"]) / resto) if resto > 1e-9 else prod["custo_medio_unit"]
            if prod["controle"] == "unidade":
                self.conn.execute("UPDATE produtos SET quantidade_em_estoque = quantidade_em_estoque - ? WHERE id = ?",
                                  (m["quantidade"], prod["id"]))
            else:
                self._tirar_fechadas(prod, int(round(m["quantidade"] / prod["tamanho_embalagem"])))
            self.conn.execute("UPDATE produtos SET custo_medio_unit = ? WHERE id = ?", (max(custo, 0), prod["id"]))
            self._apagar_pagamento("movimentacoes_estoque", rid)
            self.conn.execute("DELETE FROM movimentacoes_estoque WHERE id = ?", (rid,))

    def _executar_correcao(self, prep):
        d = prep.dados
        alvo, acao, rid = d["alvo"], d["acao"], d["registro_id"]
        if acao == "cancelar":
            self._cancelar(alvo, rid)
            return Execucao("Registro apagado. Estoque, parcelas e taxas voltaram como antes.")
        if acao == "estornar":
            tabela = {"venda": "vendas", "venda_produto": "vendas_produtos", "combo": "combos"}[alvo]
            reg = self._um(f"SELECT * FROM {tabela} WHERE id = ?", rid)
            self.conn.execute("INSERT INTO estornos (origem, origem_id, cliente_id, descricao, valor, data) VALUES (?, ?, ?, ?, ?, ?)",
                              (tabela, rid, reg["cliente_id"], "devolução", d["valor"], self.hoje().isoformat()))
            msg = f"Devolução de {brl(d['valor'])} registrada."
            if alvo == "combo":
                faltavam = self._um("SELECT COALESCE(SUM(quantidade - usados), 0) FROM combo_itens WHERE combo_id = ?", rid)[0]
                self.conn.execute("UPDATE combo_itens SET quantidade = usados WHERE combo_id = ?", (rid,))
                if faltavam:
                    msg += f" As {faltavam} sessões que faltavam foram canceladas."
            self._anotar("estornar", tabela, rid, reg, {"valor_devolvido": d["valor"]})
            return Execucao(msg)
        # editar
        mud = d["mudancas"]
        if alvo == "compra" and "valor" in mud:
            m = self._um("SELECT * FROM movimentacoes_estoque WHERE id = ?", rid)
            prod = self.produto(m["produto_id"])
            data = mud.get("data") or date.fromisoformat(m["data"])
            self._cancelar("compra", rid)
            nova = self.preparar({"intent": "registrar_compra", "produto_id": prod["id"],
                                  "quantidade": round(m["quantidade"] / prod["tamanho_embalagem"], 4),
                                  "unidade": prod["tipo_embalagem"], "valor": mud.get("valor", m["valor"]),
                                  "tipo_valor": "total", "valor_confirmado": True, "data_texto": f"{data:%d/%m/%Y}",
                                  "forma_pagamento": mud.get("forma_pagamento", m["forma_pagamento"]),
                                  "parcelas": mud.get("parcelas", m["parcelas"])})
            self.executar(nova)
            return Execucao("Compra corrigida (o custo médio foi recalculado).")
        tabela = {"venda": "vendas", "venda_produto": "vendas_produtos", "despesa": "despesas",
                  "compra": "movimentacoes_estoque"}[alvo]
        antes = self._um(f"SELECT * FROM {tabela} WHERE id = ?", rid)
        valor = mud.get("valor", antes["valor"])
        data = mud.get("data") or date.fromisoformat(antes["data"])
        forma = self.FORMAS.get(norm(mud.get("forma_pagamento")) or "", None) if "forma_pagamento" in mud else antes["forma_pagamento"]
        n = int(mud.get("parcelas") or (antes["parcelas"] if "forma_pagamento" not in mud else 1) or 1)
        if forma == "credito_parcelado":
            forma = "credito"
        self.conn.execute(f"UPDATE {tabela} SET valor = ?, data = ? WHERE id = ?", (valor, data.isoformat(), rid))
        if "descricao" in mud and alvo == "despesa":
            self.conn.execute("UPDATE despesas SET descricao = ? WHERE id = ?", (mud["descricao"], rid))
        if "data" in mud and alvo == "venda":
            self.conn.execute("UPDATE movimentacoes_estoque SET data = ? WHERE venda_id = ?", (data.isoformat(), rid))
        # pagamento refeito com o valor, a data e a forma novos (pago dividido: as partes na mesma proporção)
        divisao = None
        if antes["forma_pagamento"] == "dividido" and "forma_pagamento" not in mud and antes["valor"]:
            fator = valor / antes["valor"]
            divisao = [{"forma": p["forma"], "n": p["parcelas"], "valor": p["valor"] * fator,
                        "maquininha_id": p["maquininha_id"], "taxa": p["taxa"]}
                       for p in self._todos("SELECT * FROM pagamentos WHERE origem = ? AND origem_id = ?", tabela, rid)]
        self._apagar_pagamento(tabela, rid)
        sentido = "saida" if alvo in ("despesa", "compra") else "entrada"
        desc = antes["descricao"] if alvo == "despesa" else "compra corrigida" if alvo == "compra" else "venda corrigida"
        fake = Preparacao(intent="corrigir", acao={}, dados={"data": data, "registro": (tabela, [rid], valor, sentido, desc),
                                                              "pagamento": (forma, n)})
        if divisao:
            fake.dados["divisao"] = divisao
        self._gravar_pagamento(fake)
        self._anotar("editar", tabela, rid, antes, self._um(f"SELECT * FROM {tabela} WHERE id = ?", rid))
        return Execucao("Registro corrigido.")

    # ------------------------------------------------------------------ mudar o cadastro pelo chat
    ALTERACOES = ("preco", "trocar_produto", "quantidade", "adicionar_produto", "remover_produto", "novo_procedimento")

    def _receita(self, proc_id):
        return {l["produto_id"]: l for l in self._todos("SELECT * FROM receita_procedimento WHERE procedimento_id = ?",
                                                        proc_id)}

    def _qtd_do_produto(self, prep, prod, qtd, unidade, campo="quantidade"):
        """'8 ml', '2 luvas', '1 frasco' -> quantidade na medida do produto (ou pergunta)."""
        if qtd is None:
            prep.perguntas.append(Pergunta(campo, f"Quanto de {prod['nome'].lower()} vai por atendimento, "
                                                  f"em {prod['unidade']}?"))
            return None
        conv = self._qtd_base(prod, float(qtd), unidade, padrao="base")
        if conv is None:
            prep.perguntas.append(Pergunta(campo, f"Não entendi a medida. Quanto de {prod['nome'].lower()} por "
                                                  f"atendimento, em {prod['unidade']}?"))
            return None
        return conv[0]

    def _produto_por_nome(self, prep, termo, campo):
        """Resolve um produto que não é o campo 'produto' principal (ex.: o que SAI numa troca)."""
        ids = self.candidatos("produto", termo)
        if len(ids) == 1:
            return self.produto(ids[0])
        todos = ids or [r["id"] for r in self._todos("SELECT id FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")]
        prep.perguntas.append(Pergunta(campo, f"Qual produto sai: '{termo}' é qual destes?",
                                       [{"rotulo": self.produto(i)["nome"], "valor": {campo: self.produto(i)["nome"]}}
                                        for i in todos]))
        return None

    def _preparar_alteracao(self, prep):
        """Mudanças no cadastro ditas no chat. Nada muda no passado: o lucro dos atendimentos antigos continua
        com o que foi usado na época; a mudança vale para os próximos."""
        a, d = prep.acao, prep.dados
        tipo = a.get("alteracao")
        if tipo not in self.ALTERACOES:
            prep.perguntas.append(Pergunta("alteracao", "O que você quer mudar?", [
                {"rotulo": "Preço de um procedimento", "valor": {"alteracao": "preco"}},
                {"rotulo": "Produto usado num procedimento", "valor": {"alteracao": "trocar_produto"}},
                {"rotulo": "Quanto um procedimento usa", "valor": {"alteracao": "quantidade"}},
                {"rotulo": "Procedimento novo", "valor": {"alteracao": "novo_procedimento"}}]))
            return
        d["tipo"] = tipo
        if tipo == "novo_procedimento":
            return self._preparar_procedimento_novo(prep)
        proc = self._escolher(prep, "procedimento", "procedimento_id")
        if proc is None:
            return
        d["procedimento_id"] = proc["id"]
        receita = self._receita(proc["id"])
        if tipo == "preco":
            if a.get("valor") is None:
                prep.perguntas.append(Pergunta("valor", f"Qual o novo preço de {proc['nome'].lower()}?"))
                return
            d["valor"] = float(a["valor"])
            prep.resumo = (f"Preço de tabela de {proc['nome']}: de {brl(proc['preco_padrao'])} para {brl(d['valor'])}. "
                           f"Vale para as próximas vendas. Confirma?")
            return
        prod = self._escolher(prep, "produto", "produto_id")
        if prod is None:
            return
        d["produto_id"] = prod["id"]
        un = prod["unidade"]
        if tipo == "remover_produto":
            if prod["id"] not in receita:
                prep.perguntas.append(Pergunta("produto", f"{prod['nome']} não está em {proc['nome']}. Qual produto sai?",
                                               [{"rotulo": self.produto(i)["nome"], "valor": {"produto": self.produto(i)["nome"]}}
                                                for i in receita]))
                return
            if len(receita) == 1:
                prep.perguntas.append(Pergunta("produto", f"{prod['nome']} é o único produto de {proc['nome']}: todo "
                                                          f"procedimento precisa de pelo menos um. Qual produto entra no lugar?"))
                return
            prep.resumo = (f"{proc['nome']}: tirar {prod['nome']} ({_fmt(receita[prod['id']]['quantidade'])} {un} por "
                           f"atendimento). Vale para os próximos atendimentos. Confirma?")
            return
        if tipo == "trocar_produto":
            if not a.get("produto_sai"):
                opcoes = [{"rotulo": self.produto(i)["nome"], "valor": {"produto_sai": self.produto(i)["nome"]}}
                          for i in receita if i != prod["id"]]
                prep.perguntas.append(Pergunta("produto_sai", f"{prod['nome']} entra no lugar de qual produto?", opcoes))
                return
            sai = self._produto_por_nome(prep, a["produto_sai"], "produto_sai")
            if sai is None:
                return
            if sai["id"] not in receita:
                prep.perguntas.append(Pergunta("produto_sai", f"{sai['nome']} não está em {proc['nome']}. Qual sai?",
                                               [{"rotulo": self.produto(i)["nome"], "valor": {"produto_sai": self.produto(i)["nome"]}}
                                                for i in receita]))
                return
            qtd = a.get("quantidade")
            if qtd is None and sai["unidade"] == un:      # mesma medida: fica a mesma quantidade
                qtd, unidade = receita[sai["id"]]["quantidade"], un
            else:
                unidade = a.get("unidade")
            base = self._qtd_do_produto(prep, prod, qtd, unidade)
            if base is None:
                return
            d.update(sai_id=sai["id"], quantidade=base)
            prep.resumo = (f"{proc['nome']}: tirar {sai['nome']} ({_fmt(receita[sai['id']]['quantidade'])} {sai['unidade']}) "
                           f"e colocar {prod['nome']} ({_fmt(round(base, 2))} {un} por atendimento). "
                           f"Vale para os próximos atendimentos. Confirma?")
            return
        # quantidade / adicionar_produto
        base = self._qtd_do_produto(prep, prod, a.get("quantidade"), a.get("unidade"))
        if base is None:
            return
        d["quantidade"] = base
        if prod["id"] in receita:
            antes = receita[prod["id"]]["quantidade"]
            prep.resumo = (f"{proc['nome']}: {prod['nome']} de {_fmt(antes)} para {_fmt(round(base, 2))} {un} por "
                           f"atendimento. Vale para os próximos atendimentos. Confirma?")
        else:
            prep.resumo = (f"{proc['nome']}: colocar {prod['nome']} ({_fmt(round(base, 2))} {un} por atendimento). "
                           f"Vale para os próximos atendimentos. Confirma?")

    def _preparar_procedimento_novo(self, prep):
        """'comecei a fazer drenagem, 150, uso 2 luvas e 10 ml de óleo'."""
        a, d = prep.acao, prep.dados
        nome = (a.get("procedimento") or "").strip()
        if not nome:
            prep.perguntas.append(Pergunta("procedimento", "Qual o nome do procedimento novo?"))
            return
        nome = nome[0].upper() + nome[1:]
        existentes = [self.procedimento(i)["nome"] for i in self.candidatos("procedimento", nome)]
        if any(norm(x) == norm(nome) for x in existentes):
            prep.perguntas.append(Pergunta("procedimento", f"Já existe um procedimento chamado {nome}. Qual o nome do novo?"))
            return
        if a.get("valor") is None:
            prep.perguntas.append(Pergunta("valor", f"Quanto você vai cobrar por {nome.lower()}?"))
            return
        brutos = a.get("itens") or []
        if isinstance(brutos, str):
            brutos = [{"produto": x["nome"], "quantidade": x["quantidade"], "unidade": x.get("unidade")}
                      for x in self.interpretar_itens(brutos)]
        if not brutos:
            prep.perguntas.append(Pergunta("itens", f"O que {nome.lower()} usa por atendimento? Escreva tudo, com a "
                                                    f"quantidade (ex.: 2 luvas, 10 ml de óleo, 4 gazes)."))
            return
        itens = []
        for it in brutos:
            termo = it.get("produto") or it.get("nome")
            ids = self.candidatos("produto", termo)
            if len(ids) != 1 and str(termo).endswith("s"):
                ids = self.candidatos("produto", str(termo)[:-1])
            if len(ids) != 1:
                prep.perguntas.append(Pergunta("itens", f"Não achei o produto '{termo}' no cadastro. Escreva de novo o que "
                                                        f"{nome.lower()} usa (se for um produto novo, cadastre-o antes, "
                                                        f"numa compra ou em 🗂️ Cadastro)."))
                return
            prod = self.produto(ids[0])
            base = self._qtd_do_produto(prep, prod, it.get("quantidade"), it.get("unidade"), campo="itens")
            if base is None:
                return
            itens.append({"produto_id": prod["id"], "nome": prod["nome"], "quantidade": base, "unidade": prod["unidade"]})
        d.update(nome=nome, valor=float(a["valor"]), itens=itens)
        lista = ", ".join(f"{_fmt(round(i['quantidade'], 2))} {i['unidade']} de {i['nome']}" for i in itens)
        prep.resumo = f"Procedimento novo: {nome}, {brl(d['valor'])}, usando por atendimento: {lista}. Confirma?"

    def _executar_alteracao(self, prep):
        d = prep.dados
        tipo = d["tipo"]
        if tipo == "novo_procedimento":
            self.cadastrar_procedimento(d["nome"], d["valor"], produtos=[{"produto_id": i["produto_id"],
                                                                           "quantidade": i["quantidade"]} for i in d["itens"]])
            return Execucao(f"{d['nome']} cadastrado. Já dá para registrar atendimentos.")
        pid = d["procedimento_id"]
        if tipo == "preco":
            self.conn.execute("UPDATE procedimentos SET preco_padrao = ? WHERE id = ?", (d["valor"], pid))
        elif tipo == "remover_produto":
            self.conn.execute("DELETE FROM receita_procedimento WHERE procedimento_id = ? AND produto_id = ?",
                              (pid, d["produto_id"]))
        elif tipo == "trocar_produto":
            self.conn.execute("DELETE FROM receita_procedimento WHERE procedimento_id = ? AND produto_id = ?",
                              (pid, d["sai_id"]))
            self.adicionar_a_receita(pid, d["produto_id"], d["quantidade"])
        else:
            self.adicionar_a_receita(pid, d["produto_id"], d["quantidade"])
        return Execucao("Cadastro atualizado.")

    # ------------------------------------------------------------------ despesas fixas
    def despesas_fixas(self, so_ativas=False):
        return [dict(r) for r in self._todos(f"SELECT * FROM despesas_fixas {'WHERE ativa = 1' if so_ativas else ''} "
                                             f"ORDER BY dia, descricao")]

    def cadastrar_despesa_fixa(self, descricao, valor, dia, forma_pagamento=None):
        descricao = (descricao or "").strip()
        if not descricao or float(valor or 0) <= 0 or not 1 <= int(dia) <= 31:
            raise ValueError("Informe a descrição, o valor e o dia do mês (1 a 31).")
        existente = next((f for f in self.despesas_fixas() if norm(f["descricao"]) == norm(descricao)), None)
        if existente:          # a mesma conta: atualiza (ex.: o aluguel subiu)
            self.conn.execute("UPDATE despesas_fixas SET valor = ?, dia = ?, forma_pagamento = ?, ativa = 1 WHERE id = ?",
                              (float(valor), int(dia), forma_pagamento, existente["id"]))
            self.conn.commit()
            return existente["id"]
        fid = self.conn.execute("INSERT INTO despesas_fixas (descricao, valor, dia, forma_pagamento) VALUES (?, ?, ?, ?)",
                                (descricao, float(valor), int(dia), forma_pagamento)).lastrowid
        # a conta deste mês já foi lançada antes de virar fixa? então não pergunta de novo (senão lança em dobro)
        hoje = self.hoje()
        ini, fim = _mes(hoje.year, hoje.month)
        for dsp in self._todos("SELECT descricao, data FROM despesas WHERE data BETWEEN ? AND ? AND COALESCE(origem, '') = ''",
                               ini.isoformat(), fim.isoformat()):
            self._marcar_fixa_lancada(dsp["descricao"], date.fromisoformat(dsp["data"]))
        self.conn.commit()
        return fid

    def _vencimento_fixa(self, f, ano, mes):
        return date(ano, mes, min(int(f["dia"]), calendar.monthrange(ano, mes)[1]))

    def fixas_pendentes(self):
        """Despesas fixas que já venceram este mês e ainda não foram lançadas (nem adiadas para depois de hoje)."""
        hoje = self.hoje()
        mes = hoje.isoformat()[:7]
        return [f for f in self.despesas_fixas(so_ativas=True)
                if self._vencimento_fixa(f, hoje.year, hoje.month) <= hoje and f["ultimo_mes"] != mes
                and (not f["perguntar_de"] or f["perguntar_de"] <= hoje.isoformat())]

    def lancar_fixa(self, fid, valor=None):
        """'Sim, já paguei': lança a despesa do mês (na data do vencimento; se foi adiada, hoje)."""
        f = self._um("SELECT * FROM despesas_fixas WHERE id = ?", fid)
        hoje = self.hoje()
        data = hoje if f["perguntar_de"] else self._vencimento_fixa(f, hoje.year, hoje.month)
        prep = self.preparar({"intent": "registrar_despesa", "descricao": f["descricao"], "valor": float(valor or f["valor"]),
                              "data_texto": f"{data:%d/%m/%Y}", "forma_pagamento": f["forma_pagamento"]})
        if not prep.pronta:
            raise ValueError(prep.perguntas[0].texto if prep.perguntas else "Não consegui lançar a despesa.")
        self.executar(prep)
        self.conn.execute("UPDATE despesas_fixas SET ultimo_mes = ?, perguntar_de = NULL WHERE id = ?",
                          (hoje.isoformat()[:7], fid))
        self.conn.commit()
        return data

    def adiar_fixa(self, fid):
        """'Ainda não paguei': pergunta de novo amanhã."""
        self.conn.execute("UPDATE despesas_fixas SET perguntar_de = ? WHERE id = ?",
                          ((self.hoje() + timedelta(days=1)).isoformat(), fid))
        self.conn.commit()

    def _marcar_fixa_lancada(self, descricao, data):
        """Ela lançou 'paguei o aluguel' por conta própria: a fixa desse mês não pergunta mais."""
        n = norm(descricao) or ""
        for f in self.despesas_fixas(so_ativas=True):
            fn = norm(f["descricao"])
            if fn and (fn in n or n in fn) and f["ultimo_mes"] != data.isoformat()[:7]:
                self.conn.execute("UPDATE despesas_fixas SET ultimo_mes = ?, perguntar_de = NULL WHERE id = ?",
                                  (data.isoformat()[:7], f["id"]))

    def _preparar_despesa_fixa(self, prep):
        """'meu aluguel é 1200 todo dia 5'."""
        a, d = prep.acao, prep.dados
        if not a.get("descricao"):
            prep.perguntas.append(Pergunta("descricao", "Qual é a conta? (ex.: aluguel, internet, contador)"))
            return
        if a.get("valor") is None:
            prep.perguntas.append(Pergunta("valor", f"Qual o valor de {a['descricao']} por mês?"))
            return
        dia = int(float(a.get("dia") or 0))
        if not 1 <= dia <= 31:
            prep.perguntas.append(Pergunta("dia", f"Que dia do mês vence {a['descricao']}?"))
            return
        forma = self.FORMAS.get(norm(a.get("forma_pagamento")) or "", None)
        d.update(descricao=a["descricao"].strip(), valor=float(a["valor"]), dia=dia, forma=forma)
        existe = any(norm(f["descricao"]) == norm(d["descricao"]) for f in self.despesas_fixas())
        prep.resumo = (f"{'Atualizar' if existe else 'Cadastrar'} despesa fixa: {d['descricao']}, {brl(d['valor'])}, todo dia "
                       f"{dia}. No dia, eu pergunto se já foi paga antes de lançar. Confirma?")

    def _executar_despesa_fixa(self, prep):
        d = prep.dados
        self.cadastrar_despesa_fixa(d["descricao"], d["valor"], d["dia"], d["forma"])
        return Execucao("Despesa fixa cadastrada.")

    # ------------------------------------------------------------------ fluxo de caixa previsto
    def fluxo_previsto(self, meses=3):
        """'Como vai ficar meu caixa nos próximos meses?' Uma ESTIMATIVA, mês a mês, com o que já se sabe:
        parcelas a receber e a pagar, despesas fixas (ou a média das despesas, se não houver fixas) e a média das
        vendas à vista e das compras dos últimos 3 meses."""
        hoje = self.hoje()
        meses = max(1, min(int(meses or 3), 12))
        ini3 = _mes(*_somar_meses(hoje.year, hoje.month, -3))[0]
        fim3 = _mes(*_somar_meses(hoje.year, hoje.month, -1))[1]
        cx3 = self.caixa_detalhado(ini3, fim3)
        vendas_mes = (cx3["entradas"]["vendas à vista"]) / 3
        compras_mes = cx3["saidas"]["compras de produtos à vista"] / 3
        fixas = []                          # despesas fixas saíram do sistema: vale a média das despesas
        desp_media = self.despesa_mensal_media()
        saldo = self.saldo(None, hoje)
        linhas = []
        for k in range(meses + 1):
            ano, mes = _somar_meses(hoje.year, hoje.month, k)
            a, b = _mes(ano, mes)
            fatia = ((b - hoje).days / ((b - a).days + 1)) if k == 0 else 1.0     # mês atual: só o que falta
            if k == 0 and fatia <= 0:
                continue
            ini_p = max(a, hoje + timedelta(days=1))
            receber = self._soma("parcelas", "valor", ini_p, b, "AND sentido = 'entrada'")
            pagar = self._soma("parcelas", "valor", ini_p, b, "AND sentido = 'saida'")
            if fixas:       # mês atual: as que ainda não foram lançadas; meses seguintes: todas
                desp = sum(f["valor"] for f in fixas if k > 0 or f["ultimo_mes"] != hoje.isoformat()[:7])
            else:
                desp = desp_media * fatia
            entra = receber + vendas_mes * fatia
            sai = pagar + desp + compras_mes * fatia
            saldo += entra - sai
            nome = f"{self.MESES_CURTOS[mes - 1]}/{str(ano)[2:]}" + (" (resto)" if k == 0 else "")
            linhas.append({"mes": nome, "parcelas_receber": receber, "vendas": vendas_mes * fatia, "parcelas_pagar": pagar,
                           "despesas": desp, "compras": compras_mes * fatia, "entra": entra, "sai": sai, "saldo": saldo})
        return {"caixa_hoje": self.saldo(None, hoje), "linhas": linhas, "vendas_mes": vendas_mes, "compras_mes": compras_mes,
                "fixas": bool(fixas), "desp_media": desp_media,
                "negativo": next((l["mes"] for l in linhas if l["saldo"] < 0), None)}

    # ------------------------------------------------------------------ agenda
    STATUS_AGENDA = {"agendado": "agendado", "realizado": "veio", "faltou": "faltou", "cancelado": "cancelado"}

    def agenda(self, ini, fim, cliente_id=None, com_cancelados=False):
        """Horários de ini a fim (inclusive), em ordem de dia e hora."""
        filtro = "" if com_cancelados else "AND a.status <> 'cancelado'"
        if cliente_id:
            filtro += f" AND a.cliente_id = {int(cliente_id)}"
        return [dict(r) for r in self._todos(
            "SELECT a.*, c.nome AS cliente, p.nome AS procedimento FROM agendamentos a "
            "JOIN clientes c ON c.id = a.cliente_id LEFT JOIN procedimentos p ON p.id = a.procedimento_id "
            f"WHERE a.data BETWEEN ? AND ? {filtro} ORDER BY a.data, COALESCE(a.hora, '99:99')",
            ini.isoformat(), fim.isoformat())]

    def consultar_agenda(self, acao):
        """'quem eu tenho amanhã?', 'agenda da semana', 'quando a Carol vem?'. Sem dia: hoje e os próximos 6."""
        hoje = self.hoje()
        texto = acao.get("data_texto") or acao.get("periodo_texto")
        cliente_id = acao.get("cliente_id")
        if acao.get("cliente") and not cliente_id:
            n = norm(acao["cliente"])
            todas = self._todos("SELECT * FROM clientes ORDER BY nome")
            achados = [c for c in todas if c["nome_norm"] == n] or \
                [c for c in todas if c["nome_norm"].split()[0] == n or c["nome_norm"].startswith(n + " ")]
            if len(achados) == 1:
                cliente_id = achados[0]["id"]
            elif len(achados) > 1:                # "quando a Maria vem?" com 3 Marias: pergunta qual
                return {"pergunta": f"Qual {acao['cliente'].strip().title()}?",
                        "opcoes": [{"rotulo": c["nome"], "valor": {"cliente_id": c["id"], "cliente": c["nome"]}}
                                   for c in achados], "premissas": [], "periodo": None}
            else:                                 # não existe: avisa (em vez de mostrar a agenda de todo mundo)
                import difflib
                parecida = difflib.get_close_matches(n, [c["nome_norm"] for c in todas], n=1, cutoff=0.6)
                dica = next((f" Você quis dizer {c['nome']}?" for c in todas if parecida and c["nome_norm"] == parecida[0]), "")
                return {"aviso": f"Não encontrei a cliente {acao['cliente']}.{dica}", "premissas": [], "periodo": None}
        dia = resolver_data_futura(texto, hoje) if texto and not re.search(r"\bmes\b|semana|ano|\bde\b.*\ba\b",
                                                                           norm(texto) or "") else None
        per = resolver_periodo(texto, hoje) if texto and not dia else None
        # "horários em outubro" (sem ano): vale o outubro que TEM horários (o que vem, se o passado está vazio)
        if per and per[0] and per[1] < hoje and not re.search(r"\d{4}|passad|anterior", str(texto)):
            prox = (date(per[0].year + 1, per[0].month, per[0].day),
                    date(per[1].year + 1, per[1].month, min(per[1].day, calendar.monthrange(per[1].year + 1, per[1].month)[1])))
            if len(self.agenda(*prox)) > len(self.agenda(per[0], per[1])):
                per = (prox[0], prox[1], descrever_periodo(*prox))
        if dia:
            ini, fim = dia, dia
            desc = "hoje" if dia == hoje else "amanhã" if dia == hoje + timedelta(days=1) else \
                f"{DIAS_NOMES[dia.weekday()]}, {dia:%d/%m}"
        elif per and per[0]:
            ini, fim, desc = per[0], per[1], per[2]
        elif cliente_id:                      # uma cliente, sem dia: o histórico dela (faltas) e os próximos horários
            primeiro = self._um("SELECT MIN(data) FROM agendamentos WHERE cliente_id = ?", cliente_id)[0]
            ini, fim, desc = (date.fromisoformat(primeiro) if primeiro else hoje), hoje + timedelta(days=365), \
                "todo o histórico e os próximos horários"
        else:
            ini, fim, desc = hoje, hoje + timedelta(days=6), "hoje e os próximos 6 dias"
        horarios = self.agenda(ini, fim, cliente_id, com_cancelados=True)
        conta = {s: sum(1 for h in horarios if h["status"] == s) for s in self.STATUS_AGENDA}
        base = conta["realizado"] + conta["faltou"]
        return {"resultado": {"horarios": [h for h in horarios if h["status"] != "cancelado"], "inicio": ini, "fim": fim,
                              "contagem": conta, "taxa_falta": conta["faltou"] / base if base else None},
                "premissas": [], "periodo": desc, "agenda": True}

    def ranking_faltas(self, ini=None, fim=None):
        """'Quem mais falta?': clientes por número de faltas (e a taxa de falta de cada uma)."""
        f, a = self._filtro_periodo("a.data", ini, fim)
        linhas = self._todos("SELECT c.nome AS cliente, SUM(a.status = 'faltou') AS faltas, "
                             "SUM(a.status IN ('realizado', 'faltou')) AS horarios FROM agendamentos a "
                             f"JOIN clientes c ON c.id = a.cliente_id WHERE 1=1 {f} GROUP BY c.id HAVING faltas > 0 "
                             "ORDER BY faltas DESC, horarios ASC", *a)
        return [{**dict(r), "taxa": r["faltas"] / r["horarios"] if r["horarios"] else 0} for r in linhas]

    def _marcar_agendamento_realizado(self, cliente_id, data, venda_id):
        r = self._um("SELECT id FROM agendamentos WHERE cliente_id = ? AND data = ? AND status = 'agendado' "
                     "ORDER BY COALESCE(hora, '99:99') LIMIT 1", cliente_id, data.isoformat())
        if r:
            self.conn.execute("UPDATE agendamentos SET status = 'realizado', venda_id = ? WHERE id = ?", (venda_id, r[0]))

    def _texto_horario(self, data, hora):
        return f"{DIAS_NOMES[data.weekday()]}, {data:%d/%m}" + (f" às {hora}" if hora else " (sem horário)")

    def _preparar_agendamento(self, prep):
        """'agenda a Carol pra quinta às 14h, limpeza'."""
        a, d = prep.acao, prep.dados
        cliente = self._escolher_cliente(prep)
        proc = self._escolher(prep, "procedimento", "procedimento_id") if a.get("procedimento") or \
            a.get("procedimento_id") else None
        if prep.perguntas:
            return
        if not a.get("data_texto"):
            prep.perguntas.append(Pergunta("data_texto", "Para que dia? (ex.: amanhã, quinta, 15/10)"))
            return
        dia = resolver_data_futura(a["data_texto"], self.hoje())
        if dia is None:
            prep.perguntas.append(Pergunta("data_texto", f"Não entendi o dia '{a['data_texto']}'. Para que dia? "
                                                         f"(ex.: amanhã, quinta, 15/10)"))
            return
        hora = None
        if norm(a.get("hora")) not in ("sem", "sem horario"):
            hora = resolver_hora(a.get("hora") or "")
            if hora is None:
                prep.perguntas.append(Pergunta("hora", "Que horas? (ex.: 14h, 9:30)",
                                               [{"rotulo": "Sem horário marcado", "valor": {"hora": "sem"}}]))
                return
        if dia < self.hoje():
            prep.avisos.append(f"Esse dia ({dia:%d/%m}) já passou.")
        if hora:
            ocupado = self._todos("SELECT c.nome FROM agendamentos a JOIN clientes c ON c.id = a.cliente_id "
                                  "WHERE a.data = ? AND a.hora = ? AND a.status = 'agendado'", dia.isoformat(), hora)
            if ocupado:
                prep.avisos.append(f"Já tem {', '.join(r['nome'] for r in ocupado)} marcada nesse horário.")
        d.update(cliente=cliente, procedimento_id=proc["id"] if proc else None, dia=dia, hora=hora,
                 observacao=a.get("descricao"))
        prep.resumo = (f"Agendamento: {cliente['nome']}{' — ' + proc['nome'] if proc else ''} — "
                       f"{self._texto_horario(dia, hora)}. Confirma?")

    def _executar_agendamento(self, prep):
        d = prep.dados
        cli_id = self._gravar_cliente(d["cliente"], self.hoje())
        self.conn.execute("INSERT INTO agendamentos (cliente_id, procedimento_id, data, hora, observacao, criado_em) "
                          "VALUES (?, ?, ?, ?, ?, ?)", (cli_id, d["procedimento_id"], d["dia"].isoformat(), d["hora"],
                                                        d["observacao"], self.hoje().isoformat()))
        return Execucao("Horário marcado.")

    def _preparar_atualizar_agendamento(self, prep):
        """'a Carol desmarcou', 'passa a Carol pra sexta 10h', 'a Ana faltou', 'a Bia veio'."""
        a, d = prep.acao, prep.dados
        status = {"cancelar": "cancelado", "cancelado": "cancelado", "desmarcou": "cancelado", "faltou": "faltou",
                  "veio": "realizado", "realizado": "realizado", "remarcar": "remarcar"}.get(norm(a.get("status")) or "")
        if not status:
            status = "remarcar" if a.get("nova_data") or a.get("hora") else None
        if not status:
            prep.perguntas.append(Pergunta("status", "O que aconteceu com o horário?", [
                {"rotulo": "Desmarcou", "valor": {"status": "cancelar"}}, {"rotulo": "Faltou", "valor": {"status": "faltou"}},
                {"rotulo": "Veio", "valor": {"status": "veio"}}, {"rotulo": "Mudou o dia/horário", "valor": {"status": "remarcar"}}]))
            return
        hoje = self.hoje()
        ini, fim = (hoje - timedelta(days=30), hoje + timedelta(days=365))
        if a.get("data_texto"):
            dia = resolver_data_futura(a["data_texto"], hoje) if status in ("cancelado", "remarcar") \
                else resolver_data(a["data_texto"], hoje)
            if dia:
                ini = fim = dia
        cands = [h for h in self.agenda(ini, fim) if h["status"] == "agendado"]
        if a.get("agendamento_id"):
            cands = [h for h in cands if h["id"] == a["agendamento_id"]]
        elif a.get("cliente"):
            n = norm(a["cliente"])
            cands = [h for h in cands if norm(h["cliente"]) == n or norm(h["cliente"]).split()[0] == n]
        if status in ("faltou", "realizado"):                     # falta/veio: os horários que já chegaram
            cands = [h for h in cands if h["data"] <= hoje.isoformat()] or cands
        else:                                                     # desmarcar/remarcar: os que ainda vão acontecer
            cands = [h for h in cands if h["data"] >= hoje.isoformat()] or cands
        if not cands:
            prep.perguntas.append(Pergunta("cliente", "Não achei esse horário na agenda. De qual cliente é?"))
            return
        if len(cands) > 1:
            prep.perguntas.append(Pergunta("agendamento_id", "Qual horário?", [
                {"rotulo": f"{h['cliente']} — {self._texto_horario(date.fromisoformat(h['data']), h['hora'])}",
                 "valor": {"agendamento_id": h["id"]}} for h in cands[:6]]))
            return
        h = cands[0]
        antes = self._texto_horario(date.fromisoformat(h["data"]), h["hora"])
        d.update(id=h["id"], status=status)
        if status == "remarcar":
            nova = resolver_data_futura(a.get("nova_data"), hoje) if a.get("nova_data") else date.fromisoformat(h["data"])
            if nova is None:
                prep.perguntas.append(Pergunta("nova_data", "Para que dia vai passar? (ex.: sexta, 20/10)"))
                return
            hora = resolver_hora(a.get("hora") or "") or h["hora"]
            d.update(nova=nova, hora=hora)
            prep.resumo = f"Remarcar {h['cliente']}: de {antes} para {self._texto_horario(nova, hora)}. Confirma?"
        else:
            verbo = {"cancelado": "Desmarcar", "faltou": "Marcar falta de", "realizado": "Marcar que veio:"}[status]
            prep.resumo = f"{verbo} {h['cliente']} — {antes}. Confirma?"

    def _executar_atualizar_agendamento(self, prep):
        d = prep.dados
        if d["status"] == "remarcar":
            self.conn.execute("UPDATE agendamentos SET data = ?, hora = ? WHERE id = ?", (d["nova"].isoformat(), d["hora"], d["id"]))
            return Execucao("Horário remarcado.")
        self.conn.execute("UPDATE agendamentos SET status = ? WHERE id = ?", (d["status"], d["id"]))
        return Execucao({"cancelado": "Horário desmarcado.", "faltou": "Falta registrada.",
                         "realizado": "Marcado como atendido."}[d["status"]])

    # ------------------------------------------------------------------ excluir, arquivar e juntar cadastros
    # Regra: o que tem histórico (atendimentos, vendas, compras usadas...) não é apagado, porque mudaria o lucro
    # dos meses passados. Em vez disso, é ARQUIVADO: some das listas, do chat e da contagem, e o histórico fica.

    def _sem_apelidos(self, tipo, ref_id):
        self.conn.execute("DELETE FROM apelidos WHERE tipo = ? AND referencia_id = ?", (tipo, ref_id))

    def historico_produto(self, pid):
        """O que o produto tem de histórico (além do estoque inicial do cadastro)."""
        mov = {r[0]: r[1] for r in self._todos("SELECT tipo, COUNT(*) FROM movimentacoes_estoque WHERE produto_id = ? "
                                               "AND tipo <> 'saldo_inicial' GROUP BY tipo", pid)}
        usado_em = [r[0] for r in self._todos("SELECT p.nome FROM receita_procedimento r JOIN procedimentos p "
                                              "ON p.id = r.procedimento_id WHERE r.produto_id = ? ORDER BY p.nome", pid)]
        return {"movimentos": sum(mov.values()), "detalhe": mov, "usado_em": usado_em}

    def excluir_produto(self, pid):
        """Apaga de vez um produto SEM histórico (só cadastrado). Com histórico: arquivar_produto."""
        if self.historico_produto(pid)["movimentos"]:
            raise ValueError("Esse produto já tem histórico (uso, compras ou vendas): dá para arquivar, não para apagar.")
        for tabela in ("receita_procedimento", "potes", "movimentacoes_estoque"):
            self.conn.execute(f"DELETE FROM {tabela} WHERE produto_id = ?", (pid,))
        self._sem_apelidos("produto", pid)
        self.conn.execute("DELETE FROM produtos WHERE id = ?", (pid,))
        self.conn.commit()

    def arquivar_produto(self, pid):
        """Para de usar o produto: sai dos procedimentos, das listas e do chat; o histórico continua no lucro.
        Se ainda houver estoque, o que sobrou entra como correção de inventário (o estoque vai a zero)."""
        p = self._um("SELECT * FROM produtos WHERE id = ?", pid)
        if self.estoque_base(p) > 1e-9:
            self.aplicar_inventario([{"produto_id": pid, "quantidade": 0} if p["controle"] == "unidade" else
                                     {"produto_id": pid, "fechadas": 0, "aberto": "Não tem aberta"}])
        self.conn.execute("DELETE FROM receita_procedimento WHERE produto_id = ?", (pid,))
        self.conn.execute("UPDATE produtos SET ativo = 0 WHERE id = ?", (pid,))      # os apelidos ficam (para reativar)
        self.conn.commit()

    def reativar_produto(self, pid):
        self.conn.execute("UPDATE produtos SET ativo = 1 WHERE id = ?", (pid,))
        self.conn.commit()

    def historico_procedimento(self, pid):
        n = {t: self._um(f"SELECT COUNT(*) FROM {t} WHERE procedimento_id = ?", pid)[0]
             for t in ("vendas", "combo_itens", "agendamentos")}
        return {"movimentos": sum(n.values()), "detalhe": n}

    def excluir_procedimento(self, pid):
        if self.historico_procedimento(pid)["movimentos"]:
            raise ValueError("Esse procedimento já tem atendimentos, combos ou horários: dá para arquivar, não para apagar.")
        self.conn.execute("DELETE FROM receita_procedimento WHERE procedimento_id = ?", (pid,))
        self._sem_apelidos("procedimento", pid)
        self.conn.execute("DELETE FROM procedimentos WHERE id = ?", (pid,))
        self.conn.commit()

    def arquivar_procedimento(self, pid):
        self.conn.execute("UPDATE procedimentos SET ativo = 0 WHERE id = ?", (pid,))
        self.conn.commit()

    def reativar_procedimento(self, pid):
        self.conn.execute("UPDATE procedimentos SET ativo = 1 WHERE id = ?", (pid,))
        self.conn.commit()

    def excluir_maquininha(self, mid):
        """As vendas antigas guardam a taxa que pagaram: excluir a maquininha não mexe no lucro delas."""
        maqs = self.maquininhas()
        if len(maqs) <= 1:
            raise ValueError("É a única maquininha: cadastre outra antes de excluir esta.")
        era_padrao = any(m["id"] == mid and m["padrao"] for m in maqs)
        for tabela in ("vendas", "combos", "vendas_produtos", "pagamentos"):
            self.conn.execute(f"UPDATE {tabela} SET maquininha_id = NULL WHERE maquininha_id = ?", (mid,))
        self.conn.execute("DELETE FROM taxas_maquininha WHERE maquininha_id = ?", (mid,))
        self.conn.execute("DELETE FROM maquininhas WHERE id = ?", (mid,))
        if era_padrao:
            self.definir_maquininha_padrao(next(m["id"] for m in maqs if m["id"] != mid))
        self.conn.commit()

    TABELAS_CLIENTE = ("vendas", "combos", "vendas_produtos", "estornos", "agendamentos")

    def clientes_cadastradas(self):
        return [dict(r) for r in self._todos(
            "SELECT c.id, c.nome, c.data_cadastro, "
            "(SELECT COUNT(*) FROM vendas v WHERE v.cliente_id = c.id) AS atendimentos, "
            "(SELECT MAX(data) FROM vendas v WHERE v.cliente_id = c.id) AS ultima, "
            "(SELECT COUNT(*) FROM agendamentos a WHERE a.cliente_id = c.id AND a.status = 'faltou') AS faltas "
            "FROM clientes c ORDER BY c.nome")]

    def renomear_cliente(self, cid, nome):
        nome = " ".join((nome or "").split())
        if not nome:
            raise ValueError("Informe o nome.")
        outra = self._um("SELECT nome FROM clientes WHERE nome_norm = ? AND id <> ?", norm(nome), cid)
        if outra:
            raise ValueError(f"Já existe a cliente {outra[0]}. Para unir as duas, use 'Juntar'.")
        self.conn.execute("UPDATE clientes SET nome = ?, nome_norm = ? WHERE id = ?", (nome, norm(nome), cid))
        self.conn.commit()

    def juntar_clientes(self, origem, destino):
        """'Carol' e 'Carol Lima' são a mesma pessoa: todo o histórico de origem passa para destino."""
        if origem == destino:
            raise ValueError("Escolha duas clientes diferentes.")
        for tabela in self.TABELAS_CLIENTE:
            self.conn.execute(f"UPDATE {tabela} SET cliente_id = ? WHERE cliente_id = ?", (destino, origem))
        self.conn.execute("DELETE FROM clientes WHERE id = ?", (origem,))
        self.conn.commit()

    def excluir_cliente(self, cid):
        usos = sum(self._um(f"SELECT COUNT(*) FROM {t} WHERE cliente_id = ?", cid)[0] for t in self.TABELAS_CLIENTE)
        if usos:
            raise ValueError("Essa cliente tem atendimentos, compras ou horários: não dá para apagar "
                             "(se for repetida, use 'Juntar').")
        self.conn.execute("DELETE FROM clientes WHERE id = ?", (cid,))
        self.conn.commit()

    # ------------------------------------------------------------------ perfil, preferências e imagens
    def preferencia(self, chave, padrao=None):
        r = self._um("SELECT valor FROM preferencias WHERE chave = ?", chave)
        return r[0] if r and r[0] is not None else padrao

    def definir_preferencia(self, chave, valor):
        self.conn.execute("INSERT OR REPLACE INTO preferencias (chave, valor) VALUES (?, ?)",
                          (chave, None if valor is None else str(valor)))
        self.conn.commit()

    def imagem(self, nome):
        r = self._um("SELECT conteudo FROM imagens WHERE nome = ?", nome)
        return bytes(r[0]) if r else None

    def salvar_imagem(self, nome, conteudo, tipo=None):
        if len(conteudo) > 3 * 1024 * 1024:
            raise ValueError("A imagem precisa ter até 3 MB.")
        self.conn.execute("INSERT OR REPLACE INTO imagens (nome, conteudo, tipo) VALUES (?, ?, ?)", (nome, conteudo, tipo))
        self.conn.commit()

    def apagar_imagem(self, nome):
        self.conn.execute("DELETE FROM imagens WHERE nome = ?", (nome,))
        self.conn.commit()

    # ------------------------------------------------------------------ painel (página de gráficos com filtros)
    def painel(self, ini, fim, cliente_id=None, procedimento_id=None, produto_id=None):
        """Números e séries do painel. Sem filtro, bate com o faturamento e o lucro do negócio.
        Com filtro (cliente, procedimento ou produto), as despesas fixas não se dividem: o 'lucro' vira
        receita − custo dos produtos (margem)."""
        filtro = bool(cliente_id or procedimento_id or produto_id)
        ai, af = ini.isoformat(), fim.isoformat()
        receitas, custos = [], []      # (data, cliente_id, procedimento_id, produto_id, valor)

        # receita dos procedimentos (com filtro de procedimento, a sessão de combo vale a parte dela do combo)
        if not produto_id:
            for r in self._todos("SELECT v.data, v.cliente_id, v.procedimento_id, v.valor, COALESCE(ci.valor_por_sessao, 0) AS s "
                                 "FROM vendas v LEFT JOIN combo_itens ci ON ci.id = v.combo_item_id "
                                 "WHERE v.data BETWEEN ? AND ?", ai, af):
                receitas.append((r["data"], r["cliente_id"], r["procedimento_id"], None,
                                 r["valor"] + (r["s"] if procedimento_id else 0)))
        if not procedimento_id and not produto_id:
            for r in self._todos("SELECT data, cliente_id, valor_servicos FROM combos WHERE data BETWEEN ? AND ?", ai, af):
                receitas.append((r["data"], r["cliente_id"], None, None, r["valor_servicos"]))
            for r in self._todos("SELECT data, cliente_id, valor FROM estornos WHERE data BETWEEN ? AND ?", ai, af):
                receitas.append((r["data"], r["cliente_id"], None, None, -r["valor"]))
        if not procedimento_id:
            for r in self._todos("SELECT data, cliente_id, produto_id, valor FROM vendas_produtos WHERE data BETWEEN ? AND ?", ai, af):
                receitas.append((r["data"], r["cliente_id"], None, r["produto_id"], r["valor"]))
        # custo dos produtos: usados nos atendimentos e vendidos para levar
        for r in self._todos("SELECT m.data, v.cliente_id, v.procedimento_id, m.produto_id, m.valor FROM movimentacoes_estoque m "
                             "JOIN vendas v ON v.id = m.venda_id WHERE m.tipo = 'consumo' AND m.data BETWEEN ? AND ?", ai, af):
            custos.append((r["data"], r["cliente_id"], r["procedimento_id"], r["produto_id"], r["valor"], "usado"))
        for r in self._todos("SELECT m.data, vp.cliente_id, m.produto_id, m.valor FROM movimentacoes_estoque m "
                             "JOIN vendas_produtos vp ON vp.id = m.venda_produto_id WHERE m.tipo = 'venda' "
                             "AND m.data BETWEEN ? AND ?", ai, af):
            custos.append((r["data"], r["cliente_id"], None, r["produto_id"], r["valor"], "vendido"))
        # correções, perdas e contagens: do negócio (entram sem filtro, ou filtradas só por produto)
        if not cliente_id and not procedimento_id:
            for r in self._todos("SELECT data, produto_id, valor, tipo, motivo FROM movimentacoes_estoque "
                                 "WHERE tipo IN ('ajuste', 'perda') AND data BETWEEN ? AND ?", ai, af):
                custos.append((r["data"], None, None, r["produto_id"], r["valor"],
                               "perda" if r["tipo"] == "perda" else "inventario" if (r["motivo"] or "").startswith("contagem")
                               else "usado"))

        def passa(c, p, pr):
            return ((not cliente_id or c == cliente_id) and (not procedimento_id or p == procedimento_id)
                    and (not produto_id or pr == produto_id))
        receitas = [x for x in receitas if passa(x[1], x[2], x[3])]
        custos = [x for x in custos if passa(x[1], x[2], x[3]) or (produto_id and x[1] is None and x[3] == produto_id)]
        despesas = [] if filtro else [(r["data"], r["descricao"], r["valor"]) for r in
                                      self._todos("SELECT data, descricao, valor FROM despesas WHERE data BETWEEN ? AND ?", ai, af)]
        # atendimentos: com filtro de produto, os que usaram o produto
        if produto_id:
            atend = self._um("SELECT COUNT(DISTINCT m.venda_id) FROM movimentacoes_estoque m JOIN vendas v ON v.id = m.venda_id "
                             "WHERE m.tipo = 'consumo' AND m.produto_id = ? AND m.data BETWEEN ? AND ? "
                             f"{'AND v.cliente_id = ?' if cliente_id else ''}", produto_id, ai, af,
                             *([cliente_id] if cliente_id else []))[0]
        else:
            atend = self._um("SELECT COUNT(*) FROM vendas WHERE data BETWEEN ? AND ? "
                             f"{'AND cliente_id = ?' if cliente_id else ''} {'AND procedimento_id = ?' if procedimento_id else ''}",
                             ai, af, *([cliente_id] if cliente_id else []), *([procedimento_id] if procedimento_id else []))[0]

        fat = sum(x[4] for x in receitas)
        custo = sum(x[4] for x in custos)
        desp = sum(x[2] for x in despesas)
        # mês a mês
        meses, ano, mes = [], ini.year, ini.month
        while (ano, mes) <= (fim.year, fim.month):
            chave = f"{ano}-{mes:02d}"
            m_r = sum(x[4] for x in receitas if x[0][:7] == chave)
            m_c = sum(x[4] for x in custos if x[0][:7] == chave)
            m_d = sum(x[2] for x in despesas if x[0][:7] == chave)
            meses.append({"mes": f"{self.MESES_CURTOS[mes - 1]}/{str(ano)[2:]}", "faturamento": m_r, "custo": m_c,
                          "despesas": m_d, "lucro": m_r - m_c - m_d})
            ano, mes = _somar_meses(ano, mes, 1)
        # por procedimento, cliente e produto
        por_proc, por_cli, por_prod = {}, {}, {}
        for d_, c, p, pr, v in receitas:
            if p:
                por_proc.setdefault(p, [0, 0])[0] += v
            if c:
                por_cli[c] = por_cli.get(c, 0) + v
        for d_, c, p, pr, v, _ in custos:
            if p:
                por_proc.setdefault(p, [0, 0])[1] += v
            if pr:
                por_prod[pr] = por_prod.get(pr, 0) + v
        nome = lambda tab, i: self._um(f"SELECT nome FROM {tab} WHERE id = ?", i)[0]
        return {"faturamento": fat, "custo": custo, "despesas": desp, "lucro": fat - custo - desp,
                "atendimentos": atend, "ticket": (fat / atend) if atend else 0, "filtro": filtro,
                "custo_partes": {k: sum(x[4] for x in custos if x[5] == k) for k in ("usado", "vendido", "perda", "inventario")},
                "meses": meses,
                "por_procedimento": sorted([{"nome": nome("procedimentos", k), "faturamento": v[0], "lucro": v[0] - v[1]}
                                            for k, v in por_proc.items()], key=lambda x: -x["faturamento"]),
                "por_cliente": sorted([{"nome": nome("clientes", k), "valor": v} for k, v in por_cli.items()],
                                      key=lambda x: -x["valor"])[:10],
                "por_produto": sorted([{"nome": nome("produtos", k), "custo": v} for k, v in por_prod.items()],
                                      key=lambda x: -x["custo"])[:10]}

    # ------------------------------------------------------------------ resumos do dia e da semana
    def resumo_dia(self):
        """O que ela precisa saber hoje: só o que tiver novidade (lista vazia = nada a dizer)."""
        hoje, ontem = self.hoje(), self.hoje() - timedelta(days=1)
        itens = []
        fat_ontem = self.faturamento(ontem, ontem)
        n_ontem, n_combo = self._um("SELECT COUNT(*), COALESCE(SUM(combo_item_id IS NOT NULL), 0) FROM vendas "
                                    "WHERE data = ?", ontem.isoformat())
        if n_ontem or fat_ontem:
            txt = f"Ontem: {n_ontem} atendimento{'s' if n_ontem != 1 else ''}"
            if n_combo:
                txt += (f" ({'todas sessões' if n_combo == n_ontem and n_ontem > 1 else 'sessão' if n_combo == n_ontem else f'{n_combo} de'} "
                        f"de combo, já pago antes)")
            txt += f" e {brl(fat_ontem)} vendidos." if fat_ontem else "."
            itens.append({"tipo": "ontem", "texto": txt})
        for sentido, verbo in (("entrada", "entram"), ("saida", "saem")):
            r = self._um("SELECT COUNT(*), COALESCE(SUM(valor), 0) FROM parcelas WHERE sentido = ? AND data = ?",
                         sentido, hoje.isoformat())
            if r[0]:
                itens.append({"tipo": f"parcelas_{sentido}", "texto": f"Hoje {verbo} {r[0]} parcela{'s' if r[0] > 1 else ''} "
                                                                      f"de cartão: {brl(r[1])}."})
        n_hoje = self._um("SELECT COUNT(*) FROM vendas WHERE data = ?", hoje.isoformat())[0]
        fat_hoje = self.faturamento(hoje, hoje)
        if n_hoje or fat_hoje:
            itens.append({"tipo": "hoje", "texto": f"Hoje, até agora: {n_hoje} atendimento{'s' if n_hoje != 1 else ''}"
                                                   + (f" e {brl(fat_hoje)} vendidos." if fat_hoje else ".")})
        hoje_ag = [h for h in self.agenda(hoje, hoje) if h["status"] == "agendado"]
        if hoje_ag:
            itens.append({"tipo": "agenda", "texto": "Agenda de hoje: " + ", ".join(
                f"{h['hora'] or 'sem horário'} {h['cliente']}" + (f" ({h['procedimento'].lower()})" if h["procedimento"] else "")
                for h in hoje_ag) + "."})
        pendentes = self._um("SELECT COUNT(*) FROM agendamentos WHERE status = 'agendado' AND data < ?", hoje.isoformat())[0]
        if pendentes:
            itens.append({"tipo": "agenda", "texto": f"{pendentes} horário{'s' if pendentes > 1 else ''} de dias anteriores "
                                                     f"sem resposta (veio ou faltou?): veja em 📅 Agenda."})

        acabando = [x for x in self.consultar({"intent": "consulta_estoque", "metrica": "acabando"})["resultado"]
                    if x["dias"] is not None and x["dias"] <= 7]
        if acabando:
            itens.append({"tipo": "estoque", "texto": "Vai acabar em até 7 dias: " +
                          ", ".join(f"{x['produto'].lower()} (~{x['dias']} dia{'s' if x['dias'] != 1 else ''})"
                                    for x in acabando[:4]) + "."})
        atrasadas = [x for x in self.clientes_inativos(0)
                     if x["visitas"] >= 2 and 1.5 <= (x["atraso"] or 0) <= 3 and x["dias_sem_vir"] <= 120]
        if atrasadas:
            atrasadas.sort(key=lambda x: -x["atraso"])
            itens.append({"tipo": "clientes", "texto": "Clientes atrasadas no ritmo delas (bom mandar mensagem): " +
                          ", ".join(f"{x['cliente']} ({x['dias_sem_vir']} dias sem vir; costuma vir a cada "
                                    f"{round(x['intervalo_tipico'])} dias)"
                                    for x in atrasadas[:3]) + "."})
        sessoes = self.sessoes_pendentes()
        if sessoes and hoje.weekday() == 0:     # nas segundas: lembrete das sessões de combo em aberto
            itens.append({"tipo": "sessoes", "texto": f"{sum(x['restam'] for x in sessoes)} sessões de combo ainda por "
                                                      f"fazer, de {len({x['cliente'] for x in sessoes})} clientes."})
        return {"data": hoje, "itens": itens}

    def resumo_semana(self, fim=None):
        """A semana passada (segunda a domingo) comparada com a anterior."""
        hoje = fim or self.hoje()
        seg = hoje - timedelta(days=hoje.weekday()) - timedelta(days=7)
        dom = seg + timedelta(days=6)
        seg0, dom0 = seg - timedelta(days=7), dom - timedelta(days=7)

        def numeros(a, b):
            l = self.lucro_negocio(a, b)
            n = self._um("SELECT COUNT(*) FROM vendas WHERE data BETWEEN ? AND ?", a.isoformat(), b.isoformat())[0]
            return {"faturamento": l["faturamento"], "atendimentos": n, "lucro": l["lucro"]}

        atual, anterior = numeros(seg, dom), numeros(seg0, dom0)
        # a semana em andamento (de segunda até hoje), para quem pergunta "como foi minha semana?" no meio dela
        seg_atual = hoje - timedelta(days=hoje.weekday())
        em_andamento = {**numeros(seg_atual, hoje), "inicio": seg_atual, "fim": hoje} if hoje.weekday() > 0 else None
        cli = self.ranking_clientes("visitas", seg, dom)
        mv = self._todos("SELECT p.nome, COUNT(*) AS n FROM vendas v JOIN procedimentos p ON p.id = v.procedimento_id "
                         "WHERE v.data BETWEEN ? AND ? GROUP BY p.nome ORDER BY n DESC LIMIT 1", seg.isoformat(), dom.isoformat())
        return {"inicio": seg, "fim": dom, "atual": atual, "anterior": anterior, "em_andamento": em_andamento,
                "cliente": cli[0] if cli and cli[0]["atendimentos"] > 1 else None,
                "procedimento": (mv[0]["nome"], mv[0]["n"]) if mv else None}

    # ------------------------------------------------------------------ antecipação e cartão da dona
    def _vendas_com_parcelas_futuras(self, a):
        """Vendas (atendimento, produto, combo) que ainda têm parcelas a receber, filtradas pelo que ela disse."""
        hoje = self.hoje().isoformat()
        linhas = self._todos("SELECT origem, origem_id, descricao, COUNT(*) AS n, SUM(valor) AS total, MIN(data) AS prox "
                             "FROM parcelas WHERE sentido = 'entrada' AND data > ? GROUP BY origem, origem_id "
                             "ORDER BY data_origem DESC", hoje)
        res = []
        for l in linhas:
            tab = l["origem"]
            reg = self._um(f"SELECT * FROM {tab} WHERE id = ?", l["origem_id"])
            if reg is None:
                continue
            cli = self._um("SELECT nome, nome_norm FROM clientes WHERE id = ?", reg["cliente_id"]) if reg["cliente_id"] else None
            if a.get("cliente") and not (cli and (cli["nome_norm"] == norm(a["cliente"]) or
                                                  cli["nome_norm"].startswith(norm(a["cliente"]) + " "))):
                continue
            if a.get("procedimento") and tab == "vendas" and reg["procedimento_id"] not in self.candidatos("procedimento", a["procedimento"]):
                continue
            rot = f"{reg['data'][8:10]}/{reg['data'][5:7]} · {l['descricao']} · faltam {l['n']} parcela(s), {brl(l['total'])}"
            res.append({"origem": tab, "origem_id": l["origem_id"], "rotulo": rot, "total": l["total"], "n": l["n"]})
        return res

    def _preparar_antecipacao(self, prep):
        """'antecipei as parcelas da Juliana': as parcelas futuras entram hoje, e a taxa de antecipação vira despesa."""
        a, d = prep.acao, prep.dados
        cands = self._vendas_com_parcelas_futuras(a)
        if not cands:
            prep.perguntas.append(Pergunta("cliente", "Não achei parcelas a receber com isso. De qual cliente é a venda?"))
            return
        if a.get("tudo"):
            escolhidas = cands
        elif a.get("registro"):
            escolhidas = [c for c in cands if f"{c['origem']}:{c['origem_id']}" == a["registro"]]
        elif len(cands) == 1:
            escolhidas = cands
        else:
            opcoes = [{"rotulo": c["rotulo"], "valor": {"registro": f"{c['origem']}:{c['origem_id']}"}} for c in cands[:6]]
            opcoes.append({"rotulo": f"Todas ({brl(sum(c['total'] for c in cands))})", "valor": {"tudo": True}})
            prep.perguntas.append(Pergunta("registro", "Quais parcelas você antecipou?", opcoes))
            return
        total = sum(c["total"] for c in escolhidas)
        if a.get("taxa") is None and a.get("valor") is None:
            prep.perguntas.append(Pergunta("taxa", f"São {brl(total)} a receber. Quanto a maquininha cobrou para antecipar? "
                                                   f"(em %, ou o valor que caiu na conta)"))
            return
        if a.get("valor") is not None:                      # disse quanto recebeu
            recebido = float(a["valor"])
        else:
            tx = float(a["taxa"])
            tx = tx / 100 if tx >= 1 else tx
            recebido = total * (1 - tx)
        if not 0 < recebido <= total + 0.005:
            prep.perguntas.append(Pergunta("taxa", f"O valor recebido precisa ser até {brl(total)}. Qual foi a taxa (%)?"))
            return
        d.update(escolhidas=escolhidas, total=total, recebido=recebido, data=self.hoje())
        prep.resumo = (f"Antecipação: {brl(total)} em parcelas entram hoje como {brl(recebido)}; a taxa de "
                       f"{brl(total - recebido)} vira despesa. Confirma?")

    def _executar_antecipacao(self, prep):
        d = prep.dados
        hoje = self.hoje().isoformat()
        fator = d["recebido"] / d["total"] if d["total"] else 1
        for c in d["escolhidas"]:
            self.conn.execute("UPDATE parcelas SET data = ?, valor = valor * ? WHERE origem = ? AND origem_id = ? "
                              "AND sentido = 'entrada' AND data > ?", (hoje, fator, c["origem"], c["origem_id"], hoje))
            taxa = c["total"] * (1 - fator)
            if taxa > 0.005:     # ligada à venda: se a venda for apagada, a taxa da antecipação dela some junto
                self.conn.execute("INSERT INTO despesas (descricao, valor, data, forma_pagamento, origem, origem_id) "
                                  "VALUES (?, ?, ?, 'retida', ?, ?)", ("taxa de antecipação", taxa, hoje,
                                                                      c["origem"], c["origem_id"]))
        return Execucao(f"Antecipação registrada: {brl(d['recebido'])} entraram hoje.")

    def _preparar_cartao(self, prep):
        """'meu cartão fecha dia 25 e vence dia 5'."""
        a, d = prep.acao, prep.dados
        dias = [int(x) for x in re.findall(r"\d{1,2}", f"{a.get('dia_fechamento') or ''} {a.get('dia_vencimento') or ''} "
                                                        f"{a.get('cartao') or ''}")]
        if len(dias) < 2 or not all(1 <= x <= 31 for x in dias[:2]):
            prep.perguntas.append(Pergunta("cartao", "Em que dia o seu cartão fecha e em que dia vence? "
                                                     "(ex.: fecha dia 25, vence dia 5)"))
            return
        d.update(fechamento=dias[0], vencimento=dias[1])
        prep.resumo = (f"Seu cartão: fecha dia {dias[0]} e vence dia {dias[1]}. As compras no crédito passam a cair "
                       f"na fatura certa. Confirma?")

    def _executar_cartao(self, prep):
        self.definir_cartao(prep.dados["fechamento"], prep.dados["vencimento"])
        return Execucao("Cartão configurado.")

    def taxas_pagas(self, ini=None, fim=None):
        """Quanto a maquininha ficou de taxa no período, por forma de pagamento (e as taxas de hoje)."""
        f, a = self._filtro_periodo("data", ini, fim)
        linhas = self._todos(f"SELECT descricao, SUM(valor) AS v, COUNT(*) AS n FROM despesas "
                             f"WHERE descricao LIKE 'taxa da maquininha%' {f} GROUP BY descricao ORDER BY v DESC", *a)
        por_forma = [{"forma": l["descricao"].replace("taxa da maquininha", "").strip(" ()") or "crédito",
                      "total": l["v"], "vendas": l["n"]} for l in linhas]
        return {"total": sum(x["total"] for x in por_forma), "por_forma": por_forma, "cadastro": self.formas_pagamento()}

    def _executar_despesa(self, prep):
        d = prep.dados
        cur = self.conn.execute("INSERT INTO despesas (descricao, valor, data) VALUES (?, ?, ?)",
                                (d["descricao"], d["valor"], d["data"].isoformat()))
        d["registro"] = ("despesas", [cur.lastrowid], d["valor"], "saida", d["descricao"])
        self._marcar_fixa_lancada(d["descricao"], d["data"])
        return Execucao("Despesa registrada.")

    def _executar_perda(self, prep):
        d = prep.dados
        prod = self.produto(d["produto_id"])
        res = Execucao("Perda registrada.")
        if prod["controle"] == "unidade" or d["modo"] == "base":
            pid = self._consumir(prod["id"], d["qtd_base"], d["data"], res, tipo="perda", motivo=d["motivo"])
            self._checar_potes({pid} if pid else set(), res)
            return res
        # perda de embalagem(ns) inteira(s): primeiro as fechadas, depois o pote aberto
        n = int(round(d["qtd_base"] / prod["tamanho_embalagem"]))
        fechadas = min(n, prod["embalagens_fechadas"])
        if fechadas:
            q = sum(self._tirar_fechadas(prod, fechadas))
            self._mov(prod["id"], "perda", q, q * prod["custo_medio_unit"], d["data"], motivo=d["motivo"])
        if n > fechadas:
            pote = self.pote_aberto(prod["id"])
            if pote:
                resto = pote["capacidade"] - pote["consumo_estimado"]
                self._mov(prod["id"], "perda", max(resto, 0), max(resto, 0) * prod["custo_medio_unit"],
                          d["data"], motivo=d["motivo"], pote_id=pote["id"])
                if resto < 0:  # já tinha consumido além da capacidade: estorna o excesso
                    self._mov(prod["id"], "ajuste", resto, resto * prod["custo_medio_unit"], d["data"],
                              motivo="estorno: pote perdido após passar da capacidade", pote_id=pote["id"])
                self.conn.execute("UPDATE potes SET status = 'finalizado', motivo_fim = 'perda', data_fim = ? "
                                  "WHERE id = ?", (d["data"].isoformat(), pote["id"]))
                novo = self._abrir_pote(self.produto(prod["id"]), d["data"])
                if novo is None:
                    res.alertas.append(f"Não há mais {prod['nome']} em estoque.")
            else:
                res.alertas.append(f"Pelo sistema não havia tantas embalagens de {prod['nome']} para perder.")
        return res

    def _finalizar_pote(self, pote, motivo, data):
        """Fecha o pote: lança o ajuste (real − estimado), guarda o rendimento e abre o próximo."""
        prod = self.produto(pote["produto_id"])
        dif = pote["capacidade"] - pote["consumo_estimado"]   # >0 acabou antes; <0 durou mais
        if abs(dif) > 1e-9:
            self._mov(prod["id"], "ajuste", dif, dif * prod["custo_medio_unit"], data,
                      motivo="acabou antes do previsto" if dif > 0 else "rendeu mais que o previsto",
                      pote_id=pote["id"])
        fator = pote["capacidade"] / pote["consumo_estimado"] if pote["consumo_estimado"] > 0 else None
        self.conn.execute("UPDATE potes SET status = 'finalizado', motivo_fim = ?, data_fim = ?, "
                          "fator_rendimento = ?, aguardando_resposta = 0 WHERE id = ?",
                          (motivo, data.isoformat(), fator, pote["id"]))
        res = Execucao(f"{prod['tipo_embalagem'].capitalize()} de {prod['nome']} finalizad{art(prod['tipo_embalagem'])} "
                       f"({pote['qtd_procedimentos']} procedimentos).")
        novo = self._abrir_pote(self.produto(prod["id"]), data)
        if novo:
            res.mensagem += f" Abri o próximo; restam {self.produto(prod['id'])['embalagens_fechadas']} fechado(s)."
        else:
            res.alertas.append(f"Não há mais {prod['nome']} em estoque.")
        sug = self.sugerir_calibracao(prod["id"])
        if sug:
            res.sugestoes.append(sug)
        return res

    def responder_pote(self, pote_id, resposta, data=None):
        """Resposta da dona à pergunta 'acabou o pote?'. resposta: 'sim', 'nao' ou None (não entendida)."""
        data = data or self.hoje()
        pote = self._um("SELECT p.*, pr.nome, pr.tipo_embalagem FROM potes p JOIN produtos pr "
                        "ON pr.id = p.produto_id WHERE p.id = ?", pote_id)
        r = norm(resposta)
        if r in {"sim", "s"}:
            res = self._finalizar_pote(pote, "uso", data)
        elif r in {"nao", "n"}:
            novo_limite = pote["limite_proxima_pergunta"] + self.cfg("margem_pergunta_pote") * pote["capacidade"]
            self.conn.execute("UPDATE potes SET limite_proxima_pergunta = ?, aguardando_resposta = 0 WHERE id = ?",
                              (novo_limite, pote_id))
            res = Execucao(f"Certo, sigo contando {art(pote['tipo_embalagem'])} {pote['tipo_embalagem']} de {pote['nome'].lower()}.")
        else:   # resposta vaga: decisão impactante → perguntar de novo, sem alterar nada
            return Execucao("", perguntas_pote=[{
                "pote_id": pote_id, "produto": pote["nome"],
                "texto": f"Então posso considerar que {art(pote['tipo_embalagem'])} {pote['tipo_embalagem']} de "
                         f"{pote['nome'].lower()} acabou e abrir {'a próxima' if art(pote['tipo_embalagem']) == 'a' else 'o próximo'}?"}])
        self.conn.commit()
        return res

    # ------------------------------------------------------------------ calibração de receita
    def sugerir_calibracao(self, produto_id):
        n = int(self.cfg("calibracao_potes"))
        potes = self._todos("SELECT id, fator_rendimento FROM potes WHERE produto_id = ? AND status = 'finalizado' "
                            "AND motivo_fim = 'uso' AND fator_rendimento IS NOT NULL AND usado_em_calibracao = 0 "
                            "ORDER BY id DESC LIMIT ?", produto_id, n)
        if len(potes) < n:
            return None
        fator = sum(p["fator_rendimento"] for p in potes) / n
        if abs(fator - 1) < self.cfg("calibracao_tolerancia"):
            return None
        prod = self.produto(produto_id)
        direcao = "menos" if fator > 1 else "mais"
        return {"produto_id": produto_id, "fator": fator, "potes": [p["id"] for p in potes],
                "texto": f"Os últimos {n} {prod['tipo_embalagem']}s de {prod['nome'].lower()} renderam "
                         f"{abs(1 / fator - 1):.0%} {direcao} que o previsto. Ajustar a quantidade de "
                         f"{prod['nome'].lower()} em todos os procedimentos (×{fator:.2f})?"}

    def aplicar_calibracao(self, sugestao):
        self.conn.execute("UPDATE receita_procedimento SET quantidade = quantidade * ? "
                          "WHERE produto_id = ? AND variavel = 0", (sugestao["fator"], sugestao["produto_id"]))
        self.conn.executemany("UPDATE potes SET usado_em_calibracao = 1 WHERE id = ?",
                              [(i,) for i in sugestao["potes"]])
        self.conn.commit()

    # ------------------------------------------------------------------ consultas (não alteram nada)
    def consultar(self, acao):
        """Responde uma consulta. Retorna {'resultado', 'premissas', 'periodo', ...}.

        Consulta de estoque sem métrica e sem produto ('quanto tenho no estoque?') é ambígua:
        em vez de resultado, devolve {'pergunta': ..., 'opcoes': [...]} para a dona escolher.
        """
        intent, metrica = acao.get("intent"), acao.get("metrica")
        if intent == "consulta_agenda":
            return self.consultar_agenda(acao)
        premissas = []
        per = resolver_periodo(acao.get("periodo_texto"), self.hoje())
        if per is None:
            premissas.append(f"não entendi o período '{acao.get('periodo_texto')}', considerei todo o histórico")
            per = (None, None, "todo o histórico")
        ini, fim, desc = per
        # parcelas olham para a frente: "a receber em outubro" (sem ano) é o PRÓXIMO outubro, não o que passou
        if metrica in ("a_receber", "a_pagar") and fim and fim < self.hoje() and \
                not re.search(r"\d{4}|passad|anterior", str(acao.get("periodo_texto") or "")):
            def _mais_um_ano(d):
                return date(d.year + 1, d.month, min(d.day, calendar.monthrange(d.year + 1, d.month)[1]))
            ini, fim = _mais_um_ano(ini), _mais_um_ano(fim)
            desc = descrever_periodo(ini, fim)
        premissas.append(f"período: {desc}")
        sem_periodo = premissas[:-1]          # estoque é sempre "hoje": o período não se aplica
        filtro, args = self._filtro_periodo("v.data", ini, fim)

        def ok(resultado, prem=None, **extra):
            return {"resultado": resultado, "premissas": premissas if prem is None else prem,
                    "periodo": desc, "meses": self.meses_no_periodo(ini, fim), **extra}

        proc_id = None
        if acao.get("procedimento"):
            ids = self.candidatos("procedimento", acao["procedimento"])
            proc_id = ids[0] if len(ids) == 1 else None
            if proc_id is None:
                premissas.append(f"não identifiquei o procedimento '{acao['procedimento']}', considerei todos")

        if metrica == "resumo_dia":
            return {"resultado": self.resumo_dia(), "premissas": [], "periodo": None}
        if metrica == "resumo_semana":
            return {"resultado": self.resumo_semana(), "premissas": [], "periodo": None}
        if metrica == "fluxo_caixa":          # estimativa com o que já se sabe (não é a trava de previsão)
            return {"resultado": self.fluxo_previsto(acao.get("quantidade") or 3), "premissas": [], "periodo": None}

        # período todo no futuro ("quanto vou faturar no mês que vem?"): é previsão, não dá para consultar.
        # Só parcelas a receber/pagar existem no futuro; o resto responderia "R$ 0,00" (errado, com cara de certo).
        if ini and ini > self.hoje() and metrica not in ("a_receber", "a_pagar") and intent != "consulta_simulacao":
            return {"aviso": "Isso é uma **previsão**: o período ainda não aconteceu, então não tenho como consultar. "
                             "Prever o futuro vai ser a parte de Machine Learning do sistema. Por enquanto, posso "
                             "mostrar como foram os últimos meses (ex.: *faturamento mês a mês*) ou fazer uma "
                             "*simulação* (ex.: *se eu fizer 10 limpezas, quanto eu ganho?*).",
                    "premissas": premissas, "periodo": desc}

        # cliente citada só pelo primeiro nome e há mais de uma com esse nome: pergunta qual
        if acao.get("cliente") and metrica in ("faturamento", "atendimentos", "lista_vendas", "sessoes"):
            n = norm(acao["cliente"])
            nomes = [r["nome"] for r in self._todos("SELECT nome, nome_norm FROM clientes ORDER BY nome")
                     if r["nome_norm"] == n or r["nome_norm"].startswith(n + " ")]
            if len(nomes) > 1 and n not in {norm(x) for x in nomes}:
                return {"pergunta": f"Tenho mais de uma cliente '{acao['cliente'].strip().title()}'. Qual delas?",
                        "opcoes": [{"rotulo": x, "valor": {"cliente": x}} for x in nomes],
                        "premissas": premissas, "periodo": desc}
            if not nomes:
                import difflib
                todas = {r["nome_norm"].split()[0]: r["nome"] for r in self._todos("SELECT nome, nome_norm FROM clientes")}
                parecidas = [todas[x] for x in difflib.get_close_matches(n.split()[0], list(todas), n=3, cutoff=0.75)]
                dica = f" Você quis dizer {' ou '.join(parecidas)}?" if parecidas else ""
                return {"aviso": f"Não encontrei nenhuma cliente chamada {acao['cliente'].strip().title()}.{dica}",
                        "premissas": premissas, "periodo": desc}

        if acao.get("mes_a_mes") and metrica in self.SERIE:
            if metrica == "lucro" and acao.get("estoque") not in ("com", "sem"):
                return {"pergunta": "Mês a mês considerando o estoque ou sem considerar o estoque?",
                        "opcoes": [{"rotulo": "Considerando o estoque", "valor": {"estoque": "com"}},
                                   {"rotulo": "Sem considerar o estoque", "valor": {"estoque": "sem"}}],
                        "premissas": premissas, "periodo": desc}
            return ok(self.serie_mensal(metrica, ini, fim, acao.get("estoque") != "sem"), serie=True)

        if intent == "consulta_financeiro":
            if metrica in ("faturamento", "atendimentos"):
                sql, a = filtro, list(args)
                if proc_id:
                    sql += " AND v.procedimento_id = ?"
                    a.append(proc_id)
                if acao.get("cliente"):
                    n = norm(acao["cliente"])
                    sql += " AND (c.nome_norm = ? OR c.nome_norm LIKE ?)"
                    a += [n, n + " %"]
                r = dict(self._um(f"SELECT COALESCE(SUM(v.valor), 0) AS total, COUNT(*) AS n, "
                                  f"COALESCE(SUM(ci.valor_por_sessao), 0) AS sessoes FROM vendas v "
                                  f"JOIN clientes c ON c.id = v.cliente_id "
                                  f"LEFT JOIN combo_itens ci ON ci.id = v.combo_item_id WHERE 1=1 {sql}", *a))
                if proc_id:          # de um procedimento: cada sessão de combo vale a sua parte do combo
                    r["total"] += r["sessoes"]
                else:                # no total: o combo entra inteiro na data da venda
                    fc, ac = self._filtro_periodo("cb.data", ini, fim)
                    sqlc, argsc = fc, list(ac)
                    if acao.get("cliente"):
                        n = norm(acao["cliente"])
                        sqlc += " AND (c.nome_norm = ? OR c.nome_norm LIKE ?)"
                        argsc += [n, n + " %"]
                    r["total"] += self._um(f"SELECT COALESCE(SUM(cb.valor_servicos), 0) FROM combos cb "
                                           f"JOIN clientes c ON c.id = cb.cliente_id WHERE 1=1 {sqlc}", *argsc)[0]
                    r["total"] -= self._um(f"SELECT COALESCE(SUM(cb.valor), 0) FROM estornos cb "
                                           f"JOIN clientes c ON c.id = cb.cliente_id WHERE cb.origem IN ('vendas', 'combos') "
                                           f"{sqlc}", *argsc)[0]
                if metrica == "faturamento":
                    produtos = 0
                    if not proc_id:          # de um procedimento: só serviço; senão, entra o que vendeu de produto
                        fp, ap = self._filtro_periodo("vp.data", ini, fim)
                        sqlp, argsp = fp, list(ap)
                        if acao.get("cliente"):
                            n = norm(acao["cliente"])
                            sqlp += " AND (c.nome_norm = ? OR c.nome_norm LIKE ?)"
                            argsp += [n, n + " %"]
                        produtos = self._um(f"SELECT COALESCE(SUM(vp.valor), 0) FROM vendas_produtos vp "
                                            f"LEFT JOIN clientes c ON c.id = vp.cliente_id WHERE 1=1 {sqlp}", *argsp)[0]
                        produtos -= self._um(f"SELECT COALESCE(SUM(vp.valor), 0) FROM estornos vp "
                                             f"LEFT JOIN clientes c ON c.id = vp.cliente_id "
                                             f"WHERE vp.origem = 'vendas_produtos' {sqlp}", *argsp)[0]
                    return ok(r["total"] + produtos, atendimentos=r["n"], servicos=r["total"], produtos=produtos)
                return ok(r["n"], faturamento=r["total"])
            if metrica == "saldo":
                return ok(self.saldo(ini, fim), lucro=self.lucro_negocio(ini, fim)["lucro"])
            if metrica == "ativo":
                if ini or fim:
                    premissas.append("o ativo é uma foto: vale o fim do período")
                return ok(self.ativo(min(fim, self.hoje()) if fim else None))
            if metrica == "saldo_com_estoque":
                return ok(self.saldo_com_estoque(ini, fim), periodo_inteiro=not (ini or fim))
            if metrica == "gastos":
                return ok(self.gastos(ini, fim, acao.get("descricao")))
            if metrica == "ticket_medio":
                return ok(self.ticket_medio(ini, fim))
            if metrica == "perdas":
                return ok(self.perdas(ini, fim))
            if metrica == "produtos_usados":
                return ok(self.produtos_usados(ini, fim))
            if metrica == "taxas":
                return ok(self.taxas_pagas(ini, fim))
            if metrica in ("a_receber", "a_pagar"):
                return ok(self.parcelas_futuras("entrada" if metrica == "a_receber" else "saida", ini, fim))
            if metrica == "vendas_produtos":
                return ok(self.vendas_de_produtos(ini, fim, acao.get("produto")))
            if metrica in ("lista_vendas", "lista_compras", "lista_despesas", "lista_perdas"):
                r = self.listar(metrica.split("_")[1], ini, fim, acao.get("cliente"), acao.get("produto"),
                                so_credito=norm(acao.get("forma_pagamento")) in ("credito", "parcelado"))
                if metrica == "lista_vendas" and acao.get("tipo_venda") in ("servicos", "produtos"):
                    quer = ("procedimento", "combo") if acao["tipo_venda"] == "servicos" else ("produto",)
                    r["linhas"] = [l for l in r["linhas"] if l["tipo"] in quer]
                    r["total"] = sum(l["valor"] for l in r["linhas"])
                    r["so"] = acao["tipo_venda"]
                return ok(r)
            if metrica == "lista_combos":
                return ok(self.combos_vendidos(ini, fim, acao.get("cliente")))
            if metrica == "maior_despesa":
                return ok(self.despesas_por_tipo(ini, fim))

        if intent == "consulta_estoque":
            if not metrica:
                if not acao.get("produto"):
                    return {"pergunta": "Você quer saber o estoque em **valor** (quanto dinheiro está parado) "
                                        "ou em **produtos** (quanto tem de cada um)?",
                            "opcoes": [{"rotulo": "Em valor", "valor": {"metrica": "valor_parado"},
                                        "sinonimos": ["valor", "dinheiro", "reais", "quanto vale"]},
                                       {"rotulo": "Em produtos", "valor": {"metrica": "quantidade"},
                                        "sinonimos": ["produto", "produtos", "quantidade", "itens", "cada"]}],
                            "premissas": sem_periodo, "periodo": None}
                metrica = "quantidade"
            if metrica == "valor_parado":
                return ok(self.valor_parado(), sem_periodo)
            if metrica == "rendimento":
                procs = [proc_id] if proc_id else [p["id"] for p in self._todos("SELECT id FROM procedimentos WHERE COALESCE(ativo, 1) = 1")]
                r = {self.procedimento(p)["nome"]: self.rendimento(p) for p in procs}
                return ok(r, sem_periodo, gargalos={self.procedimento(p)["nome"]: self.gargalo(p) for p in procs})
            if metrica == "quantidade":
                prods = self._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")
                if acao.get("produto"):
                    ids = self.candidatos("produto", acao["produto"])
                    if len(ids) > 1:
                        nomes = [self.produto(i)["nome"] for i in ids]
                        return {"pergunta": f"'{acao['produto']}' pode ser {' ou '.join(nomes)}. Qual?",
                                "opcoes": [{"rotulo": n, "valor": {"produto": n}} for n in nomes],
                                "premissas": sem_periodo, "periodo": None}
                    prods = [p for p in prods if p["id"] in ids] or prods
                return ok({p["nome"]: (self.estoque_base(p), p["unidade"]) for p in prods}, sem_periodo,
                          detalhes={p["nome"]: self.descrever_estoque(p) for p in prods})
            if metrica == "acabando":
                r = self.dias_ate_acabar()
                if acao.get("produto"):          # "quando acaba a gaze?": só o produto citado
                    ids = self.candidatos("produto", acao["produto"])
                    nomes = {self.produto(i)["nome"] for i in ids}
                    r = [x for x in r if x["produto"] in nomes] or r
                return ok(r, sem_periodo)
            if metrica == "mais_caro":
                return ok(self.produtos_por_preco(), sem_periodo)

        if intent == "consulta_lucratividade":
            if metrica == "resultado" and proc_id:
                metrica = "lucro"             # lucro de um procedimento: não depende do estoque
            if metrica in ("resultado", "lucro") and not proc_id:
                estoque = norm(acao.get("estoque"))
                if estoque not in ("com", "sem"):
                    # com estoque: o produto só vira custo quando é usado (competência)
                    # sem estoque: só o dinheiro que entrou e saiu (caixa)
                    return {"pergunta": "Você quer **considerando o estoque** (o produto só vira custo quando é "
                                        "usado) ou **sem considerar o estoque** (só o dinheiro que entrou e saiu)?",
                            "opcoes": [{"rotulo": "Considerando o estoque", "valor": {"estoque": "com"},
                                        "sinonimos": ["com estoque", "considerando", "contando", "com"]},
                                       {"rotulo": "Sem considerar o estoque", "valor": {"estoque": "sem"},
                                        "sinonimos": ["sem estoque", "sem", "so o dinheiro", "dinheiro", "caixa",
                                                      "financeiro"]}],
                            "premissas": premissas, "periodo": desc}
                if metrica == "resultado":
                    return ok(self.resultado_detalhado(ini, fim, estoque == "com"))
                if estoque == "com":
                    return ok({**self.lucro_negocio(ini, fim), "com_estoque": True}, caixa=self.saldo(ini, fim))
                cx = self.caixa_detalhado(ini, fim)
                return ok({"lucro": cx["saldo"], "entrou": cx["total_entradas"], "saiu": cx["total_saidas"],
                           "caixa": cx, "com_estoque": False}, lucro_com_estoque=self.lucro_negocio(ini, fim)["lucro"])
            if metrica == "lucro" and proc_id:
                return ok(self.lucro_procedimento(proc_id, ini, fim))
            if metrica == "lucro":
                return ok(self.lucro_negocio(ini, fim), caixa=self.saldo(ini, fim))
            if metrica == "ranking":
                return ok(self.ranking(ini, fim))
            if metrica == "mais_vendido":
                return ok(self.mais_vendidos(ini, fim))
            if metrica == "custo_procedimento":
                return ok(self.custo_por_procedimento(ini, fim))
            if metrica == "preco_procedimento":
                return ok(self.preco_por_procedimento(ini, fim))
            if metrica == "prejuizo":
                return ok(self.prejuizos(ini, fim))

        if intent == "consulta_simulacao":
            if acao.get("meta_lucro") and acao.get("restante"):
                return {"resultado": self.meta_restante(float(acao["meta_lucro"])), "premissas": [], "periodo": None}
            return {"resultado": self.simular(acao.get("itens"), acao.get("valor"), acao.get("compras"),
                                              acao.get("despesas_extras"), acao.get("despesas"), acao.get("meta_lucro")),
                    "premissas": [], "periodo": None}

        if intent == "consulta_clientes" and metrica == "faltas":
            return ok(self.ranking_faltas(ini, fim))
        if intent == "consulta_clientes":
            if metrica in ("lucro", "visitas", "valor"):
                return ok(self.ranking_clientes(metrica, ini, fim, menos=norm(acao.get("ordem")) == "menos",
                                                tipo=acao.get("tipo_venda")))
            if metrica == "sessoes":
                return ok(self.sessoes_pendentes(acao.get("cliente")), sem_periodo)
            if metrica == "inativos":
                dias = int(acao.get("quantidade") or self.cfg_ou("dias_cliente_inativa", 60))
                return ok(self.clientes_inativos(dias), sem_periodo, dias=dias)

        raise ValueError(f"Consulta não suportada: {intent} / {metrica}")

    def cfg_ou(self, chave, padrao):
        r = self._um("SELECT valor FROM configuracao WHERE chave = ?", chave)
        return r[0] if r else padrao

    @staticmethod
    def _filtro_periodo(coluna, ini, fim):
        sql, args = "", []
        if ini:
            sql += f" AND {coluna} >= ?"
            args.append(ini.isoformat())
        if fim:
            sql += f" AND {coluna} <= ?"
            args.append(fim.isoformat())
        return sql, args

    def _soma(self, tabela, coluna_valor, ini, fim, extra="", extra_args=()):
        f, a = self._filtro_periodo("data", ini, fim)
        return self._um(f"SELECT COALESCE(SUM({coluna_valor}), 0) FROM {tabela} WHERE 1=1 {extra} {f}",
                        *extra_args, *a)[0]

    # ------------------------------------------------------------------ dinheiro
    def faturamento(self, ini=None, fim=None):
        """Tudo o que entrou de vendas: procedimentos + produtos vendidos para levar para casa."""
        return self.faturamento_servicos(ini, fim) + self.faturamento_produtos(ini, fim)

    def faturamento_servicos(self, ini=None, fim=None):
        """Procedimentos avulsos + a parte de serviços dos combos vendidos (entra na data da venda) − devoluções."""
        return (self._soma("vendas", "valor", ini, fim) + self._soma("combos", "valor_servicos", ini, fim)
                - self._soma("estornos", "valor", ini, fim, "AND origem IN ('vendas', 'combos')"))

    def faturamento_produtos(self, ini=None, fim=None):
        return (self._soma("vendas_produtos", "valor", ini, fim)
                - self._soma("estornos", "valor", ini, fim, "AND origem = 'vendas_produtos'"))

    def compras(self, ini=None, fim=None):
        return self._soma("movimentacoes_estoque", "valor", ini, fim, "AND tipo = 'compra'")

    def despesas(self, ini=None, fim=None):
        return self._soma("despesas", "valor", ini, fim)

    AVISTA = "COALESCE(forma_pagamento, '') NOT IN ('credito', 'dividido')"

    def caixa_detalhado(self, ini=None, fim=None):
        """O dinheiro que de fato entrou e saiu no período (regime de caixa).

        À vista: conta na data da venda/compra. No crédito: conta cada parcela na data dela.
        A taxa da maquininha não sai do caixa (vem descontada nas parcelas).
        """
        s = lambda tab, extra="": self._soma(tab, "valor", ini, fim, f"AND {self.AVISTA} {extra}")
        # o caixa de um período que inclui hoje vai só até hoje (parcela futura ainda não entrou nem saiu);
        # num período todo no futuro ("mês que vem"), vale a previsão das parcelas
        hoje = self.hoje()
        fim_par = fim if (ini and ini > hoje) else min(fim or hoje, hoje)
        par = lambda sentido: self._soma("parcelas", "valor", ini, fim_par, "AND sentido = ?", (sentido,))
        entradas = {"vendas à vista": s("vendas") + s("vendas_produtos", "AND combo_id IS NULL") + s("combos")
                    + self._soma("pagamentos", "valor", ini, fim, "AND forma <> 'credito'"),
                    "parcelas recebidas": par("entrada")}
        saidas = {"devoluções a clientes": self._soma("estornos", "valor", ini, fim),
                  "compras de produtos à vista": s("movimentacoes_estoque", "AND tipo = 'compra'"),
                  "despesas à vista": s("despesas", "AND COALESCE(forma_pagamento, '') <> 'retida'"),
                  "parcelas pagas": par("saida")}
        e, sai = sum(entradas.values()), sum(saidas.values())
        return {"entradas": entradas, "saidas": saidas, "total_entradas": e, "total_saidas": sai, "saldo": e - sai}

    def saldo(self, ini=None, fim=None):
        """Caixa: o dinheiro que entrou menos o que saiu (parcelas do crédito contam na data delas).

        Comparar com o lucro, em que venda e compra contam inteiras na data em que aconteceram e o
        produto só vira custo quando é usado.
        """
        return self.caixa_detalhado(ini, fim)["saldo"]

    def em_aberto(self, sentido, dia=None):
        """Parcelas que ainda vão entrar ('entrada' = a receber) ou sair ('saida' = a pagar) depois de `dia`."""
        dia = (dia or self.hoje()).isoformat()
        return self._um("SELECT COALESCE(SUM(valor), 0) FROM parcelas WHERE sentido = ? AND data > ? AND data_origem <= ?",
                        sentido, dia, dia)[0]

    def parcelas_futuras(self, sentido, ini=None, fim=None):
        """As parcelas a receber/pagar (depois de hoje), uma por linha."""
        hoje = self.hoje()
        f, a = self._filtro_periodo("data", ini, fim)
        linhas = self._todos(f"SELECT * FROM parcelas WHERE sentido = ? AND data > ? AND data_origem <= ? {f} ORDER BY data",
                             sentido, hoje.isoformat(), hoje.isoformat(), *a)
        lista = [{"data": l["data"], "descricao": l["descricao"], "parcela": f"{l['numero']}/{l['total']}",
                  "valor": l["valor"]} for l in linhas]
        return {"total": sum(x["valor"] for x in lista), "parcelas": lista}

    def valor_estoque_em(self, dia=None):
        """Valor do estoque ao fim de `dia` (None = hoje), refeito pelas movimentações:
        entradas (saldo inicial e compras, pelo preço pago) − saídas (consumo, perdas, ajustes e vendas,
        pelo custo médio da época). No dia de hoje, é igual ao valor_parado()."""
        f, a = self._filtro_periodo("data", None, dia)
        return self._um(f"SELECT COALESCE(SUM(CASE WHEN tipo IN ('saldo_inicial', 'compra') THEN valor "
                        f"ELSE -valor END), 0) FROM movimentacoes_estoque WHERE 1=1 {f}", *a)[0]

    def saldo_com_estoque(self, ini=None, fim=None):
        """Caixa do período + quanto o estoque mudou no período (= resultado, igual ao lucro do negócio).

        Comprar produto não muda este saldo: o dinheiro sai do caixa, mas entra no estoque.
        Usar produto muda: o estoque diminui (o custo aparece quando usa).
          caixa            vendas − compras − despesas do período (o que a conta do banco mostra)
          estoque_inicio   valor do estoque no começo do período (histórico todo: o saldo inicial)
          estoque_fim      valor do estoque no fim do período (ou hoje)
          resultado        caixa + (estoque_fim − estoque_inicio)  → sempre igual ao lucro_negocio
          saldo            caixa + estoque_fim: o que ela TEM (só faz sentido no histórico todo)
        """
        caixa = self.saldo(ini, fim)
        # vendas e compras no crédito: o que ficou a receber/pagar também faz parte do resultado
        antes = ini - timedelta(days=1) if ini else None
        fim_dia = min(fim, self.hoje()) if fim else self.hoje()
        d_receber = self.em_aberto("entrada", fim_dia) - (self.em_aberto("entrada", antes) if antes else 0)
        d_pagar = self.em_aberto("saida", fim_dia) - (self.em_aberto("saida", antes) if antes else 0)
        # o saldo inicial é estoque que JÁ EXISTIA quando ela começou a usar o sistema: conta como
        # estoque do começo, mesmo que tenha sido registrado no meio do período
        saldos_iniciais = self._soma("movimentacoes_estoque", "valor", ini, fim, "AND tipo = 'saldo_inicial'")
        est_ini = (self.valor_estoque_em(ini - timedelta(days=1)) if ini else 0) + saldos_iniciais
        fim_real = min(fim, self.hoje()) if fim else None
        est_fim = self.valor_estoque_em(fim_real) if fim_real and fim_real < self.hoje() else self.valor_parado()
        variacao = est_fim - est_ini
        return {"caixa": caixa, "estoque_inicio": est_ini, "estoque_fim": est_fim, "variacao_estoque": variacao,
                "resultado": caixa + variacao + d_receber - d_pagar, "saldo": caixa + est_fim,
                # nomes antigos, mantidos para compatibilidade
                "estoque": est_fim, "estoque_inicial": est_ini, "gerado": caixa + variacao + d_receber - d_pagar}

    # palavras que significam "todas as despesas" ou "todas as compras", e não uma despesa com esse nome
    GERAL_DESPESAS = {"despesa", "despesas", "despesas fixas", "conta", "contas", "custos fixos", "custo fixo"}
    GERAL_COMPRAS = {"produto", "produtos", "compra", "compras", "compras de produtos", "material", "materiais",
                     "insumo", "insumos", "estoque"}

    SINONIMOS_DESPESA = {"luz": ["energia"], "energia": ["luz"], "net": ["internet"], "wifi": ["internet"],
                         "insta": ["instagram"], "instagram": ["insta"], "anuncio": ["anuncio", "propaganda"],
                         "mei": ["mei", "das"], "das": ["mei"], "agua": ["agua", "saneamento"],
                         "propaganda": ["anuncio"], "imposto": ["mei", "das", "imposto"]}

    def gastos(self, ini=None, fim=None, descricao=None):
        compras = self.compras(ini, fim)
        d = norm(descricao)
        if d in self.GERAL_COMPRAS or (d and "produto" in d):
            return {"compras de produtos": compras}
        if d in self.GERAL_DESPESAS:
            return {"despesas": self.despesas(ini, fim)}
        if d:
            termos = [x.strip() for x in re.split(r",| e ", d) if x.strip()]
            # o jeito que ela fala × o jeito que a conta foi lançada ("luz" = "energia elétrica")
            termos += [s for x in termos for k, alts in self.SINONIMOS_DESPESA.items() if k in x.split() or k == x
                       for s in alts]
            f, a = self._filtro_periodo("data", ini, fim)
            soma = 0
            for linha in self._todos(f"SELECT descricao, valor FROM despesas WHERE 1=1 {f}", *a):
                nd = norm(linha["descricao"]) or ""
                if any(x in nd or nd in x for x in termos):
                    soma += linha["valor"]
            return {f"despesas com {descricao}": soma}
        desp = self.despesas(ini, fim)
        return {"compras de produtos": compras, "despesas": desp, "total": compras + desp}

    def perdas(self, ini=None, fim=None):
        """Produtos perdidos sem uso (quebrou, venceu, derramou...), pelo custo, agrupados por produto."""
        f, a = self._filtro_periodo("m.data", ini, fim)
        linhas = self._todos(f"SELECT p.nome, p.unidade, m.quantidade, m.valor, m.motivo FROM movimentacoes_estoque m "
                             f"JOIN produtos p ON p.id = m.produto_id WHERE m.tipo = 'perda' {f}", *a)
        g = {}
        for l in linhas:
            x = g.setdefault(l["nome"], {"produto": l["nome"], "unidade": l["unidade"], "quantidade": 0,
                                         "valor": 0, "vezes": 0, "motivos": []})
            x["quantidade"] += l["quantidade"]
            x["valor"] += l["valor"]
            x["vezes"] += 1
            if l["motivo"] and l["motivo"] not in x["motivos"]:
                x["motivos"].append(l["motivo"])
        lista = sorted(g.values(), key=lambda x: -x["valor"])
        return {"total": sum(x["valor"] for x in lista), "produtos": lista}

    def produtos_usados(self, ini=None, fim=None):
        """Custo dos produtos usados nos atendimentos (o que entra no lucro), por produto.

        Inclui a correção dos potes que acabaram no período (tipo 'ajuste'): o uso de um pote é
        estimado pela receita e, quando ele acaba, a diferença para o real entra aqui.
        """
        f, a = self._filtro_periodo("m.data", ini, fim)
        linhas = self._todos(f"SELECT p.nome, p.unidade, SUM(m.quantidade) AS q, SUM(m.valor) AS v, "
                             f"SUM(CASE WHEN m.tipo = 'ajuste' THEN m.valor ELSE 0 END) AS aj "
                             f"FROM movimentacoes_estoque m JOIN produtos p ON p.id = m.produto_id "
                             f"WHERE (m.tipo = 'consumo' OR (m.tipo = 'ajuste' AND NOT COALESCE(m.motivo, '') LIKE 'contagem%')) "
                             f"{f} GROUP BY p.id ORDER BY v DESC", *a)
        lista = [{"produto": l["nome"], "unidade": l["unidade"], "quantidade": l["q"], "valor": l["v"],
                  "correcao": l["aj"]} for l in linhas]
        return {"total": sum(x["valor"] for x in lista), "correcao": sum(x["correcao"] for x in lista),
                "produtos": lista}

    def resultado_detalhado(self, ini=None, fim=None, com_estoque=True):
        """O balanço do período: entradas e saídas linha por linha, e o lucro no fim.

        Com estoque (competência): as saídas de produto são o que foi USADO e perdido.
        Sem estoque (caixa): as saídas de produto são o que foi COMPRADO.
        """
        f, a = self._filtro_periodo("data", ini, fim)
        n = self._um(f"SELECT COUNT(*) FROM vendas WHERE 1=1 {f}", *a)[0]
        n_prod = self._um(f"SELECT COUNT(*) FROM vendas_produtos WHERE 1=1 {f}", *a)[0]
        entradas = [(f"Procedimentos ({n} atendimentos)", self._soma("vendas", "valor", ini, fim))]
        n_combos = self._um(f"SELECT COUNT(*) FROM combos WHERE 1=1 {f}", *a)[0]
        if n_combos:
            entradas.append((f"Combos vendidos ({n_combos})", self._soma("combos", "valor_servicos", ini, fim)))
        if n_prod:
            entradas.append((f"Produtos vendidos ({n_prod} vendas)", self.faturamento_produtos(ini, fim)))
        if com_estoque:
            l = self.lucro_negocio(ini, fim)
            saidas = [("Devoluções a clientes", self._soma("estornos", "valor", ini, fim)),
                      ("Produtos usados nos atendimentos", l["produtos_usados"]),
                      ("Custo dos produtos vendidos", l["custo_vendidos"]), ("Perdas de produto", l["perdas"]),
                      ("Correção de inventário (contagem do estoque)", l["correcao_inventario"])]
        else:
            # só o dinheiro: o que entrou e saiu de verdade (parcelas do crédito na data delas)
            cx = self.caixa_detalhado(ini, fim)
            entradas = [("Vendas recebidas à vista", cx["entradas"]["vendas à vista"]),
                        ("Parcelas recebidas (crédito)", cx["entradas"]["parcelas recebidas"])]
            entradas = [(n, v) for n, v in entradas if abs(v) > 0.005] or [("Vendas recebidas", 0.0)]
            saidas = [("Devoluções a clientes", cx["saidas"]["devoluções a clientes"]),
                      ("Compras de produtos à vista", cx["saidas"]["compras de produtos à vista"]),
                      ("Parcelas pagas (crédito)", cx["saidas"]["parcelas pagas"])]
            fd, ad = self._filtro_periodo("data", ini, fim)
            for r in self._todos(f"SELECT descricao, SUM(valor) AS v FROM despesas WHERE {self.AVISTA} "
                                 f"AND COALESCE(forma_pagamento, '') <> 'retida' {fd} GROUP BY lower(descricao) "
                                 f"ORDER BY v DESC", *ad):
                saidas.append((r["descricao"][0].upper() + r["descricao"][1:], r["v"]))
            saidas = [(nome, v) for nome, v in saidas if abs(v) > 0.005]
            total_e, total_s = sum(v for _, v in entradas), sum(v for _, v in saidas)
            return {"com_estoque": False, "entradas": entradas, "saidas": saidas, "total_entradas": total_e,
                    "total_saidas": total_s, "lucro": total_e - total_s,
                    "lucro_outra_visao": self.lucro_negocio(ini, fim)["lucro"]}
        saidas += [(d["descricao"][0].upper() + d["descricao"][1:], d["total"]) for d in self.despesas_por_tipo(ini, fim)]
        saidas = [(nome, v) for nome, v in saidas if abs(v) > 0.005]
        total_e, total_s = sum(v for _, v in entradas), sum(v for _, v in saidas)
        outro = self.saldo(ini, fim) if com_estoque else self.lucro_negocio(ini, fim)["lucro"]
        return {"com_estoque": com_estoque, "entradas": entradas, "saidas": saidas, "total_entradas": total_e,
                "total_saidas": total_s, "lucro": total_e - total_s, "lucro_outra_visao": outro}

    def ativo(self, dia=None):
        """O que o estúdio TEM num dia (hoje, se não disser): dinheiro em caixa + produtos em estoque.

        O caixa conta o que entrou e saiu desde que ela começou a usar o sistema (o dinheiro que já
        existia antes não é conhecido). Equipamentos e dívidas ainda não são registrados, por isso
        o patrimônio (ativo − dívidas) hoje é igual ao ativo.
        """
        caixa = self.saldo(None, dia)
        estoque = self.valor_estoque_em(dia) if dia and dia < self.hoje() else self.valor_parado()
        receber, pagar = self.em_aberto("entrada", dia), self.em_aberto("saida", dia)
        total = caixa + estoque + receber
        return {"caixa": caixa, "estoque": estoque, "a_receber": receber, "a_pagar": pagar, "total": total,
                "patrimonio": total - pagar}

    def vendas_de_produtos(self, ini=None, fim=None, produto=None):
        """Produtos vendidos para levar para casa: quanto faturou, quanto custou e o lucro, por produto."""
        f, a = self._filtro_periodo("vp.data", ini, fim)
        linhas = self._todos(f"SELECT p.id, p.nome, p.tipo_embalagem, SUM(vp.embalagens) AS emb, COUNT(*) AS n, "
                             f"SUM(vp.valor) AS valor, SUM(vp.custo) AS custo FROM vendas_produtos vp "
                             f"JOIN produtos p ON p.id = vp.produto_id WHERE 1=1 {f} GROUP BY p.id", *a)
        if produto:
            ids = set(self.candidatos("produto", produto))
            linhas = [l for l in linhas if l["id"] in ids]
        lista = sorted(({"produto": l["nome"], "embalagem": l["tipo_embalagem"], "quantidade": l["emb"],
                         "vendas": l["n"], "valor": l["valor"], "custo": l["custo"], "lucro": l["valor"] - l["custo"]}
                        for l in linhas), key=lambda x: -x["valor"])
        return {"total": sum(x["valor"] for x in lista), "custo": sum(x["custo"] for x in lista),
                "lucro": sum(x["lucro"] for x in lista), "vendas": sum(x["vendas"] for x in lista), "produtos": lista}

    def listar(self, tipo, ini=None, fim=None, cliente=None, produto=None, so_credito=False):
        """Os registros do período, um por linha: 'quais vendas registrei esse mês?'.

        tipo: vendas (procedimentos + produtos), compras, despesas ou perdas.
        """
        linhas = []
        if tipo == "vendas":
            f, a = self._filtro_periodo("v.data", ini, fim)
            for r in self._todos(f"SELECT v.id, v.data, v.valor, v.combo_item_id, v.forma_pagamento, v.parcelas, "
                                 f"p.nome AS item, c.nome AS cliente "
                                 f"FROM vendas v JOIN procedimentos p ON p.id = v.procedimento_id "
                                 f"JOIN clientes c ON c.id = v.cliente_id WHERE 1=1 {f}", *a):
                linhas.append({"data": r["data"], "tipo": "procedimento",
                               "item": r["item"] + (" (sessão do combo)" if r["combo_item_id"] else ""),
                               "cliente": r["cliente"], "valor": r["valor"],
                               "pagamento": self._texto_pagamento("vendas", r["id"], r["forma_pagamento"], r["parcelas"])})
            fc, ac = self._filtro_periodo("cb.data", ini, fim)
            for r in self._todos(f"SELECT cb.id, cb.data, cb.valor_servicos, cb.descricao, cb.forma_pagamento, cb.parcelas, "
                                 f"c.nome AS cliente FROM combos cb "
                                 f"JOIN clientes c ON c.id = cb.cliente_id WHERE 1=1 {fc}", *ac):
                linhas.append({"data": r["data"], "tipo": "combo", "item": f"Combo: {r['descricao']}",
                               "cliente": r["cliente"], "valor": r["valor_servicos"],
                               "pagamento": self._texto_pagamento("combos", r["id"], r["forma_pagamento"], r["parcelas"])})
            f, a = self._filtro_periodo("vp.data", ini, fim)
            for r in self._todos(f"SELECT vp.id, vp.data, vp.valor, vp.embalagens, vp.forma_pagamento, vp.parcelas, "
                                 f"p.nome AS item, p.tipo_embalagem, "
                                 f"c.nome AS cliente FROM vendas_produtos vp JOIN produtos p ON p.id = vp.produto_id "
                                 f"LEFT JOIN clientes c ON c.id = vp.cliente_id WHERE 1=1 {f}", *a):
                linhas.append({"data": r["data"], "tipo": "produto",
                               "item": f"{_fmt(round(r['embalagens'], 2))} {r['tipo_embalagem']}(s) de {r['item']}",
                               "cliente": r["cliente"] or "-", "valor": r["valor"],
                               "pagamento": self._texto_pagamento("vendas_produtos", r["id"], r["forma_pagamento"],
                                                                  r["parcelas"])})
        elif tipo in ("compras", "perdas"):
            f, a = self._filtro_periodo("m.data", ini, fim)
            tp = "compra" if tipo == "compras" else "perda"
            for r in self._todos(f"SELECT m.data, m.valor, m.quantidade, m.motivo, p.nome AS item, p.unidade, "
                                 f"p.tamanho_embalagem, p.tipo_embalagem FROM movimentacoes_estoque m "
                                 f"JOIN produtos p ON p.id = m.produto_id WHERE m.tipo = ? {f}", tp, *a):
                qtd = (f"{_fmt(round(r['quantidade'] / r['tamanho_embalagem'], 2))} {r['tipo_embalagem']}(s)"
                       if tp == "compra" else f"{_fmt(round(r['quantidade'], 1))} {r['unidade']}")
                linhas.append({"data": r["data"], "tipo": tp, "item": f"{qtd} de {r['item']}",
                               "cliente": r["motivo"] or "-", "valor": r["valor"]})
        elif tipo == "despesas":
            f, a = self._filtro_periodo("data", ini, fim)
            for r in self._todos(f"SELECT data, valor, descricao FROM despesas WHERE 1=1 {f}", *a):
                linhas.append({"data": r["data"], "tipo": "despesa", "item": r["descricao"], "cliente": "-",
                               "valor": r["valor"]})
        if tipo == "vendas":    # devoluções aparecem na lista, com valor negativo
            fe, ae = self._filtro_periodo("e.data", ini, fim)
            for r in self._todos(f"SELECT e.data, e.valor, e.origem, c.nome AS cliente FROM estornos e "
                                 f"LEFT JOIN clientes c ON c.id = e.cliente_id WHERE 1=1 {fe}", *ae):
                linhas.append({"data": r["data"], "tipo": "produto" if r["origem"] == "vendas_produtos" else "procedimento",
                               "item": "Devolução à cliente", "cliente": r["cliente"] or "-", "valor": -r["valor"],
                               "pagamento": "-"})
        if so_credito:          # "quem pagou parcelado / no cartão de crédito" (inclui a parte no crédito)
            linhas = [l for l in linhas if "crédito" in (l.get("pagamento") or "")]
        if cliente:
            n = norm(cliente)
            linhas = [l for l in linhas if (norm(l["cliente"]) or "").startswith(n)]
        if produto:
            n = norm(produto)
            linhas = [l for l in linhas if n in (norm(l["item"]) or "")]
        linhas.sort(key=lambda l: l["data"], reverse=True)
        return {"tipo": tipo, "linhas": linhas, "total": sum(l["valor"] for l in linhas)}

    def _texto_pagamento(self, tabela, rid, forma, parcelas):
        """'pix', 'crédito 3x' ou, se foi dividido, 'pix R$ 150,00 + crédito 2x R$ 200,00'."""
        if forma != "dividido":
            return _pagto(forma, parcelas)
        return " + ".join(f"{_pagto(p['forma'], p['parcelas'])} {brl(p['valor'])}" for p in
                          self._todos("SELECT * FROM pagamentos WHERE origem = ? AND origem_id = ? ORDER BY id", tabela, rid))

    def combos_vendidos(self, ini=None, fim=None, cliente=None):
        """Combos vendidos no período: cliente, o que tem, valor, pagamento e quantas sessões já foram feitas."""
        f, a = self._filtro_periodo("cb.data", ini, fim)
        lista = []
        for cb in self._todos(f"SELECT cb.*, c.nome AS cliente FROM combos cb JOIN clientes c ON c.id = cb.cliente_id "
                              f"WHERE 1=1 {f} ORDER BY cb.data DESC", *a):
            s = self._um("SELECT COALESCE(SUM(quantidade), 0), COALESCE(SUM(usados), 0) FROM combo_itens WHERE combo_id = ?",
                         cb["id"])
            lista.append({"data": cb["data"], "cliente": cb["cliente"], "itens": cb["descricao"], "valor": cb["valor"],
                          "pagamento": self._texto_pagamento("combos", cb["id"], cb["forma_pagamento"], cb["parcelas"]),
                          "sessoes": s[0], "feitas": s[1]})
        if cliente:
            n = norm(cliente)
            lista = [x for x in lista if (norm(x["cliente"]) or "").startswith(n)]
        return {"combos": lista, "total": sum(x["valor"] for x in lista)}

    def custo_de_um_atendimento(self, proc_id):
        """Quanto custam hoje os produtos que um atendimento usa (pela receita e o custo médio)."""
        return sum(l["quantidade"] * self.produto(l["produto_id"])["custo_medio_unit"] for l in
                   self._todos("SELECT * FROM receita_procedimento WHERE procedimento_id = ?", proc_id))

    def despesa_mensal_media(self, meses=3):
        """Média das despesas nos últimos meses completos (o 'mês normal' de contas)."""
        hoje = self.hoje()
        total = 0
        for k in range(1, meses + 1):
            ano, mes = _somar_meses(hoje.year, hoje.month, -k)
            total += self.despesas(*_mes(ano, mes))
        return total / meses

    def simular(self, itens=None, faturamento_extra=None, compras=None, despesas_extras=None,
                despesas=None, meta_lucro=None):
        """'Se eu fizer 3 botox, 4 peelings e 5 limpezas, qual meu lucro?' Um mês hipotético.

        Receita: preço de tabela de cada procedimento (+ outras vendas que ela disser).
        Custo: os produtos que cada procedimento usa, pelo custo médio de hoje.
        Despesas: a média das despesas dos últimos 3 meses (+ extras que ela disser, ex.: um curso).
        Sem estoque (só o dinheiro): troca o custo dos produtos usados pelas compras que ela disser.
        """
        if meta_lucro:
            return self.meta_de_lucro(float(meta_lucro), compras, despesas_extras, despesas)
        linhas, receita, custo, falta = [], 0.0, 0.0, []
        for it in itens or []:
            ids = self.candidatos("procedimento", it.get("procedimento") or it.get("nome"))
            if len(ids) != 1:
                continue
            proc, q = self.procedimento(ids[0]), float(it.get("quantidade") or 1)
            do_combo = bool(it.get("combo"))      # sessão de combo já pago: gasta produto, não traz receita
            r, cst = (0.0 if do_combo else proc["preco_padrao"] * q), self.custo_de_um_atendimento(proc["id"]) * q
            linhas.append({"procedimento": proc["nome"], "quantidade": q, "receita": r, "custo": cst, "combo": do_combo})
            receita, custo = receita + r, custo + cst
            if self.rendimento(proc["id"]) < q:
                falta.append(f"{proc['nome']} (dá para fazer {self.rendimento(proc['id'])} com o estoque de hoje)")
        extra = float(faturamento_extra or 0)
        if extra:
            # venda sem dizer o que: custo de produto pela proporção dos últimos 3 meses
            ini = _mes(*_somar_meses(self.hoje().year, self.hoje().month, -3))[0]
            fim = _mes(*_somar_meses(self.hoje().year, self.hoje().month, -1))[1]
            fat = self.faturamento(ini, fim)
            proporcao = self.lucro_negocio(ini, fim)["produtos_usados"] / fat if fat else 0
            receita, custo = receita + extra, custo + extra * proporcao
        desp_fixas = float(despesas) if despesas else self.despesa_mensal_media()
        desp_extra = float(despesas_extras or 0)
        comp = float(compras or 0)
        return {"itens": linhas, "receita": receita, "custo_produtos": custo, "despesas_fixas": desp_fixas,
                "despesas_extras": desp_extra, "compras": comp,
                "lucro_com_estoque": receita - custo - desp_fixas - desp_extra,
                "caixa": receita - comp - desp_fixas - desp_extra, "falta_estoque": falta,
                "venda_sem_detalhe": extra, "despesas_informadas": bool(despesas)}

    SERIE = {"faturamento", "atendimentos", "gastos", "perdas", "produtos_usados", "vendas_produtos", "lucro"}
    MESES_CURTOS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

    def serie_mensal(self, metrica, ini=None, fim=None, com_estoque=True):
        """Uma métrica mês a mês ('faturamento mês a mês', 'evolução do lucro'). Sem período: os últimos 12 meses."""
        hoje = self.hoje()
        fim = min(fim or hoje, hoje)
        if ini is None:
            ini = _mes(*_somar_meses(hoje.year, hoje.month, -11))[0]
        valores = []
        ano, mes = ini.year, ini.month
        while (ano, mes) <= (fim.year, fim.month):
            a, b = _mes(ano, mes)
            a, b = max(a, ini), min(b, fim)
            if metrica == "faturamento":
                v = self.faturamento(a, b)
            elif metrica == "atendimentos":
                v = self._um("SELECT COUNT(*) FROM vendas WHERE data BETWEEN ? AND ?", a.isoformat(), b.isoformat())[0]
            elif metrica == "gastos":
                v = self.compras(a, b) + self.despesas(a, b)
            elif metrica == "perdas":
                v = self.lucro_negocio(a, b)["perdas"]
            elif metrica == "produtos_usados":
                v = self.lucro_negocio(a, b)["produtos_usados"]
            elif metrica == "vendas_produtos":
                v = self.faturamento_produtos(a, b)
            else:   # lucro
                v = self.lucro_negocio(a, b)["lucro"] if com_estoque else self.saldo(a, b)
            valores.append({"mes": f"{self.MESES_CURTOS[mes - 1]}/{str(ano)[2:]}", "valor": v,
                            "parcial": b < _mes(ano, mes)[1]})
            ano, mes = _somar_meses(ano, mes, 1)
        return {"metrica": metrica, "meses": valores, "com_estoque": com_estoque}

    def meses_no_periodo(self, ini=None, fim=None):
        """Quantos meses o período tem (para 'média por mês'). Histórico todo: desde o 1º registro até hoje."""
        if ini is None:
            primeiro = self._um("SELECT MIN(data) FROM (SELECT data FROM vendas UNION ALL SELECT data FROM despesas "
                                "UNION ALL SELECT data FROM movimentacoes_estoque WHERE tipo <> 'saldo_inicial')")[0]
            ini = date.fromisoformat(primeiro) if primeiro else self.hoje()
        fim = min(fim or self.hoje(), self.hoje())
        if fim < ini:
            return 1
        # pelo calendário: mês completo = 1; mês em parte = a fração dos dias dele (jun a ago = 3 exatos)
        total, ano, mes = 0.0, ini.year, ini.month
        while (ano, mes) <= (fim.year, fim.month):
            a, b = _mes(ano, mes)
            dias_mes = (b - a).days + 1
            total += ((min(b, fim) - max(a, ini)).days + 1) / dias_mes
            ano, mes = _somar_meses(ano, mes, 1)
        return max(total, 1 / 31)

    def meta_restante(self, meta):
        """'Quanto preciso vender AINDA para lucrar 5 mil (este mês)?': desconta o que já foi feito no mês."""
        hoje = self.hoje()
        ini, fim = _mes(hoje.year, hoje.month)
        base = self.meta_de_lucro(meta)                          # proporção de custo e ticket dos últimos 3 meses
        lucro_ja = self.lucro_negocio(ini, hoje)["lucro"]
        caixa_ja = self.saldo(ini, hoje)
        desp_ja = self.despesas(ini, hoje)
        desp_faltam = max(self.despesa_mensal_media() - desp_ja, 0)   # o que ainda deve vir de despesa no mês
        falta_com = max(meta - lucro_ja, 0)
        falta_sem = max(meta - caixa_ja, 0)
        p = base["proporcao_custo"]
        venda_com = (falta_com + desp_faltam) / (1 - p) if p < 1 else None
        venda_sem = falta_sem + desp_faltam
        return {**base, "restante": True, "lucro_ja": lucro_ja, "caixa_ja": caixa_ja, "despesas_faltam": desp_faltam,
                "venda_com_estoque": venda_com, "venda_sem_estoque": venda_sem,
                "atendimentos_com": venda_com / base["ticket"] if venda_com else 0,
                "atendimentos_sem": venda_sem / base["ticket"], "dias_restantes": (fim - hoje).days}

    def meta_de_lucro(self, meta, compras=None, despesas_extras=None, despesas=None):
        """'Quanto preciso vender para lucrar 7 mil?': a venda necessária, com e sem considerar o estoque.

        Com estoque: venda × (1 − custo de produto por real vendido) − despesas = meta.
        Sem estoque (só o dinheiro): venda − compras − despesas = meta.
        A proporção de custo e o ticket médio vêm dos últimos 3 meses completos.
        """
        hoje = self.hoje()
        ini = _mes(*_somar_meses(hoje.year, hoje.month, -3))[0]
        fim = _mes(*_somar_meses(hoje.year, hoje.month, -1))[1]
        fat = self.faturamento(ini, fim)
        l = self.lucro_negocio(ini, fim)
        # tudo que é custo de produto no lucro: usados, vendidos para levar, perdas e correção de inventário
        proporcao = (l["produtos_usados"] + l["custo_vendidos"] + l["perdas"] + l.get("correcao_inventario", 0)) / fat \
            if fat else 0
        desp = (float(despesas) if despesas else self.despesa_mensal_media()) + float(despesas_extras or 0)
        comp = float(compras or 0)
        venda_com = (meta + desp) / (1 - proporcao) if proporcao < 1 else None
        venda_sem = meta + desp + comp
        tk = self.ticket_medio(ini, fim)["ticket"] or 1
        return {"meta": meta, "despesas": desp, "compras": comp, "proporcao_custo": proporcao, "ticket": tk,
                "venda_com_estoque": venda_com, "venda_sem_estoque": venda_sem,
                "atendimentos_com": venda_com / tk if venda_com else None, "atendimentos_sem": venda_sem / tk,
                "faturamento_medio": fat / 3}

    def ticket_medio(self, ini=None, fim=None):
        f, a = self._filtro_periodo("data", ini, fim)
        r = dict(self._um(f"SELECT COALESCE(SUM(valor), 0) AS fat, COUNT(*) AS n, "
                          f"COALESCE(SUM(valor > 0 OR combo_item_id IS NOT NULL), 0) AS pagos FROM vendas WHERE 1=1 {f}", *a))
        r["fat"] += self._soma("combos", "valor_servicos", ini, fim)
        return {"ticket": r["fat"] / r["n"] if r["n"] else 0,
                "ticket_pagos": r["fat"] / r["pagos"] if r["pagos"] else 0,
                "faturamento": r["fat"], "atendimentos": r["n"], "gratuitos": r["n"] - r["pagos"]}

    def despesas_por_tipo(self, ini=None, fim=None):
        """Despesas somadas por descrição (acentos e maiúsculas ignorados), da maior para a menor."""
        f, a = self._filtro_periodo("data", ini, fim)
        grupos = {}
        for linha in self._todos(f"SELECT descricao, valor FROM despesas WHERE 1=1 {f}", *a):
            g = grupos.setdefault(norm(linha["descricao"]), {"descricao": linha["descricao"], "vezes": 0, "total": 0})
            g["vezes"] += 1
            g["total"] += linha["valor"]
        total = sum(g["total"] for g in grupos.values())
        for g in grupos.values():
            g["percentual"] = g["total"] / total if total else 0
        return sorted(grupos.values(), key=lambda g: -g["total"])

    # ------------------------------------------------------------------ estoque
    def valor_parado(self):
        return sum(self.estoque_base(p) * p["custo_medio_unit"] for p in self._todos("SELECT * FROM produtos"))

    def descrever_estoque(self, prod):
        """'2 frascos fechados + cerca de 94 U no aberto' (produto de pote) ou '122 un'."""
        if prod["controle"] == "unidade":
            return f"{_fmt(round(prod['quantidade_em_estoque'], 1))} {prod['unidade']}"
        te, a_ = prod["tipo_embalagem"], art(prod["tipo_embalagem"])
        partes = []
        n = prod["embalagens_fechadas"]
        if n:
            fech = "fechada" if a_ == "a" else "fechado"
            texto = f"{n} {te}{'s' if n > 1 else ''} {fech}{'s' if n > 1 else ''}"
            dif = self._diferentes(prod)
            if dif:
                from collections import Counter
                texto += " (" + ", ".join(f"{q} de {_fmt(tam)} {prod['unidade']}" for tam, q in Counter(dif).items()) + ")"
            partes.append(texto)
        pote = self.pote_aberto(prod["id"])
        if pote:
            resto = max(pote["capacidade"] - pote["consumo_estimado"], 0)
            partes.append(f"cerca de {_fmt(round(resto, 1))} {prod['unidade']} n{a_} abert{a_}")
        return " + ".join(partes) or "nada"

    def rendimento(self, proc_id):
        """Quantos procedimentos ainda dá para fazer: o insumo mais escasso é o gargalo."""
        linhas = self._todos("SELECT * FROM receita_procedimento WHERE procedimento_id = ?", proc_id)
        return min(int(max(self.estoque_base(self.produto(l["produto_id"])), 0) // l["quantidade"]) for l in linhas)

    def gargalo(self, proc_id):
        """Nome do produto que limita o rendimento do procedimento."""
        linhas = self._todos("SELECT * FROM receita_procedimento WHERE procedimento_id = ?", proc_id)
        pior = min(linhas, key=lambda l: max(self.estoque_base(self.produto(l["produto_id"])), 0) // l["quantidade"])
        return self.produto(pior["produto_id"])["nome"]

    def dias_ate_acabar(self, janela=None):
        """Para cada produto: estoque ÷ consumo médio diário da janela (padrão 90 dias). Menor primeiro.

        É uma média simples: a previsão com ML (sazonalidade, agenda) fica para o módulo de ML.
        """
        janela = int(janela or self.cfg_ou("janela_consumo_dias", 90))
        desde = (self.hoje() - timedelta(days=janela)).isoformat()
        res = []
        for p in self._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1"):
            usado = self._um("SELECT COALESCE(SUM(quantidade), 0) FROM movimentacoes_estoque "
                             "WHERE produto_id = ? AND tipo = 'consumo' AND data >= ?", p["id"], desde)[0]
            est = max(self.estoque_base(p), 0)
            por_dia = usado / janela
            res.append({"produto": p["nome"], "estoque": est, "unidade": p["unidade"],
                        "detalhe": self.descrever_estoque(p), "consumo_mes": por_dia * 30,
                        "dias": round(est / por_dia) if por_dia > 0 else None})
        return sorted(res, key=lambda x: (x["dias"] is None, x["dias"] or 0))

    def produtos_por_preco(self):
        """Produtos do mais caro para o mais barato (custo médio por embalagem)."""
        total = self.valor_parado()
        res = []
        for p in self._todos("SELECT * FROM produtos WHERE COALESCE(ativo, 1) = 1"):
            v = self.estoque_base(p) * p["custo_medio_unit"]
            res.append({"produto": p["nome"], "custo_embalagem": p["custo_medio_unit"] * p["tamanho_embalagem"],
                        "embalagem": f"{p['tipo_embalagem']} de {_fmt(p['tamanho_embalagem'])} {p['unidade']}",
                        "valor_estoque": v, "percentual": v / total if total else 0})
        return sorted(res, key=lambda x: -x["custo_embalagem"])

    # ------------------------------------------------------------------ procedimentos
    def _custo_vendas(self, ini, fim):
        """{venda_id: custo dos produtos usados} no período."""
        f, a = self._filtro_periodo("v.data", ini, fim)
        return {r[0]: r[1] for r in self._todos(
            f"SELECT m.venda_id, SUM(m.valor) FROM movimentacoes_estoque m JOIN vendas v ON v.id = m.venda_id "
            f"WHERE m.tipo = 'consumo' {f} GROUP BY m.venda_id", *a)}

    def _vendas(self, ini, fim):
        f, a = self._filtro_periodo("v.data", ini, fim)
        return self._todos(f"SELECT v.*, p.nome AS procedimento, c.nome AS cliente, "
                           f"COALESCE(ci.valor_por_sessao, 0) AS valor_combo FROM vendas v "
                           f"JOIN procedimentos p ON p.id = v.procedimento_id "
                           f"JOIN clientes c ON c.id = v.cliente_id "
                           f"LEFT JOIN combo_itens ci ON ci.id = v.combo_item_id WHERE 1=1 {f}", *a)

    def lucro_procedimento(self, proc_id, ini=None, fim=None):
        """Receita − custo dos insumos gravado em cada venda (não muda quando o custo médio muda)."""
        f, a = self._filtro_periodo("v.data", ini, fim)
        # sessão de combo: a receita dela é a parte do combo que cabe a cada sessão
        r = self._um(f"SELECT COALESCE(SUM(v.valor + COALESCE(ci.valor_por_sessao, 0)), 0) AS receita, COUNT(*) AS n, "
                     f"COALESCE((SELECT SUM(m.valor) FROM movimentacoes_estoque m JOIN vendas v2 ON v2.id = m.venda_id "
                     f"WHERE m.tipo = 'consumo' AND v2.procedimento_id = ? {f.replace('v.', 'v2.')}), 0) AS custo "
                     f"FROM vendas v LEFT JOIN combo_itens ci ON ci.id = v.combo_item_id "
                     f"WHERE v.procedimento_id = ? {f}", proc_id, *a, proc_id, *a)
        lucro = r["receita"] - r["custo"]
        return {"atendimentos": r["n"], "receita": r["receita"], "custo_insumos": r["custo"], "lucro": lucro,
                "lucro_medio": lucro / r["n"] if r["n"] else 0}

    def ranking(self, ini=None, fim=None):
        res = [{"procedimento": p["nome"], **self.lucro_procedimento(p["id"], ini, fim)}
               for p in self._todos("SELECT * FROM procedimentos")]
        return sorted(res, key=lambda x: x["lucro"], reverse=True)

    def mais_vendidos(self, ini=None, fim=None):
        """Procedimentos por número de atendimentos (retoques gratuitos contam como atendimento)."""
        cont = {}
        for v in self._vendas(ini, fim):
            c = cont.setdefault(v["procedimento"], {"procedimento": v["procedimento"], "atendimentos": 0, "receita": 0})
            c["atendimentos"] += 1
            c["receita"] += v["valor"] + v["valor_combo"]
        return sorted(cont.values(), key=lambda x: (-x["atendimentos"], -x["receita"]))

    def custo_por_procedimento(self, ini=None, fim=None):
        """Custo médio de produtos por atendimento PAGO (retoque gratuito usa menos produto e distorceria)."""
        custos, g = self._custo_vendas(ini, fim), {}
        for v in self._vendas(ini, fim):
            if v["valor"] <= 0 and not v["combo_item_id"]:      # retoque gratuito fica de fora; sessão de combo não
                continue
            x = g.setdefault(v["procedimento"], {"procedimento": v["procedimento"], "atendimentos_pagos": 0, "custo": 0})
            x["atendimentos_pagos"] += 1
            x["custo"] += custos.get(v["id"], 0)
        for x in g.values():
            x["custo_medio"] = x["custo"] / x["atendimentos_pagos"]
        return sorted(g.values(), key=lambda x: -x["custo_medio"])

    def preco_por_procedimento(self, ini=None, fim=None):
        """Preço de tabela e preço cobrado de verdade (média, mínimo e máximo das vendas pagas)."""
        cobrados = {}
        for v in self._vendas(ini, fim):
            if v["valor"] > 0:
                cobrados.setdefault(v["procedimento_id"], []).append(v["valor"])
        res = []
        for p in self._todos("SELECT * FROM procedimentos"):
            vs = cobrados.get(p["id"], [])
            if not vs and not (p["ativo"] if "ativo" in p.keys() else 1):
                continue                                  # arquivado: só aparece se foi feito no período
            res.append({"procedimento": p["nome"], "preco_tabela": p["preco_padrao"],
                        "preco_medio": sum(vs) / len(vs) if vs else None,
                        "minimo": min(vs) if vs else None, "maximo": max(vs) if vs else None, "vendas_pagas": len(vs)})
        return sorted(res, key=lambda x: -x["preco_tabela"])

    def prejuizos(self, ini=None, fim=None):
        """Procedimentos com lucro negativo no período e atendimentos cobrados abaixo do custo dos produtos."""
        procs = [r for r in self.ranking(ini, fim) if r["atendimentos"] and r["lucro"] < 0]
        custos, g = self._custo_vendas(ini, fim), {}
        for v in self._vendas(ini, fim):
            c = custos.get(v["id"], 0)
            if v["combo_item_id"]:               # sessão de combo: já foi paga no combo, não é prejuízo
                continue
            if v["valor"] < c:
                chave = (v["procedimento"], "gratuito" if v["valor"] == 0 else "abaixo do custo")
                x = g.setdefault(chave, {"procedimento": chave[0], "tipo": chave[1], "vezes": 0, "prejuizo": 0})
                x["vezes"] += 1
                x["prejuizo"] += c - v["valor"]
        return {"procedimentos": procs, "atendimentos": sorted(g.values(), key=lambda x: -x["prejuizo"])}

    def lucro_negocio(self, ini=None, fim=None):
        """Faturamento − consumo − perdas − ajustes − despesas (compras não entram: viram custo ao serem usadas)."""
        custo = lambda tipo: self._soma("movimentacoes_estoque", "valor", ini, fim, f"AND tipo = '{tipo}'")
        fat, desp = self.faturamento(ini, fim), self.despesas(ini, fim)
        partes = {"faturamento": fat, "consumo": custo("consumo"), "perdas": custo("perda"),
                  "ajustes": custo("ajuste"), "despesas": desp, "custo_vendidos": custo("venda")}
        # acerto de estoque feito por contagem/inventário: aparece à parte, para não parecer custo do mês
        partes["correcao_inventario"] = self._soma("movimentacoes_estoque", "valor", ini, fim,
                                                   f"AND tipo = 'ajuste' AND {self.INVENTARIO}")
        # "produtos usados" = o estimado pela receita + a correção dos potes que acabaram
        # (pote que rendeu mais que a receita previa devolve custo; que rendeu menos, cobra a diferença)
        partes["produtos_usados"] = partes["consumo"] + partes["ajustes"] - partes["correcao_inventario"]
        # produto vendido para a cliente levar: o custo dele sai do lucro na hora da venda
        partes["lucro"] = (fat - partes["produtos_usados"] - partes["correcao_inventario"] - partes["custo_vendidos"]
                           - partes["perdas"] - desp)
        return partes

    # ------------------------------------------------------------------ clientes
    def ranking_clientes(self, criterio="valor", ini=None, fim=None, menos=False, tipo=None):
        """Clientes por lucro (receita − produtos), visitas ou valor gasto. Despesas fixas não se dividem.
        tipo: 'servicos' (procedimentos e combos), 'produtos' (o que levaram para casa) ou None (tudo)."""
        custos, g = self._custo_vendas(ini, fim), {}
        for v in (self._vendas(ini, fim) if tipo != "produtos" else []):
            x = g.setdefault(v["cliente_id"], {"cliente": v["cliente"], "atendimentos": 0, "receita": 0,
                                               "custo": 0, "primeira": v["data"], "ultima": v["data"]})
            x["atendimentos"] += 1
            x["receita"] += v["valor"]
            x["custo"] += custos.get(v["id"], 0)
            x["primeira"], x["ultima"] = min(x["primeira"], v["data"]), max(x["ultima"], v["data"])
        fcb, acb = self._filtro_periodo("cb.data", ini, fim)      # combos: entram inteiros na data da compra
        for cb in [] if tipo == "produtos" else self._todos(f"SELECT cb.cliente_id, cb.valor_servicos, cb.data, c.nome FROM combos cb "
                              f"JOIN clientes c ON c.id = cb.cliente_id WHERE 1=1 {fcb}", *acb):
            x = g.setdefault(cb["cliente_id"], {"cliente": cb["nome"], "atendimentos": 0, "receita": 0,
                                                "custo": 0, "primeira": cb["data"], "ultima": cb["data"]})
            x["receita"] += cb["valor_servicos"]
        fe, ae = self._filtro_periodo("e.data", ini, fim)        # devoluções: saem do que a cliente gastou
        for e in self._todos(f"SELECT e.cliente_id, e.valor, e.origem, e.data, c.nome FROM estornos e "
                             f"JOIN clientes c ON c.id = e.cliente_id WHERE 1=1 {fe}", *ae):
            eh_produto = e["origem"] == "vendas_produtos"
            if (tipo == "produtos" and not eh_produto) or (tipo == "servicos" and eh_produto):
                continue
            x = g.setdefault(e["cliente_id"], {"cliente": e["nome"], "atendimentos": 0, "receita": 0,
                                               "custo": 0, "primeira": e["data"], "ultima": e["data"]})
            x["receita"] -= e["valor"]
        fp, ap = self._filtro_periodo("vp.data", ini, fim)       # produtos que ela levou para casa
        for vp in [] if tipo == "servicos" else self._todos(
                f"SELECT vp.*, c.nome FROM vendas_produtos vp JOIN clientes c ON c.id = vp.cliente_id WHERE 1=1 {fp}", *ap):
            x = g.setdefault(vp["cliente_id"], {"cliente": vp["nome"], "atendimentos": 0, "receita": 0,
                                                "custo": 0, "primeira": vp["data"], "ultima": vp["data"]})
            x["receita"] += vp["valor"]
            x["custo"] += vp["custo"]
        for x in g.values():
            x["lucro"] = x["receita"] - x["custo"]
        chave = {"lucro": "lucro", "visitas": "atendimentos", "valor": "receita"}[criterio]
        return sorted(g.values(), key=lambda x: (x[chave] if menos else -x[chave], x["cliente"]))

    def clientes_inativos(self, dias=60):
        """Clientes sem vir há mais de `dias`, com o ritmo típico de cada uma (mediana dos intervalos).

        'atraso' = dias sem vir ÷ intervalo típico: 1 = no ritmo; 3 = três vezes mais tempo que o normal.
        A regra fixa de dias trata todas igual; o modelo de ML de retorno usa o ritmo de cada uma.
        """
        datas = {}
        for v in self._todos("SELECT c.nome, v.data FROM vendas v JOIN clientes c ON c.id = v.cliente_id "
                             "ORDER BY v.data"):
            datas.setdefault(v["nome"], []).append(date.fromisoformat(v["data"]))
        res = []
        for nome, ds in datas.items():
            sem_vir = (self.hoje() - ds[-1]).days
            if sem_vir <= dias:
                continue
            intervalos = sorted((b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 0)
            tipico = None
            if intervalos:
                meio = len(intervalos) // 2
                tipico = intervalos[meio] if len(intervalos) % 2 else (intervalos[meio - 1] + intervalos[meio]) / 2
            res.append({"cliente": nome, "dias_sem_vir": sem_vir, "ultima": ds[-1].isoformat(), "visitas": len(ds),
                        "intervalo_tipico": tipico, "atraso": sem_vir / tipico if tipico else None})
        return sorted(res, key=lambda x: -x["dias_sem_vir"])

    # ------------------------------------------------------------------ histórico das embalagens
    def historico_embalagens(self, produto_id=None, incluir_abertas=False):
        """Quanto durou cada embalagem (frasco, pote, caixa, pacote): um registro por embalagem.

        Guarda o que um modelo de previsão vai precisar no futuro: quando abriu e acabou, quantos
        atendimentos de cada procedimento ela atendeu e quanto a receita estimava ter gasto.
          rendimento = tamanho ÷ estimado pela receita (1 = igual à receita; 1,2 = rendeu 20% a mais)
        Embalagens que já estavam abertas antes do sistema ficam de fora (o começo delas não é conhecido).
        """
        linhas = self._todos("SELECT pt.*, p.nome, p.unidade, p.tipo_embalagem FROM potes pt "
                             "JOIN produtos p ON p.id = pt.produto_id ORDER BY pt.data_abertura, pt.id")
        antes_do_sistema = {r[0] for r in self._todos("SELECT pote_id FROM movimentacoes_estoque "
                                                      "WHERE tipo = 'saldo_inicial' AND pote_id IS NOT NULL")}
        res = []
        for pt in linhas:
            if produto_id and pt["produto_id"] != produto_id:
                continue
            if pt["id"] in antes_do_sistema or (pt["status"] == "aberto" and not incluir_abertas):
                continue
            if pt["status"] == "finalizado" and pt["motivo_fim"] != "uso":
                continue
            if self._um(f"SELECT 1 FROM movimentacoes_estoque WHERE pote_id = ? AND tipo = 'ajuste' AND {self.INVENTARIO}",
                        pt["id"]):
                continue
            por_proc = {r["nome"]: r["n"] for r in self._todos(
                "SELECT pr.nome, COUNT(DISTINCT m.venda_id) AS n FROM movimentacoes_estoque m "
                "JOIN vendas v ON v.id = m.venda_id JOIN procedimentos pr ON pr.id = v.procedimento_id "
                "WHERE m.pote_id = ? AND m.tipo = 'consumo' GROUP BY pr.nome ORDER BY n DESC", pt["id"])}
            fim = pt["data_fim"]
            dias = (date.fromisoformat(fim) - date.fromisoformat(pt["data_abertura"])).days if fim else None
            res.append({"produto": pt["nome"], "embalagem": f"{pt['tipo_embalagem']} de {_fmt(pt['capacidade'])} {pt['unidade']}",
                        "aberta_em": pt["data_abertura"], "acabou_em": fim, "dias": dias,
                        "atendimentos": sum(por_proc.values()), "por_procedimento": por_proc,
                        "estimado_pela_receita": pt["consumo_estimado"], "tamanho": pt["capacidade"],
                        "rendimento": pt["fator_rendimento"], "status": pt["status"]})
        return res

    # ------------------------------------------------------------------ conferência
    def conferir_estoque(self):
        """Para cada produto: saldo inicial + compras − consumo − perdas − ajustes deve bater com o estoque.

        Retorna a lista de divergências (vazia = tudo certo). Divergência costuma indicar uso sem estoque
        registrado (compra esquecida) ou bug no motor.
        """
        divergencias = []
        for p in self._todos("SELECT * FROM produtos"):
            r = self._um("SELECT COALESCE(SUM(CASE WHEN tipo IN ('saldo_inicial', 'compra') THEN quantidade "
                         "ELSE -quantidade END), 0) FROM movimentacoes_estoque WHERE produto_id = ?", p["id"])[0]
            atual = self.estoque_base(p, limitar=False)
            if abs(r - atual) > 1e-6:
                divergencias.append({"produto": p["nome"], "pelas_movimentacoes": r, "estoque_atual": atual})
        return divergencias


# ---------------------------------------------------------------
# Demonstração (só consultas, não altera o banco)
# ---------------------------------------------------------------

if __name__ == "__main__":
    from banco.codigo.banco_de_dados import CAMINHO_DEMO, conectar

    motor = Motor(conectar(CAMINHO_DEMO))   # banco de demonstração
    mes_passado = {"periodo_texto": "mes passado"}
    fat = motor.consultar({"intent": "consulta_financeiro", "metrica": "faturamento", **mes_passado})
    saldo = motor.consultar({"intent": "consulta_financeiro", "metrica": "saldo", **mes_passado})
    print(f"=== Mês passado ({fat['premissas'][-1].replace('período: ', '')}) ===")
    print("Faturamento:", brl(fat["resultado"]))
    print("Saldo:      ", brl(saldo["resultado"]))

    print("\n=== Lucratividade (todo o histórico) ===")
    for item in motor.ranking():
        print(f"{item['procedimento']:<18} {item['atendimentos']:>3} atendimentos   lucro {brl(item['lucro']):>14}")

    print("\n=== Estoque ===")
    print("Valor total parado:", brl(motor.valor_parado()))
    for proc in motor._todos("SELECT id, nome FROM procedimentos"):
        print(f"{proc['nome']:<18} dá para fazer {motor.rendimento(proc['id']):>3}")
    print("\nConferência de estoque:", "ok" if not motor.conferir_estoque() else motor.conferir_estoque())
