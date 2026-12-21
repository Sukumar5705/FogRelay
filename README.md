# FogRelay

**Don't just track your train. Protect your journey.**

FogRelay helps passengers decide whether they can still catch a connecting train when winter fog disrupts their journey. Enter both trains, the interchange station and how long you need to change platforms. FogRelay estimates how much time you’ll have left, flags uncertain connections and suggests other trains to your destination.

Built for the **Fog Mode** challenge at Winter Hacks 2026, Bharat Builds Tour.

> **Data mode** — This version replays historical railway records and accepts manual delay updates. It does not fetch live train status, confirm seat availability or book tickets.

## Features

- Search by station name or code and select trains serving the station on the chosen date.
- Adjust transfer time for luggage, an unknown platform or assistance needs.
- See a range of possible transfer times and how stale or missing updates affect the assessment.
- Compare alternative trains by connection risk and estimated arrival at your destination.
- Save journeys, update delays and review how the risk changed over time.
- Receive email alerts through Amazon SNS when monitoring detects a relevant risk change.

## How FogRelay assesses a connection

The **transfer margin** is the time left after allowing for the platform change.

```text
Transfer margin = estimated onward departure − estimated incoming arrival − required transfer time
```

If your train arrives at 08:40, your next train leaves at 09:10 and you need 20 minutes to change platforms, you have 10 minutes to spare. If the incoming train arrives 15 minutes later, you’re 5 minutes short.

FogRelay builds separate arrival and departure delay profiles for each train stop. It uses the 10th, 50th and 90th percentiles of historical delays to estimate a typical margin and a range. The lower end combines a late arrival with an early departure. The upper end combines an early arrival with a late departure.

| Status | What it means |
| --- | --- |
| Likely feasible | Even the lower end of the range is above zero. |
| At risk | The range touches or crosses zero. |
| Likely missed | Even the upper end is below zero. |
| Insufficient data | The available history or latest update is too limited for a reliable assessment. |

The range describes uncertainty in minutes. It does not give a probability of catching the train.

## Architecture

The React frontend calls a Python Flask API. The backend uses pandas, NumPy and PyArrow to read historical profiles, assess connections and find alternatives. SQLite supports local use. AWS adds persistent journey storage, background processing and email alerts.

```mermaid
flowchart TD
    UI[React and Vite] --> API[Flask API]
    API --> Engine[Risk and recovery engine]
    Engine --> Data[Historical profiles and schedules]
    API --> Local[SQLite for local use]
    API --> DB[Amazon DynamoDB]
    API --> SNS[Amazon SNS]
    Scheduler[EventBridge Scheduler] -. scheduled invocation .-> Worker[AWS Lambda]
    Worker <--> DB
    Worker --> SNS
    SNS --> Email[Confirmed email subscriber]
```

DynamoDB stores saved journeys, assessments, risk history and monitoring state. Lambda reads active journeys and advances a four-stage disruption replay. SNS delivers email notifications to confirmed subscribers.

**Integration status** — DynamoDB storage, SNS email delivery and Lambda execution were tested. The dashed path shows the intended EventBridge schedule. Automatic invocation still needs end-to-end verification.

## Run locally

The commands below use Windows PowerShell from the repository root. They assume the Flask app is in `backend/` and the React app is in `frontend/`. Adjust the folder names if your checkout differs.

### 1. Prepare the data

Use Python 3.12, Node.js 24 and npm. Place the processed data exports in the backend’s `data` directory before starting Flask.

```text
backend/
├── app.py
├── engine.py
├── monitor_api.py
├── monitor_engine.py
├── requirements.txt
└── data/
    ├── arrival_profiles.parquet
    ├── departure_profiles.parquet
    ├── replay_schedule.parquet
    ├── train_routes.parquet
    ├── stations.csv
    └── evaluation_metrics.json
```

If the CSV or Parquet files are missing from your checkout, obtain the processed exports from the project maintainer or regenerate them from the data preparation notebook. Installing the Python packages alone will not create these files.

