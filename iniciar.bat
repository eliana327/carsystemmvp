@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py
where %PY% >nul 2>nul || (echo Python no esta instalado o no esta en el PATH. Instalalo desde python.org marcando Add Python to PATH. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
call .venv\Scripts\activate
python -m pip install -q -r requirements.txt || (echo Fallo la instalacion de dependencias. & pause & exit /b 1)
echo.
echo Servidor listo. Abre http://localhost:8000 y deja esta ventana abierta.
python -m uvicorn app.main:app --port 8000
pause
