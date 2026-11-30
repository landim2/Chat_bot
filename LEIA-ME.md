# Gestão do Estúdio — como instalar e rodar

## Em um computador novo (Windows)
1. Instale o **Python 3.11 ou mais novo**: https://www.python.org/downloads/ (marque **"Add Python to PATH"**).
2. Descompacte o `Chat_bot.zip` numa pasta **fora do OneDrive** (ex.: `C:\Projetos\Chat_bot`).
3. Dê dois cliques em **`instalar.bat`** (só na primeira vez; leva alguns minutos).
4. Abra o arquivo **`.env`** (criado pelo instalador) e troque `sua_chave_aqui` pela chave da OpenAI.
5. Dê dois cliques em **`abrir_sistema.bat`**. O sistema abre no navegador.

Leve também, se quiser: a sua **logo** (salve na pasta `logo`) e o **banco real** (`banco\arquivos\estetica.db`), se ele tiver dados.

## Pelo terminal (qualquer sistema)
```
python -m venv .venv
.venv\Scripts\activate          (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
python -m streamlit run app.py
```

## Testes
- **Teste 1 — motor de regras** (grátis, segundos): `python -m testes.teste_motor`
- **Teste 2 — perguntas e respostas** (usa a IA): `python -m testes.teste_perguntas` (ou `--sem-ia`)
O histórico dos testes está em `testes/registro_dos_testes.md`.

## Pastas
- `app.py` — a tela (Streamlit)
- `aplicativo/` — motor de regras, interpretação pela IA, prompts e cores
- `banco/` — banco de dados (demonstração e real) e geradores de dados fictícios
- `testes/` — os dois testes
- `logo/` — a logo do chatbot (qualquer imagem)
- `limpar_pasta.py` — remove sobras de versões antigas
