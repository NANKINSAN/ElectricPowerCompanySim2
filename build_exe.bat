@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo  Power Grid Simulator v2.0 - EXE Builder
echo ==========================================

call conda activate GameEmv 2>nul
if errorlevel 1 (
    conda run -n GameEmv python build_exe.py
) else (
    python build_exe.py
)

if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. Check the messages above.
    pause
    exit /b 1
)

echo.
echo Build complete: dist\PowerGridSim\PowerGridSim.exe
pause
