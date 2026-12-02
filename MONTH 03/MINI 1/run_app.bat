@echo off
cd /d "%~dp0"
echo [1/3] Checking database migrations...
python manage.py migrate
echo [2/3] Ensuring synthetic demo data is seeded...
python manage.py seed_data
echo [3/3] Starting VolunteerConnect - Live Shift Planner on http://127.0.0.1:8001/
python manage.py runserver 8001
pause
