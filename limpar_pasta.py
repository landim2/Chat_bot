"""
limpar_pasta.py - Tira da pasta do projeto o que sobrou de versões antigas.

Descompactar uma versão nova "por cima" SUBSTITUI os arquivos, mas NÃO APAGA os que deixaram de existir.
Este script compara a pasta com a lista oficial da versão atual e:
  - sem opção:      só MOSTRA o que sobraria (nada é mexido);
  - com --mover:    MOVE as sobras para _lixeira/<data e hora>/ (dá para desfazer: é só mover de volta);
  - caches (__pycache__, .pytest_cache) são apagados com --mover (o Python recria sozinho).

Nunca mexe em: o banco REAL do estúdio (banco/arquivos/estetica.db*), .env (chave da IA), .venv, .git,
as imagens da pasta logo/, o resultado do Teste 2 (testes/resultado_teste_perguntas.xlsx), o registro de uso
(banco/arquivos/log_uso.csv) nem a própria _lixeira.

Uso (na pasta do projeto):
    python limpar_pasta.py            -> mostra a lista
    python limpar_pasta.py --mover    -> move as sobras para _lixeira
"""
import shutil
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

OFICIAIS = {
    ".env.exemplo",
    ".streamlit/config.toml",
    "LEIA-ME.md",
    "abrir_sistema.bat",
    "aplicativo/interpretador_ia.py",
    "aplicativo/prompts.py",
    "aplicativo/regras_e_calculos.py",
    "aplicativo/temas.py",
    "app.py",
    "banco/arquivos/estetica_demo.db",
    "banco/codigo/banco_de_dados.py",
    "banco/codigo/gerar_agenda_ficticia.py",
    "banco/codigo/gerar_dados_ficticios.py",
    "instalar.bat",
    "limpar_pasta.py",
    "logo/LEIA-ME.txt",
    "requirements.txt",
    "testes/perguntas_teste_chatbot_estetica.xlsx",
    "testes/registro_dos_testes.md",
    "testes/test_sistema.py",
    "testes/teste_motor.py",
    "testes/teste_perguntas.py",
}

PROTEGIDOS_PASTAS = {".venv", "venv", ".git", "_lixeira", ".idea", ".vscode"}
CACHES = {"__pycache__", ".pytest_cache"}


def protegido(rel):
    p = rel.as_posix()
    nome = rel.name
    if rel.parts[0] in PROTEGIDOS_PASTAS:
        return True
    if p == ".env" or p.startswith("banco/arquivos/estetica.db") or p == "banco/arquivos/log_uso.csv":
        return True
    if p.startswith("logo/"):                                   # a logo do chatbot (qualquer imagem)
        return True
    if p == "testes/resultado_teste_perguntas.xlsx":              # o resultado do Teste 2
        return True
    return False


def levantar():
    sobras, caches = [], []
    for item in sorted(RAIZ.rglob("*")):
        rel = item.relative_to(RAIZ)
        if any(parte in PROTEGIDOS_PASTAS for parte in rel.parts):
            continue
        if any(parte in CACHES for parte in rel.parts):
            if item.is_dir() and item.name in CACHES:
                caches.append(item)
            continue
        if item.is_file() and rel.as_posix() not in OFICIAIS and not protegido(rel) and item.name != "limpar_pasta.py":
            sobras.append(rel)
    return sobras, caches


def pastas_vazias():
    vazias = []
    for item in sorted(RAIZ.rglob("*"), key=lambda p: -len(p.parts)):
        rel = item.relative_to(RAIZ)
        if item.is_dir() and not any(parte in PROTEGIDOS_PASTAS for parte in rel.parts) and not any(item.iterdir()):
            vazias.append(item)
    return vazias


def main():
    mover = "--mover" in sys.argv
    sobras, caches = levantar()
    faltando = sorted(f for f in OFICIAIS if not (RAIZ / f).exists())
    print(f"Pasta: {RAIZ}\n")
    if sobras:
        print(f"Arquivos que não fazem parte da versão atual ({len(sobras)}):")
        for s in sobras:
            print(f"   {s.as_posix()}")
    else:
        print("Nenhum arquivo sobrando. A pasta já está limpa.")
    if caches:
        print(f"\nCaches do Python (recriados sozinhos): {len(caches)} pasta(s)")
    if faltando:
        print(f"\nATENÇÃO: faltam {len(faltando)} arquivo(s) da versão atual (descompacte o zip de novo):")
        for f in faltando:
            print(f"   {f}")
    if not mover:
        if sobras or caches:
            print("\nNada foi mexido. Para mover as sobras para _lixeira:  python limpar_pasta.py --mover")
        return
    destino = RAIZ / "_lixeira" / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    for s in sobras:
        alvo = destino / s
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(RAIZ / s), str(alvo))
    for c in caches:
        shutil.rmtree(c, ignore_errors=True)
    for v in pastas_vazias():
        v.rmdir()
    if sobras:
        print(f"\n{len(sobras)} arquivo(s) movido(s) para: {destino}")
        print("Confira se o app abre normalmente; depois, se quiser, apague a pasta _lixeira.")
    print("Caches apagados." if caches else "")


if __name__ == "__main__":
    main()
