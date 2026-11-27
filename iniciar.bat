@echo off
rem Inicia o Visualizador Pericial no Windows.
rem Na primeira vez, cria o ambiente Python em .venv e instala o Flask; depois sobe o site e abre o navegador.
rem Para encerrar, feche esta janela ou pressione Ctrl+C.
setlocal
cd /d "%~dp0"

set "PY=python"
where py >nul 2>&1 && set "PY=py -3"

if not exist ".venv\Scripts\python.exe" (
    echo Criando o ambiente Python em .venv ^(so na primeira vez^)...
    %PY% -m venv .venv || goto erro_python
    echo Instalando o Flask...
    ".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto erro_pip
)

echo.
echo O site abre em http://127.0.0.1:5050/ - para encerrar, feche esta janela ou pressione Ctrl+C.
echo.
start "" /b cmd /c "timeout /t 2 /nobreak >nul & start "" http://127.0.0.1:5050/"
".venv\Scripts\python.exe" app.py
goto fim

:erro_python
echo.
echo Nao encontrei o Python. Instale o Python 3.10 ou mais novo em https://www.python.org/downloads/
echo (marque "Add python.exe to PATH" na instalacao) e abra este arquivo de novo.
pause
goto fim

:erro_pip
echo.
echo Nao consegui instalar o Flask. Confira a conexao com a internet e abra este arquivo de novo.
echo Se o problema continuar, apague a pasta .venv e tente outra vez.
pause

:fim
endlocal
