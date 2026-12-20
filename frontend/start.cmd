@echo off
cd /d "%~dp0"
call npm ci || exit /b
call npm run dev -- --open
