@echo off
echo ==============================================
echo Omni-Scraper Autonomous Ingestion
echo ==============================================
echo.
echo Make sure Chrome is closed! Starting in 5 seconds...
timeout /t 5 /nobreak >nul

cd /d "%~dp0"
node index.js

echo.
echo ==============================================
echo Ingestion Complete.
echo ==============================================
pause
