@echo off
call .venv\Scripts\activate
python -m jee_pyq.main %*
pause
