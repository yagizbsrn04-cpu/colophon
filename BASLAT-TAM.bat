@echo off
chcp 65001 >nul
title Colophon - tam surum
cd /d "%~dp0"
docker info >nul 2>nul || (echo Docker Desktop calismiyor. Once Docker Desktop programini acin, hazir olunca bu dosyayi yeniden calistirin. & pause & exit /b 1)
if exist .env goto start
docker volume inspect platform_db >nul 2>nul && goto wrongfolder
powershell -NoProfile -Command "$l = foreach ($n in 'ADMIN','OWNER','API','WORKER') { $b = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); 'DB_' + $n + '_PASSWORD=' + ([BitConverter]::ToString($b) -replace '-') }; [IO.File]::WriteAllLines((Join-Path (Get-Location) '.env'), $l)"
:start
findstr /b "LLM_KEY=" .env >nul || powershell -NoProfile -Command "$b = New-Object byte[] 24; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); Add-Content -Path .env -Value ('LLM_KEY=' + ([BitConverter]::ToString($b) -replace '-')) -Encoding ascii"
findstr /b "SECRETS_KEY=" .env >nul || powershell -NoProfile -Command "$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); Add-Content -Path .env -Value ('SECRETS_KEY=' + ([BitConverter]::ToString($b) -replace '-')) -Encoding ascii"
docker compose --profile llm stop llm >nul 2>nul
set NATIVE=
nvidia-smi >nul 2>nul && set NATIVE=1
if defined NATIVE (set "LLM_URL=http://host.docker.internal:8020") else (set "COMPOSE_PROFILES=llm")
echo Hazirlaniyor. Ilk acilista birkac GB iner, internet hizina gore uzun surebilir...
docker compose up --build --detach && goto started
if defined NATIVE goto failed
echo Yanit yazan yapay zeka baslatilamadi, site onsuz aciliyor. Bu pencerenin ekran goruntusunu gonderin.
docker compose up --build --detach web worker models && goto waiting
:failed
echo Baslatilamadi. Bu pencerenin ekran goruntusunu gonderin.
pause
exit /b 1
:started
if defined NATIVE start "Colophon - yapay zeka" /min powershell -NoProfile -ExecutionPolicy Bypass -File yapay-zeka.ps1
:waiting
echo Site bekleniyor...
:wait
curl -fs http://localhost:3000/healthz >nul 2>nul || (timeout /t 2 /nobreak >nul & goto wait)
start http://localhost:3000
echo.
echo Site acildi: http://localhost:3000
echo Kapatmak icin bir tusa basin. Verileriniz silinmez.
pause >nul
if defined NATIVE powershell -NoProfile -ExecutionPolicy Bypass -File yapay-zeka.ps1 -Stop
docker compose stop
exit /b 0
:wrongfolder
echo.
echo Bu bilgisayarda onceki kurulumun verileri var, ama bu klasorde .env dosyasi yok.
echo Hesabiniz silinmedi. Yeni dosyalari onceki klasorun UZERINE cikarin ve oradaki BASLAT-TAM.bat dosyasini acin.
pause
exit /b 1
