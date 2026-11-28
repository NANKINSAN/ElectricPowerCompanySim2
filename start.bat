@echo off
setlocal
cd /d "%~dp0"

call conda activate GameEmv 2>nul
if errorlevel 1 (
    conda run -n GameEmv python main.py
) else (
    python main.py
)
