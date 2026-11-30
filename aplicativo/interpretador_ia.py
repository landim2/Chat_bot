"""
interpretador_ia.py - A parte de IA do projeto.

Recebe uma mensagem escrita pela dona, do jeito que ela escreveria no
WhatsApp, e devolve o que ela significa em formato estruturado, pronto
para o motor de regras (regras_e_calculos.py).

Exemplo:
  "hj fiz limpeza na maria 180"
  ->  {"acoes": [{"intent": "registrar_venda", "cliente": "maria",
                  "procedimento": "Limpeza de pele", "valor": 180,
                  "data_texto": "hoje", ...}]}

A IA só ENTENDE a frase. Quem resolve datas, confere nomes, pergunta o
que ficou ambíguo e faz as contas é o motor de regras.

Usa a API da OpenAI (a mesma empresa do ChatGPT, mas cobrada à parte).
A chave fica no arquivo .env, na pasta principal Chat_bot:
    OPENAI_API_KEY=sua_chave_aqui
    IA_MODELO=gpt-4o-mini        (opcional; gpt-4o-mini é o padrão)

Para testar com algumas mensagens de exemplo:
    python -m aplicativo.interpretador_ia

Para ver quais modelos a sua chave pode usar:
    python -m aplicativo.interpretador_ia --modelos
"""

import json
import re
import os
import sys
import time

from dotenv import load_dotenv

from banco.codigo.banco_de_dados import CAMINHO_DEMO, conectar
from aplicativo.prompts import EXEMPLOS, EXEMPLOS_CONFIG, INSTRUCOES, INSTRUCOES_CONFIG

PASTA_PRINCIPAL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _achar_env():
    """O arquivo .env da pasta Chat_bot. Aceita os enganos comuns do Windows: o arquivo salvo como
    '.env.txt' (o Bloco de Notas acrescenta) ou uma PASTA chamada .env com o arquivo dentro."""
    base = os.path.join(PASTA_PRINCIPAL, ".env")
    if os.path.isfile(base):
        return base
    candidatos = [base + ".txt", os.path.join(PASTA_PRINCIPAL, "env"), os.path.join(PASTA_PRINCIPAL, "env.txt")]
    if os.path.isdir(base):
        candidatos += [os.path.join(base, n) for n in sorted(os.listdir(base))]
    return next((c for c in candidatos if os.path.isfile(c)), None)


ARQUIVO_ENV = _achar_env()
if ARQUIVO_ENV:
    load_dotenv(ARQUIVO_ENV, override=True)   # o .env manda: vale mais que uma chave salva no Windows

# Modelo usado (dá para trocar no .env com a linha IA_MODELO=nome_do_modelo)
MODELO = os.getenv("IA_MODELO") or os.getenv("OPENAI_MODELO") or "gpt-4o-mini"

# Os 25 intents e as métricas aceitas em cada consulta
INTENTS = {
    "registrar_venda", "registrar_venda_produto", "registrar_combo", "registrar_compra", "configurar_taxa",
    "alterar_cadastro", "atualizar_estoque", "corrigir_registro", "registrar_antecipacao", "configurar_cartao",
    "registrar_agendamento", "atualizar_agendamento", "consulta_agenda", "registrar_despesa", "registrar_perda",
    "registrar_fim_pote", "registrar_contagem", "consulta_financeiro", "consulta_estoque",
    "consulta_lucratividade", "consulta_clientes", "consulta_simulacao", "explicar",
    "resposta_pendente", "fora_do_escopo",
}
METRICAS = {
    "consulta_financeiro": {"faturamento", "saldo", "gastos", "atendimentos",
                            "saldo_com_estoque", "ticket_medio", "maior_despesa", "perdas", "produtos_usados",
                            "ativo", "vendas_produtos", "a_receber", "a_pagar", "lista_vendas", "lista_compras",
                            "lista_despesas", "lista_perdas", "lista_combos", "taxas", "fluxo_caixa",
                            "resumo_dia", "resumo_semana"},
    "consulta_estoque": {"quantidade", "valor_parado", "rendimento", "acabando", "mais_caro"},
    "consulta_lucratividade": {"resultado", "lucro", "ranking", "mais_vendido", "custo_procedimento",
                               "preco_procedimento", "prejuizo"},
    "consulta_clientes": {"lucro", "visitas", "faltas", "valor", "inativos", "sessoes"},
}

