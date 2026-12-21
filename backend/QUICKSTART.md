# FogRelay backend

Extract into a separate directory. This is a standalone snapshot assembled from the available Flask test copy, engine, data and monitoring modules. Compare it with your latest app.py before merging. Keep your existing database and credentials outside this folder. The bundled railway data is for local testing. Verify redistribution rights before publishing.

## Local preview

Use Python 3.12 in PowerShell inside backend. Use a clean terminal without AWS settings for local testing.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe app.py
```

In another PowerShell window inside backend run

```powershell
$r = Invoke-RestMethod -Method Post -Uri http://localhost:5000/api/replay/preview -ContentType application/json -Body (Get-Content .\example.json -Raw)
$r.results | Format-Table stage,risk_status,expected_margin,transfer_minutes,alert_decision
$r.results[1].alternatives | Select-Object -First 1
```

The preview uses the existing assessment request under journey and a separate observations list. It never saves a journey or publishes alerts. Each minute is an offset from three hours before scheduled incoming arrival. Use 1–60 observations in increasing order from 0 through 180. Incoming and outgoing delays are in minutes. Omit a leg to age its previous reading, use null to clear it, or send a number for a new reading. Explicit updates go in observations, since the monitor ignores delay overrides in the journey. A complete transfer object replaces the prior preferences until the next change.

A repeated status suppresses notification. A new warning, lost evidence or recovery can trigger an alert. This is a simulated scenario, not a live feed or a new evaluation benchmark.

## Optional cloud test

Use an isolated test table and topic. Configure FOGRELAY_DYNAMODB_TABLE, AWS_REGION and optionally FOGRELAY_SNS_TOPIC_ARN before launching Flask. Deploy the included monitor_engine.py to Lambda with handler monitor_engine.lambda_handler before starting custom runs. Use the same table, region and topic. Older workers only handle the four-stage demo. Finish active runs before replacing a worker.

Save the same journey in DynamoDB and POST only the observations object to /api/journeys/{journey_id}/monitor/start. An empty request keeps the original demo. Each due invocation advances one observation regardless of the replay time gap. GET /api/journeys/{journey_id}/monitor returns progress. POST to the same path with /stop appended to end the run. An enabled schedule can send real SNS messages. The automated tests use Moto and do not verify EventBridge or actual email delivery.

Run Flask locally only. This prototype has shared journey storage and a shared SNS topic. Add authentication and per-user delivery before opening it to multiple passengers.
