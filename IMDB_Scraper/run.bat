@echo off
cd /d "%~dp0"
"P:\AI\VideCoding\.venv\Scripts\python.exe" imdb_downloader.py
if errorlevel 1 pause