# Todos os campos que uma ação pode ter (os que não se aplicam ficam null)
CAMPOS = ["intent", "cliente", "procedimento", "produto", "quantidade", "unidade", "valor",
          "tipo_valor", "descricao", "motivo", "data_texto", "periodo_texto", "metrica", "ordem", "estoque", "resposta",
          "itens", "parcelas", "forma_pagamento", "tamanho", "compras", "despesas_extras", "termo",
          "tipo_venda", "meta_lucro", "despesas", "taxa", "alteracao", "produto_sai", "por_mes", "restante",
          "alvo", "correcao", "ultimo", "nova_data", "descricao_nova", "mes_a_mes", "grafico", "texto",
          "pagamentos", "maquininha", "dia_fechamento", "dia_vencimento", "tudo", "dia", "hora", "status"]


# ---------------------------------------------------------------
# Montagem do prompt
# ---------------------------------------------------------------

def nomes_cadastrados(conexao=None):
    """Busca no banco os procedimentos e produtos, para a IA conhecer os nomes.
    conexao: o banco em uso (o app passa o dele). Sem ela, usa o banco de
    demonstração (é o que o teste rápido e o avaliador usam)."""
    propria = conexao is None
    if propria:
        conexao = conectar(CAMINHO_DEMO)
    procedimentos = [l["nome"] for l in conexao.execute("SELECT nome FROM procedimentos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")]
    produtos = [f"{l['nome']} ({l['unidade']}, vem em {l['tipo_embalagem']})"
                for l in conexao.execute("SELECT nome, unidade, tipo_embalagem FROM produtos WHERE COALESCE(ativo, 1) = 1 ORDER BY nome")]
    if propria:
        conexao.close()
    return procedimentos, produtos


def _itens(itens):
    """Itens de um combo ou de uma simulação: [{'procedimento'|'produto'|'nome': ..., 'quantidade': n}]."""
    if isinstance(itens, str):
        return itens.strip() or None
    if not isinstance(itens, list):
        return None
    limpos = []
    for it in itens:
        if isinstance(it, str):
            it = {"nome": it}
        if not isinstance(it, dict):
            continue
        item = {k: it[k] for k in ("procedimento", "produto", "nome") if it.get(k)}
        if item:
            item["quantidade"] = _numero(it.get("quantidade")) or 1
            if it.get("unidade"):
                item["unidade"] = it["unidade"]
            if it.get("combo"):
                item["combo"] = True
            limpos.append(item)
    return limpos or None


def _pagamentos(partes):
    """Partes de um pagamento dividido: [{'forma', 'valor' | 'fracao', 'parcelas', 'maquininha'}]."""
    if isinstance(partes, str):
        return partes.strip() or None
    if not isinstance(partes, list):
        return None
    limpas = []
    for p in partes:
        if not isinstance(p, dict) or not p.get("forma"):
            continue
        item = {"forma": str(p["forma"]).strip().lower()}
        for campo in ("valor", "fracao", "parcelas"):
            if _numero(p.get(campo)) is not None:
                item[campo] = _numero(p.get(campo))
        if p.get("maquininha"):
            item["maquininha"] = str(p["maquininha"])
        limpas.append(item)
    return limpas if len(limpas) > 1 else None


def _cliente_especifica(acao):
    """Pergunta sobre UMA cliente citada pelo nome não é ranking de clientes.
    'quanto a Renata já gastou?' -> faturamento da Renata; 'quantas vezes a Camila veio?' -> atendimentos dela.
    (A IA às vezes manda consulta_clientes com o nome; os rankings não filtram por cliente.)"""
    if acao.get("intent") != "consulta_clientes" or not acao.get("cliente"):
        return
    if acao.get("metrica") in ("sessoes", "inativos"):
        return
    metrica = "atendimentos" if acao.get("metrica") == "visitas" else "faturamento"
    acao.update(intent="consulta_financeiro", metrica=metrica, ordem=None, tipo_venda=None)


