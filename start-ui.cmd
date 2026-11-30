@echo off
cd /d "%~dp0"
set "PY=D:\Scoop\apps\python\current\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" bmx.py serve -p 18765 --open
if errorlevel 1 pause
