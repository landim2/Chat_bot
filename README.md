# Gestão inteligente para pequenos estúdios de estética

Projeto da disciplina **Aprendizagem de Máquina III (EPOP19 — UNIFEI)**.

Um sistema de gestão para estúdios e clínicas pequenas, em que a dona registra e consulta tudo **conversando**
(texto ou voz), em vez de preencher planilhas:

> "Fiz limpeza de pele na Maria por 180 no pix" → o sistema registra o atendimento, dá baixa nos produtos usados e calcula o lucro.
> "Quanto lucrei em outubro?" · "Quem não volta há mais de 60 dias?" · "O que está acabando?"

## Como funciona

```
Mensagem (texto/voz) → LLM (gpt-4o-mini) interpreta → JSON validado → motor de regras (Python) → SQLite → resposta
```

- A **IA só interpreta** a frase. Todas as contas são feitas pelo **motor de regras**, de forma determinística —
  a IA nunca inventa um número.
- Antes de gravar, o sistema mostra o que entendeu e pede confirmação.

## Funcionalidades
- **Registrar:** atendimentos, vendas de produto, pacotes, pagamentos (pix, débito, crédito parcelado, taxas da maquininha),
  compras, despesas, perdas, contagem de estoque e agenda.
- **Consultar:** faturamento, lucro com custo real dos produtos, caixa, parcelas a receber/pagar, procedimentos mais lucrativos,
  clientes sumidas, ranking de faltas, estoque acabando, simulações ("e se eu subir o preço?") e metas.
- **Telas:** Chat, Agenda, Painel com gráficos, Estoque, Cadastro e Configuração (perfil e 5 temas de cor acessíveis).

## Testes
| Teste | Resultado |
|---|---|
| Teste 1 — motor de regras (contas conferidas por SQL independente) | 153/153 contas · 241 testes de regras e telas |
| Teste 2 — 221 perguntas escritas por outra IA | 87,0% (85,6% sem as parecidas com os exemplos do prompt) |

## Rodar no computador
```
python -m venv .venv
.venv\Scripts\activate            (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
python -m streamlit run app.py
```
A chave da OpenAI vai num arquivo `.env` (veja `.env.exemplo`) — ele **não** é enviado ao GitHub.
Detalhes em `LEIA-ME.md`.

## Pastas
- `app.py` — interface (Streamlit)
- `aplicativo/` — motor de regras, interpretação pela IA, prompts e temas
- `banco/` — banco de demonstração e geradores de dados fictícios
- `testes/` — os dois testes
