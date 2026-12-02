#!/bin/sh
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
python -m pip install -q -r requirements.txt
echo 'Abre http://localhost:8000'
python -m uvicorn app.main:app --port 8000