def _juntar_termos_de_dinheiro(acao):
    """Só três respostas de dinheiro: resultado (detalhado), lucro (o número) e ativo (o que tem).

    'saldo' e 'saldo com estoque' eram caminhos duplicados para os mesmos números e confundiam a
    IA. Se ela ainda mandar um deles, vira o equivalente:
      com período -> lucro do período (saldo = sem estoque; saldo com estoque = com estoque)
      sem período -> ativo (o que o estúdio tem hoje)
    """
    if acao.get("intent") != "consulta_financeiro" or acao.get("metrica") not in ("saldo", "saldo_com_estoque"):
        return
    estoque = acao.get("estoque") or ("com" if acao["metrica"] == "saldo_com_estoque" else "sem")
    if acao.get("periodo_texto"):
        acao.update(intent="consulta_lucratividade", metrica="lucro", estoque=estoque)
    else:
        acao.update(metrica="ativo", estoque=estoque)


def _contexto(texto):
    """O que veio antes da mensagem: uma pergunta do sistema em aberto ('Pergunta pendente')
    ou a última consulta respondida ('Consulta anterior: {...}'), para entender 'e sem estoque?'."""
    return texto if str(texto).startswith("Consulta anterior:") else f"Pergunta pendente: {texto}"


def _exemplos_formatados():
    blocos = []
    for mensagem, contexto, acoes in EXEMPLOS:
        linha = f"{_contexto(contexto)}\n" if contexto else ""
        blocos.append(f"{linha}Mensagem: {mensagem}\nJSON: {json.dumps({'acoes': acoes}, ensure_ascii=False)}")
    return "\n\n".join(blocos)


def montar_mensagens(mensagem, contexto_pendente=None, conexao=None, nome=None):
    """Divide o prompt nos dois papéis do chat (como na Aula 7):
    'system' = instruções, catálogo e exemplos; 'user' = a mensagem da dona."""
    instrucoes, pedido = montar_prompt(mensagem, contexto_pendente, conexao, nome).split("## Mensagem a interpretar\n")
    return [{"role": "system", "content": instrucoes.strip()},
            {"role": "user", "content": pedido.strip()}]


def montar_prompt(mensagem, contexto_pendente=None, conexao=None, nome=None):
    """Junta as instruções e os exemplos (prompts.py), o catálogo do banco e a mensagem."""
    procedimentos, produtos = nomes_cadastrados(conexao)
    pendente = f"{_contexto(contexto_pendente)}\n" if contexto_pendente else ""
    if nome:                     # para a conversa livre chamar a dona pelo nome ("Bom dia, Ana!")
        pendente = f"Nome da dona: {nome}\n" + pendente
    return (
        INSTRUCOES.strip()
        + "\n\n## Procedimentos cadastrados\n" + ", ".join(procedimentos)
        + "\n\n## Produtos cadastrados (unidade, embalagem)\n" + "; ".join(produtos)
        + "\n\n## Exemplos\n" + _exemplos_formatados()
        + "\n\n## Mensagem a interpretar\n" + f"{pendente}Mensagem: {mensagem}\nJSON:"
    )


# ---------------------------------------------------------------
# Chamada à IA
# ---------------------------------------------------------------

class CotaEsgotada(Exception):
    """Os créditos da conta acabaram. Tentar de novo não adianta."""


CotaDiariaEsgotada = CotaEsgotada   # nome antigo, para não quebrar quem já importava


_cliente_openai = None
_aceita_temperatura = True   # alguns modelos (os de "raciocínio") não aceitam temperature


def criar_cliente_openai():
    import openai
    chave = (os.getenv("OPENAI_API_KEY") or "").strip().strip('"').strip("'").strip()
    if not chave or chave == "sua_chave_aqui":
        onde = f"Arquivo lido: {ARQUIVO_ENV}" if ARQUIVO_ENV else f"Não achei o arquivo .env em {PASTA_PRINCIPAL}"
        raise RuntimeError("Chave da OpenAI não encontrada. Coloque no arquivo .env (na pasta Chat_bot, ao lado do "
                           f"app.py) a linha: OPENAI_API_KEY=sk-... ({onde})")
    return openai.OpenAI(api_key=chave)


