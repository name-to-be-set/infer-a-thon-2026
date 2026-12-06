@echo off
echo Starting WhatsApp Order Desk Dashboard...
cd /d %~dp0
python -m streamlit run frontend/streamlit_app.py --server.port 8501
pause
