@echo off
:: Runs Document Update Placeholder from source using the shared .venv (no console window).
cd /d "%~dp0"
start "" "P:\AI\VideCoding\.venv\Scripts\pythonw.exe" main.py