def explicar_erro(erro):
    """Erro da OpenAI em português, dizendo o que fazer."""
    nome, texto = type(erro).__name__, str(erro)
    if nome == "AuthenticationError" or "invalid_api_key" in texto or "Incorrect API key" in texto:
        return ("a chave foi recusada pela OpenAI (chave errada, incompleta ou apagada). Copie de novo em "
                "platform.openai.com/api-keys e cole no .env, sem aspas e sem espaços.")
    if "insufficient_quota" in texto or "exceeded your current quota" in texto:
        return "a conta da OpenAI está sem créditos. Adicione créditos em platform.openai.com/settings/organization/billing."
    if nome == "RateLimitError":
        return "muitas mensagens seguidas. Espere alguns segundos e tente de novo."
    if nome in ("APIConnectionError", "APITimeoutError"):
        return "sem conexão com a internet (ou a OpenAI não respondeu). Confira a internet e tente de novo."
    if nome == "NotFoundError" or "model_not_found" in texto:
        return f"a chave não tem acesso ao modelo {MODELO}. Troque no .env com a linha IA_MODELO=gpt-4o-mini."
    return texto


def _chamar_openai(mensagens):
    import openai
    global _cliente_openai, _aceita_temperatura
    if _cliente_openai is None:
        _cliente_openai = criar_cliente_openai()
    parametros = {"model": MODELO, "messages": mensagens, "response_format": {"type": "json_object"}}
    if _aceita_temperatura:
        parametros["temperature"] = 0

    tentativas = 5   # servidor ocupado: espera e tenta de novo, até 5 vezes
    for tentativa in range(1, tentativas + 1):
        try:
            return _cliente_openai.chat.completions.create(**parametros).choices[0].message.content
        except openai.BadRequestError as erro:
            if "temperature" in parametros and "temperature" in str(erro):
                _aceita_temperatura = False            # esse modelo não aceita: tenta sem
                parametros.pop("temperature")
                continue
            raise
        except openai.RateLimitError as erro:
            if "insufficient_quota" in str(erro):
                raise CotaEsgotada("Os créditos da conta OpenAI acabaram. "
                                   "Adicione créditos em platform.openai.com (Billing).") from None
            if tentativa == tentativas:
                raise
        except (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError):
            if tentativa == tentativas:
                raise
        espera = 5 * tentativa
        print(f"  (OpenAI ocupada, tentando de novo em {espera}s...)")
        time.sleep(espera)


# ---- Função principal ----

# ---------------------------------------------------------------------
# Voz: o áudio vira texto, e o texto segue o caminho normal (IA -> motor -> confirmação)
# ---------------------------------------------------------------------
MODELO_VOZ = os.getenv("IA_MODELO_VOZ") or "gpt-4o-mini-transcribe"


def transcrever(audio, conexao=None, nome_arquivo="audio.wav"):
    """Transforma a fala da dona em texto (OpenAI). audio: os bytes do arquivo gravado.

    Os nomes dos procedimentos e produtos cadastrados vão como dica para o modelo de
    transcrição, que assim erra menos palavras do estúdio ("dermaplaning", "LHA", "clorexidina").
    Nada é gravado aqui: o texto ainda passa pela IA, pelo motor e pela confirmação.
    """
    global _cliente_openai
    if _cliente_openai is None:
        _cliente_openai = criar_cliente_openai()
    procedimentos, produtos = nomes_cadastrados(conexao)
    dica = ("Mensagem de uma esteticista registrando atendimentos, compras e despesas do estúdio, "
            "com nomes de clientes e valores em reais. Procedimentos: " + ", ".join(procedimentos) +
            ". Produtos: " + ", ".join(p.split(" (")[0] for p in produtos) + ".")
    resposta = _cliente_openai.audio.transcriptions.create(
        model=MODELO_VOZ, file=(nome_arquivo, audio), language="pt", prompt=dica[:800])
    return (getattr(resposta, "text", None) or str(resposta)).strip()


