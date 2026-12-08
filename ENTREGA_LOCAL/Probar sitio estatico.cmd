@echo off
cd /d "%~dp0"
echo Abri http://127.0.0.1:8080 en el navegador.
python -m http.server 8080 --bind 127.0.0.1 --directory GITHUB_PAGES
pause
