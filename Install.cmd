@echo off
setlocal
cd /d "%~dp0"
echo Retro Hockey Manager - Aanitalkoot
echo Asennus lataa Python-paketit ja VoxCPM2-mallin. Varaa useita gigatavuja.
echo Edellyttaa Python 3.12 x64 -asennusta ja ajantasaista GPU-ajuria.
choice /c NAGKP /m "N = NVIDIA, A = AMD auto, G = gfx1030, K = kopioi luotettu gfx1030 SDK, P = Peruuta"
if "%errorlevel%"=="1" goto nvidia
if "%errorlevel%"=="2" goto amd
if "%errorlevel%"=="3" goto gfx
if "%errorlevel%"=="4" goto reuse
exit /b
:gfx
set "GPU=gfx1030"
goto install
:reuse
set "GPU=reuse"
goto install
:nvidia
set "GPU=nvidia"
goto install
:amd
set "GPU=amd"
:install
py -3.12 -m venv .venv || goto failed
.venv\Scripts\python.exe install.py %GPU% || goto failed
echo Valmis. Kaynnista Start.cmd
pause
exit /b 0
:failed
echo Asennus epaonnistui.
pause
exit /b 1
