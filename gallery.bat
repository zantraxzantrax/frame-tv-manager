@echo off
REM Starts the Frame TV gallery web app, then opens it in your browser.
start "" http://127.0.0.1:5000
"%~dp0venv\Scripts\python.exe" "%~dp0gallery.py"
