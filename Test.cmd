@echo off
cd /d "%~dp0"
echo Paikallinen GPU-testi luo kaksi WAV-tiedostoa. Tuloksia ei laheteta palvelimelle.
.venv\Scripts\python.exe check_gpu.py
pause
