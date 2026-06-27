@echo off
chcp 65001 > nul
echo [MedPrice] Starting server...
cd /d "%~dp0"
py seed.py
py -m uvicorn main:app --reload --port 8000
