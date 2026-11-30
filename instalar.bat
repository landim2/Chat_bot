@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Instalando o sistema (so precisa fazer uma vez) ===
where py >nul 2>nul && (set PY=py) || (set PY=python)
%PY% --version >nul 2>nul || (echo Python nao encontrado. Instale em https://www.python.org/downloads/ marcando "Add Python to PATH". & pause & exit /b 1)
if not exist ".venv" %PY% -m venv .venv
".venv\Scripts\python" -m pip install --upgrade pip
".venv\Scripts\python" -m pip install -r requirements.txt || (echo Erro ao instalar as bibliotecas. & pause & exit /b 1)
if not exist ".env" (copy ".env.exemplo" ".env" >nul & echo. & echo ATENCAO: abra o arquivo .env e coloque a sua chave da OpenAI.)
echo.
echo === Conferindo se esta tudo certo ===
".venv\Scripts\python" -m testes.teste_motor --so-contas | findstr /C:"PARTE 1"
echo.
echo Pronto! Para abrir o sistema, de dois cliques em abrir_sistema.bat
pause