def interpretar_configuracao(texto, tipo):
    """Configuração inicial: transforma a descrição de um produto ou procedimento
    (tipo = 'produto' ou 'procedimento') nos campos do formulário."""
    exemplos = "\n\n".join(f"Descrição: {d}\nJSON: {json.dumps(r, ensure_ascii=False)}"
                            for d, r in EXEMPLOS_CONFIG[tipo])
    mensagens = [{"role": "system", "content": INSTRUCOES_CONFIG[tipo].strip() + "\n\n## Exemplos\n" + exemplos},
                 {"role": "user", "content": f"Descrição: {texto}\nJSON:"}]
    try:
        dados = json.loads(_chamar_openai(mensagens))
    except json.JSONDecodeError:
        return {}
    if not isinstance(dados, dict):
        return {}
    for campo in ("tamanho_embalagem", "preco_embalagem", "embalagens_fechadas", "fracao_aberta",
                  "unidades_avulsas", "preco"):
        if campo in dados:
            dados[campo] = _numero(dados[campo])
    if not isinstance(dados.get("apelidos"), list):
        dados["apelidos"] = []
    return dados


# ---------------------------------------------------------------
# Conversa fora do contexto do estúdio ("bom dia", "o que é margem?", "como cadastro um procedimento?")
# A IA já devolve a resposta curta no campo "texto", na MESMA chamada da interpretação (sem chamada extra).
# ---------------------------------------------------------------

def texto_livre_seguro(texto):
    """A trava da conversa livre: nada de valores, números do estúdio ou orientação técnica de procedimento.
    Se a resposta tiver algo assim, ela é descartada (aparece a mensagem padrão de ajuda)."""
    t = (texto or "").strip()
    if not t or len(t) > 600:
        return False
    if re.search(r"R\$|\d{2,}|\b(faturou|faturamento de|lucrou|vendeu|gastou|seu caixa|seu estoque tem)\b", t, re.I):
        return False
    if re.search(r"\b(unidades de (toxina|botox)|dose|dosagem|aplicar \d|contraindica)", t, re.I):
        return False
    return True


def interpretar(mensagem, contexto_pendente=None, hoje=None, conexao=None, nome=None):
    """Envia a mensagem à OpenAI e devolve {'acoes': [...]}.

    contexto_pendente: a última pergunta do sistema, se houver
    (ex.: "Acabou o frasco de gel?"), para a IA entender um "sim" solto.
    hoje: não é mais usado (quem converte datas agora é o motor de regras);
    continua aqui só para não quebrar quem já chamava interpretar(..., hoje=...).
    conexao: o banco em uso (o app passa o dele: demonstração ou real).
    """
    texto = _chamar_openai(montar_mensagens(mensagem, contexto_pendente, conexao, nome))
    try:
        return validar(json.loads(texto))
    except json.JSONDecodeError:
        return validar(None)   # a IA devolveu algo que não é JSON: vira fora_do_escopo


# ---------------------------------------------------------------
# Validação: confere se a IA devolveu algo utilizável
# ---------------------------------------------------------------

def _numero(valor):
    if valor is None or isinstance(valor, (int, float)):
        return valor
    numero = str(valor).replace("R$", "").strip()
    if "," in numero:  # formato brasileiro: 1.200,50
        numero = numero.replace(".", "").replace(",", ".")
    try:
        return float(numero)
    except ValueError:
        return None


