@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Engenheiro de Setup LMU - Instalacao

echo.
echo ==================================================
echo   Engenheiro de Setup LMU - instalacao
echo ==================================================
echo.

rem ---- 1. achar o Python (3.10 ou mais novo) ----
call :find_python
if not defined PY (
    echo Python nao encontrado. Tentando instalar com o winget...
    where winget >nul 2>nul
    if errorlevel 1 goto :no_python
    winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
    call :find_python
)
if not defined PY goto :no_python

echo Python encontrado:
%PY% --version

%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 goto :no_tk

rem ---- 2. ambiente isolado (.venv) ----
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
    if errorlevel 1 (
        echo O ambiente antigo nao funciona mais ^(a pasta foi movida?^). Recriando...
        rmdir /s /q ".venv"
    )
)
if not exist ".venv\Scripts\python.exe" (
    echo Criando o ambiente do app...
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
)

rem ---- 3. dependencias ----
echo Instalando as dependencias ^(precisa de internet, pode demorar um pouco^)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo Instalando os pacotes da voz da Clair ^(opcional^)...
".venv\Scripts\python.exe" -m pip install -r requirements-voz.txt
if errorlevel 1 echo Nao consegui instalar os pacotes de voz. O app funciona sem eles; so a voz da Clair fica indisponivel.

rem ---- 4. conferir ----
echo Conferindo o app...
".venv\Scripts\python.exe" -c "import customtkinter, lmu_engineer.gui.app"
if errorlevel 1 goto :fail

rem ---- 5. atalho na area de trabalho ----
echo Criando o atalho na area de trabalho...
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\criar_atalho.ps1" -Root "%~dp0."
if errorlevel 1 echo Nao consegui criar o atalho. Use o ABRIR.bat para abrir o app.

echo.
echo ==================================================
echo   Pronto! Abrindo o app...
echo   Na primeira vez, clique na engrenagem (canto superior direito) e
echo   informe a pasta de setups do LMU.
echo ==================================================
start "" ".venv\Scripts\pythonw.exe" "engenheiro_setup.pyw"
echo.
pause
exit /b 0

:no_python
echo.
echo Nao consegui encontrar nem instalar o Python automaticamente.
echo Instale pelo site https://www.python.org/downloads/ e MARQUE a opcao
echo "Add python.exe to PATH" na primeira tela. Depois rode este arquivo de novo.
echo.
pause
exit /b 1

:no_tk
echo.
echo Este Python nao tem o Tkinter, que o app precisa para abrir a janela.
echo Reinstale o Python pelo site https://www.python.org/downloads/ e deixe
echo marcada a opcao "tcl/tk and IDLE". Depois rode este arquivo de novo.
echo.
pause
exit /b 1

:fail
echo.
echo A instalacao falhou. Leia as mensagens acima e, se precisar, me mande um print.
echo.
pause
exit /b 1

:find_python
set "PY="
for %%C in ("py -3" "python") do (
    if not defined PY (
        %%~C -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
        if not errorlevel 1 set "PY=%%~C"
    )
)
if not defined PY (
    for %%D in ("%LocalAppData%\Programs\Python\Python313\python.exe" "%LocalAppData%\Programs\Python\Python312\python.exe" "%LocalAppData%\Programs\Python\Python311\python.exe" "%LocalAppData%\Programs\Python\Python310\python.exe") do (
        if not defined PY if exist %%D set PY=%%D
    )
)
exit /b 0
