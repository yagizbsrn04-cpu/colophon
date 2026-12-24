@echo off
chcp 65001 >nul
title Colophon
cd /d "%~dp0frontend"
where npm >nul 2>nul || (echo Node.js bulunamadi. https://nodejs.org adresinden kurun. & pause & exit /b 1)
if not exist node_modules (echo Ilk kurulum, birkac dakika surebilir... & call npm ci || (pause & exit /b 1))
if not exist .next\built-0.12.0 (echo Site hazirlaniyor... & call npm run build && (echo ok>.next\built-0.12.0) || (pause & exit /b 1))
echo.
echo Site aciliyor. Bu pencereyi kapatmayin; kapatinca site de kapanir.
start "" /min cmd /c "timeout /t 4 /nobreak >nul & start http://localhost:3000"
call npm run preview
pause
