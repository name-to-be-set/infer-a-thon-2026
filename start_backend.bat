@echo off
echo Starting WhatsApp Order Desk API...
cd /d %~dp0
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
pause
