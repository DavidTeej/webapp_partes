@echo off
title Visor de partes
python "%~dp0visor_partes.py" --abrir
if errorlevel 1 pause
