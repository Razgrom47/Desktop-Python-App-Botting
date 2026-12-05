@echo off
REM Build TelegramStudio.exe into dist\  (double-click me, or run in a terminal)
setlocal

echo [1/3] Installing build dependencies...
python -m pip install --quiet --upgrade pip pyinstaller
if errorlevel 1 goto :fail

echo [2/3] Installing runtime dependencies...
python -m pip install --quiet -r requirements.txt
if errorlevel 1 goto :fail

echo [3/3] Building one-file executable (takes a few minutes)...
python -m PyInstaller --noconfirm --clean TelegramStudio.spec
if errorlevel 1 goto :fail

echo.
echo Done. Your app is:  dist\TelegramStudio.exe
echo Move the .exe anywhere you like. It creates its own "data" folder next to
echo itself on first launch - keep the two together.
goto :eof

:fail
echo.
echo Build failed. Scroll up for the error.
exit /b 1
