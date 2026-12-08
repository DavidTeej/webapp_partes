@echo off
cd /d "%~dp0"
python webapp_partes\exportar_datos.py --salida GITHUB_PAGES
pause
