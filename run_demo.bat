@echo off
setlocal
cd /d "%~dp0"
python -m pip install -q -r requirements.txt
python main.py --demo
