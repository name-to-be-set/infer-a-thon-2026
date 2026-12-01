@echo off
echo ============================================
echo  WhatsApp Order Desk — First Time Setup
echo ============================================
cd /d %~dp0

echo [1/3] Installing Python dependencies...
pip install -r requirements.txt

echo [2/3] Creating .env file (edit it to add your SIE_API_KEY)...
if not exist .env (
    copy .env.example .env
    echo .env file created. Add your SIE_API_KEY to .env
) else (
    echo .env already exists, skipping.
)

echo [3/3] Setup complete!
echo.
echo Next steps:
echo   1. Edit .env and add your SIE_API_KEY (get it from console.superlinked.com)
echo   2. Run start_backend.bat in one terminal
echo   3. Run start_frontend.bat in another terminal
echo   4. Open http://localhost:8501 in your browser
echo.
pause
