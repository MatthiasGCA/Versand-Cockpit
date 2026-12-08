@echo off
rem Nimmt die BCC-Kontrollkopie aus C:\Carrier-Dashboard\rechnungsversand_config.json (Sicherung wird angelegt).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0bcc_entfernen.ps1"
echo.
pause