def validar(resultado):
    """Garante o formato certo: intents e métricas válidos, números como número,
    e todos os campos presentes (null quando não se aplica)."""
    # Modelos menores às vezes esquecem o {"acoes": [...]} em volta: aceita também
    if isinstance(resultado, list):
        resultado = {"acoes": resultado}
    elif isinstance(resultado, dict) and "intent" in resultado:
        resultado = {"acoes": [resultado]}
    acoes = resultado.get("acoes") if isinstance(resultado, dict) else None
    if isinstance(acoes, dict):
        acoes = [acoes]
    if not isinstance(acoes, list) or not acoes:
        return {"acoes": [dict.fromkeys(CAMPOS, None) | {"intent": "fora_do_escopo"}]}

    validas = []
    for acao in acoes:
        acao = acao if isinstance(acao, dict) else {}
        limpa = {campo: acao.get(campo) for campo in CAMPOS}
        if limpa["intent"] not in INTENTS:
            limpa = dict.fromkeys(CAMPOS, None) | {"intent": "fora_do_escopo"}
        limpa["valor"] = _numero(limpa["valor"])
        limpa["quantidade"] = _numero(limpa["quantidade"])
        if limpa["tipo_valor"] not in ("unitario", "total"):
            limpa["tipo_valor"] = None
        if limpa["metrica"] not in METRICAS.get(limpa["intent"], set()):
            limpa["metrica"] = None
        if limpa["resposta"] not in ("sim", "nao"):
            limpa["resposta"] = None
        if limpa["ordem"] != "menos":      # "mais" é o padrão: fica null
            limpa["ordem"] = None
        if limpa["estoque"] not in ("com", "sem"):   # lucro/resultado/ativo: com ou sem estoque (null = perguntar)
            limpa["estoque"] = None
        for campo in ("tamanho", "compras", "despesas_extras", "meta_lucro", "despesas", "taxa"):
            limpa[campo] = _numero(limpa[campo])
        p = _numero(limpa["parcelas"])
        limpa["parcelas"] = int(p) if p and p >= 1 else None
        if limpa["forma_pagamento"] is not None:
            limpa["forma_pagamento"] = str(limpa["forma_pagamento"]).strip().lower() or None
            if limpa["forma_pagamento"] == "credito_parcelado" and (limpa["parcelas"] or 0) > 1:
                limpa["forma_pagamento"] = "credito"      # já sabe em quantas vezes: é crédito com parcelas
        limpa["itens"] = _itens(limpa["itens"])
        # texto livre só existe na conversa fora do contexto (e é conferido pela trava antes de aparecer)
        limpa["texto"] = (str(limpa["texto"]).strip()[:600] or None) if limpa["intent"] == "fora_do_escopo" and \
            limpa["texto"] else None
        if limpa["alvo"] not in ("venda", "venda_produto", "combo", "compra", "despesa"):
            limpa["alvo"] = None
        if limpa["correcao"] not in ("editar", "cancelar", "estornar"):
            limpa["correcao"] = None
        if limpa["intent"] == "corrigir_registro" and limpa["alvo"] == "venda" and limpa["produto"] \
                and not limpa["procedimento"]:
            limpa["alvo"] = "venda_produto"          # "cancela a venda do protetor": é venda de produto
        limpa["pagamentos"] = _pagamentos(limpa["pagamentos"])
        for campo in ("dia_fechamento", "dia_vencimento", "dia"):
            limpa[campo] = _numero(limpa[campo])
        for campo in ("por_mes", "restante", "ultimo", "mes_a_mes", "grafico", "tudo"):   # sim/não: só vale se for verdadeiro
            limpa[campo] = True if limpa[campo] in (True, "true", "sim", 1) else None
        if limpa["alteracao"] not in ("preco", "trocar_produto", "quantidade", "adicionar_produto",
                                      "remover_produto", "novo_procedimento"):
            limpa["alteracao"] = None
        tv = (str(limpa["tipo_venda"] or "")).strip().lower()
        limpa["tipo_venda"] = "servicos" if tv.startswith(("serv", "proced")) else "produtos" if tv.startswith("prod") else None
        _juntar_termos_de_dinheiro(limpa)
        _cliente_especifica(limpa)
        validas.append(limpa)
    return {"acoes": validas}


# ---------------------------------------------------------------
# Teste rápido (mensagens inventadas, fora do conjunto de teste)
# ---------------------------------------------------------------

if __name__ == "__main__":
    if "--modelos" in sys.argv:
        for modelo in sorted(m.id for m in criar_cliente_openai().models.list()):
            if modelo.startswith(("gpt", "o")):
                print(modelo)
        sys.exit()

    exemplos = [
        ("hj fiz spa na paula 200 e micro na aline 350", None),
        ("comprei 2 frascos de gel por 116", None),
        ("derma na bruna 150", None),
        ("acabou a argila", None),
        ("quanto faturei semana passada?", None),
        ("ainda nao", "Pelas minhas contas o pote de máscara de argila já deveria ter acabado. Acabou?"),
    ]
    print(f"OpenAI   Modelo: {MODELO}\n")
    for mensagem, contexto in exemplos:
        if contexto:
            print("Pergunta pendente:", contexto)
        print("Mensagem:", mensagem)
        inicio = time.time()
        try:
            for acao in interpretar(mensagem, contexto)["acoes"]:
                print("  ", {k: v for k, v in acao.items() if v is not None})
        except CotaEsgotada as erro:
            print("  PAROU:", erro)
            break
        except Exception as erro:
            print("  ERRO:", erro)
        print(f"  ({time.time() - inicio:.1f} s)")
        print("-" * 60)
