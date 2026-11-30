@echo off
chcp 65001 >nul
title Atualizar dados da APAC para o site
cd /d "%~dp0"

REM Procura um Python de verdade (ignora o atalho da Microsoft Store)
set "PYEXE="
for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%P"
if defined PYEXE if not exist "%PYEXE%" set "PYEXE="
if not defined PYEXE for /f "delims=" %%P in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%P"
if defined PYEXE if not exist "%PYEXE%" set "PYEXE="
if not defined PYEXE (
  echo Python nao encontrado. Instale em https://www.python.org/downloads/ marcando: Add python.exe to PATH
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Preparando o ambiente ^(so na primeira vez^)...
  "%PYEXE%" -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements-coleta.txt
  if errorlevel 1 (
    echo Falha ao instalar as bibliotecas. Verifique a internet e rode de novo.
    rmdir /s /q .venv
    pause
    exit /b 1
  )
)

echo.
echo Baixando o historico de chuva de todos os postos da APAC...
echo (na primeira vez demora bastante; depois so busca o que falta)
echo.
".venv\Scripts\python.exe" coletar_dados.py
echo.
if not exist "dados\chuva_mensal.csv.gz" (
  echo ============================================================
  echo  A coleta NAO gerou os arquivos de dados.
  echo  Veja as mensagens acima ou o arquivo dados\coleta_log.txt
  echo  e mande um print para o suporte.
  echo ============================================================
  start "" "%~dp0dados"
  pause
  exit /b 1
)
echo ============================================================
echo  Pronto! Agora envie para o GitHub os 3 arquivos da pasta "dados":
echo     postos.csv   chuva_mensal.csv.gz   atualizado.txt
echo  (no site do GitHub: pasta dados - Add file - Upload files)
echo  O site se atualiza sozinho em 1-2 minutos.
echo ============================================================
start "" "%~dp0dados"
pause
