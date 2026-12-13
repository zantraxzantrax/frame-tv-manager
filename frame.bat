@echo off
REM Launcher: runs frame.py with this folder's venv Python, from anywhere.
"%~dp0venv\Scripts\python.exe" "%~dp0frame.py" %*