### 2. Start the backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install "boto3[crt]"
.\.venv\Scripts\python.exe app.py
```

Open [API capabilities](http://localhost:5000/api/capabilities) to check the storage mode and enabled features. With the AWS settings unset, the app uses SQLite.

### 3. Start the frontend

Open a second terminal at the repository root.

```powershell
cd frontend
npm ci
npm run dev
```

Open [FogRelay](http://localhost:5173). Vite forwards local API requests to Flask on port 5000. Run `npm run build` to create the production frontend in `frontend/dist/`. The deployed frontend also needs a running Flask API accessible through `/api`.

### 4. Try a connection

Select **16 December 2026**, change at **Kanpur Central (CNB)** and travel onward to **New Delhi (NDLS)**. Choose incoming train **15206**, onward train **12419** and a **20-minute** transfer with no extra allowances.

Assess the journey, then simulate a 100-minute incoming delay and reassess. Compare the risk status and suggested alternatives. Save the journey to review its history.

## Optional AWS setup

Use the same region for all services. The example uses Mumbai (`ap-south-1`).

1. Create a DynamoDB table named `FogRelayJourneys` with a string partition key named `journey_id` and no sort key.
2. Create a standard SNS topic named `FogRelayAlerts`. Subscribe a test email address and confirm the subscription from your inbox.
3. Configure a local AWS profile named `fogrelay` with permissions scoped to the table and topic. Use a dedicated IAM identity. Keep credentials out of the repository and frontend.
4. Stop Flask and set the following variables in the backend terminal. Replace the placeholder with the ARN copied from SNS.

```powershell
$env:AWS_PROFILE = "fogrelay"
$env:AWS_REGION = "ap-south-1"
$env:AWS_DEFAULT_REGION = "ap-south-1"
$env:FOGRELAY_DYNAMODB_TABLE = "FogRelayJourneys"
$env:FOGRELAY_SNS_TOPIC_ARN = "<your-topic-arn>"
.\.venv\Scripts\python.exe app.py
```

Check that `/api/capabilities` reports `dynamodb` and both AWS configuration flags are true. Save a new journey and verify the item in DynamoDB. Existing SQLite journeys stay in SQLite.

### Configure background monitoring

1. Package `monitor_engine.py` at the root of a ZIP file. Create a Python 3.12 Lambda function named `FogRelayMonitor` with handler `monitor_engine.lambda_handler`.
2. Set the table name and SNS topic ARN in Lambda using the same two `FOGRELAY_` variables. Use the Lambda execution role for AWS access.
3. Allow the role to scan, read and update the journey table, publish to the SNS topic and write CloudWatch logs.
4. Create an EventBridge Scheduler schedule with `rate(1 minute)`, a flexible time window of Off and JSON input `{}`. Give its execution role permission to invoke this Lambda function.

### Verify a monitoring run

Use a journey saved in DynamoDB. In a separate PowerShell terminal, list saved journeys, then enter the ID when prompted.

```powershell
$api = "http://localhost:5000/api"
Invoke-RestMethod "$api/journeys" | ConvertTo-Json -Depth 8
$journeyId = Read-Host "Saved journey ID"
$monitor = "$api/journeys/$journeyId/monitor"
Invoke-RestMethod -Method Post -Uri "$monitor/start"
Invoke-RestMethod -Uri $monitor | ConvertTo-Json -Depth 8
```

After the next scheduled invocation, repeat the last command. Check for a new monitoring entry and a matching Lambda invocation in CloudWatch. If the endpoint returns 404, verify the journey ID and confirm that `app.py` registers the routes from `monitor_api.py` before Flask starts.

Stop a test early with `Invoke-RestMethod -Method Post -Uri "$monitor/stop"`. Disable the schedule when testing is complete. The replay can send real emails to all confirmed subscribers on the topic. Use test data and a private topic.

## Evaluation results

The original dataset contained **2,195,103 station-level records** covering **10,252 trains** and **8,606 station codes**, with journey start dates from 2 to 18 December 2026. Historical profiling and validation used a chronological split.

Of 13,549 candidate connections, 8,212 had enough observed timing data to determine the outcome. FogRelay produced a risk assessment for 6,829 of those and reported insufficient data for the remaining 1,383.

| Method | Mean absolute error in transfer margin |
| --- | ---: |
| Scheduled times only | 14.96 min |
| FogRelay historical estimates | 11.60 min |

FogRelay reduced the average absolute error by **3.36 minutes (22.46%)**. The observed margin fell within the estimated range in **79.19%** of evaluated cases.

| Predicted status | Observed feasible | Observed missed | Total |
| --- | ---: | ---: | ---: |
| Likely feasible | 1,886 | 65 | 1,951 |
| At risk | 3,038 | 1,506 | 4,544 |
| Likely missed | 32 | 302 | 334 |
| Insufficient data | 874 | 509 | 1,383 |
| **Total** | **5,830** | **2,382** | **8,212** |

Of the connections labelled likely feasible, **96.67%** had enough transfer time. Of those labelled likely missed, **90.42%** fell short.

These results cover a short historical window. Outcomes were calculated from recorded train times and the required transfer time. Passenger boarding was not observed.

## Author and credits

**Erugadindla Sukumar** · B.Tech Computer Science and Engineering, MGIT Hyderabad  
Solo project for Winter Hacks 2026, organised by WeMakeDevs in collaboration with AWS Builder Center.

- Station names come from [DataMeet Railways](https://github.com/datameet/railways). The historical running records are a separate dataset.
- The frontend uses React, Vite, Lucide and Manrope. The backend uses Flask, Flask-CORS, pandas, NumPy, PyArrow and Boto3, the AWS SDK for Python.
- I used ChatGPT for coding assistance, debugging and documentation.