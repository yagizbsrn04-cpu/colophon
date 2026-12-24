@echo off
chcp 65001 >nul
title Colophon - model testi
cd /d "%~dp0"
docker info >nul 2>nul || (echo Docker Desktop calismiyor. Once Docker Desktop programini acin, sonra bu dosyayi yeniden calistirin. & pause & exit /b 1)
if not exist .env (echo Once BASLAT-TAM.bat dosyasini bir kez calistirin. & pause & exit /b 1)
echo Bu test 5 dil modelini 13 dilde karsilastirir. Yaklasik 3,5 GB indirir ve 1-3 saat surebilir.
echo Bilgisayar acik kalsin. Yarida kesilirse yeniden baslatin, biten modeller tekrar edilmez.
echo.
if not exist model-testi mkdir model-testi
docker compose build models || (echo Hazirlanamadi. Bu pencerenin ekran goruntusunu gonderin. & pause & exit /b 1)
docker compose run --rm --no-deps -v "%cd%\model-testi:/results" models python -m app.embedding.benchmark --out /results --models-dir /data/models
if errorlevel 1 (echo. & echo Test yarida kesildi. Biten modellerin sonuclari model-testi klasorunde. & echo Bu dosyayi yeniden acarsaniz kaldigi modelden devam eder. & pause & exit /b 1)
echo.
echo Bitti. Bu pencerenin ekran goruntusunu ya da model-testi klasorundeki sonuc.txt dosyasini gonderin.
pause
