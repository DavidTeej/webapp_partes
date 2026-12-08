@echo off
cd /d "%~dp0"
python visor\visor_partes.py --abrir
if errorlevel 1 pause
