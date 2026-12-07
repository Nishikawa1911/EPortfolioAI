#!/usr/bin/env bash
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
[ -f .venv/.installed ] || { .venv/bin/pip install -r requirements.txt && touch .venv/.installed; }
(sleep 3; (xdg-open http://127.0.0.1:8000 || open http://127.0.0.1:8000) >/dev/null 2>&1) &
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
