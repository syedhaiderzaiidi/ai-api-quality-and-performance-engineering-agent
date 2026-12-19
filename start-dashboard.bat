@echo off
title AI API Quality & Performance Engineering Agent Launcher
set ROOT=%~dp0

echo Starting Logistics Benchmark API (port 8200)...
start "Logistics Benchmark API (8200)" cmd /k "cd /d "%ROOT%" && .venv\Scripts\uvicorn.exe benchmark_api.app:app --host 127.0.0.1 --port 8200"

echo Starting FastAPI Control Plane (port 8100)...
start "Control Plane API (8100)" cmd /k "cd /d "%ROOT%" && .venv\Scripts\uvicorn.exe api_qa_agent.server.app:app --host 127.0.0.1 --port 8100"

echo Starting Next.js Enterprise Dashboard (port 3050)...
start "Enterprise Dashboard (3050)" cmd /k "cd /d "%ROOT%dashboard" && npm.cmd run start"

echo.
echo All services launched! Open http://localhost:3050 in your browser.
