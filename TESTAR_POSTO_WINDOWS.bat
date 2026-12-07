@echo off
chcp 65001 >nul
title Testar um posto da APAC
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Rode primeiro o ATUALIZAR_DADOS_WINDOWS.bat uma vez.
  pause
  exit /b 1
)
set /p COD=Digite o codigo do posto (ex.: 139) e tecle Enter: 
".venv\Scripts\python.exe" coletar_dados.py --diagnostico --postos %COD%
echo.
echo Envie para o suporte a pasta dados\diagnostico (ou um print desta janela).
start "" "%~dp0dados\diagnostico"
pause
