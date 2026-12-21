from flask import Flask, jsonify, request
from flask_cors import CORS
from datetime import datetime, timezone, date

import pandas as pd
import json
import engine
import math

app = Flask(__name__)

FRONTEND_URL = os.getenv(
    "FRONTEND_URL",
    "http://localhost:5173"
).rstrip("/")

CORS(
    app,
    resources={
        r"/api/*": {
            "origins": [
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                FRONTEND_URL
            ],
            "methods": [
                "GET", "POST", "PUT",
                "PATCH", "DELETE", "OPTIONS"
            ],
            "allow_headers": ["Content-Type", "Authorization"]
        }
    }
)
# ============================================================
# FOGRELAY - FINAL BACKEND MODULE
# Journey Storage, Monitoring, Alerts and AWS Integration
# ============================================================

import os
import json
import sqlite3
import uuid

from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing


# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "fogrelay.db"

AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
DYNAMODB_TABLE = os.getenv("FOGRELAY_DYNAMODB_TABLE")
SNS_TOPIC_ARN = os.getenv("FOGRELAY_SNS_TOPIC_ARN")

journey_table = None
sns_client = None

if DYNAMODB_TABLE or SNS_TOPIC_ARN:
    import boto3

    if DYNAMODB_TABLE:
        dynamodb = boto3.resource(
            "dynamodb",
            region_name=AWS_REGION
        )

        journey_table = dynamodb.Table(DYNAMODB_TABLE)

    if SNS_TOPIC_ARN:
        sns_client = boto3.client(
            "sns",
            region_name=AWS_REGION
        )


STORAGE_MODE = (
    "dynamodb" if journey_table is not None else "sqlite"
)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


# ============================================================
# 2. DATABASE INITIALIZATION
# ============================================================

def initialize_journey_database():

    if journey_table is not None:
        return

    with closing(sqlite3.connect(DB_PATH)) as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS journeys (
                journey_id TEXT PRIMARY KEY,
                journey_data TEXT NOT NULL
            )
        """)

        conn.commit()


initialize_journey_database()


# ============================================================
# 3. DATABASE OPERATIONS
# ============================================================

def save_journey_record(journey):

    serialized = json.dumps(
        journey,
        allow_nan=False
    )

    if journey_table is not None:

        journey_table.put_item(
            Item={
                "journey_id": journey["journey_id"],
                "journey_data": serialized
            }
        )

    else:

        with closing(sqlite3.connect(DB_PATH)) as conn:

            conn.execute("""
                INSERT OR REPLACE INTO journeys
                (journey_id, journey_data)
                VALUES (?, ?)
            """, (
                journey["journey_id"],
                serialized
            ))

            conn.commit()

    return journey


def get_journey_record(journey_id):

    if journey_table is not None:

        response = journey_table.get_item(
            Key={"journey_id": journey_id},
            ConsistentRead=True
        )

        item = response.get("Item")

        return (
            json.loads(item["journey_data"])
            if item else None
        )

    with closing(sqlite3.connect(DB_PATH)) as conn:

        row = conn.execute("""
            SELECT journey_data
            FROM journeys
            WHERE journey_id = ?
        """, (journey_id,)).fetchone()

    return json.loads(row[0]) if row else None


def get_all_journey_records():

    journeys = []

    if journey_table is not None:

        scan_args = {}

        while True:

            response = journey_table.scan(**scan_args)

            journeys.extend(
                json.loads(item["journey_data"])
                for item in response.get("Items", [])
            )

            last_key = response.get("LastEvaluatedKey")

            if not last_key:
                break

            scan_args["ExclusiveStartKey"] = last_key

    else:

        with closing(sqlite3.connect(DB_PATH)) as conn:

            rows = conn.execute("""
                SELECT journey_data FROM journeys
            """).fetchall()

        journeys = [
            json.loads(row[0]) for row in rows
        ]

    return sorted(
        journeys,
        key=lambda x: x["updated_at"],
        reverse=True
    )


def delete_journey_record(journey_id):

    if journey_table is not None:

        journey_table.delete_item(
            Key={"journey_id": journey_id}
        )

    else:

        with closing(sqlite3.connect(DB_PATH)) as conn:

            conn.execute("""
                DELETE FROM journeys
                WHERE journey_id = ?
            """, (journey_id,))

            conn.commit()


# ============================================================
# 4. UNIFIED JOURNEY ASSESSMENT
# ============================================================

def assess_saved_journey(payload):

    if not isinstance(payload, dict):
        raise ValueError("A valid JSON object is required.")

    mode = payload.get("mode", "historical_replay")

    if mode == "historical_replay":

        result = process_connection_assessment(payload)

    elif mode in ["manual", "historical_simulation"]:

        result = process_updated_assessment(payload)

    else:

        raise ValueError("Invalid assessment mode.")

    assessment = result.get("assessment")

    if not assessment or "risk_status" not in assessment:

        raise ValueError(
            "Unable to assess the journey."
        )

    return result


# ============================================================
# 5. NOTIFICATION ENGINE
# ============================================================

WARNING_STATUSES = {
    "At risk",
    "Likely missed",
    "Insufficient data"
}


def generate_alert(previous_status, current_status, mode):

    messages = {
        "Likely feasible": (
            "The connection is estimated to be feasible."
        ),

        "At risk": (
            "Your connection may be missed. "
            "Review alternative trains."
        ),

        "Likely missed": (
            "The connection is likely to be missed. "
            "Consider alternative trains."
        ),

        "Insufficient data": (
            "Reliable railway information is unavailable. "
            "Verify the train status before making decisions."
        )
    }

    return {
        "alert_id": str(uuid.uuid4()),
        "previous_status": previous_status,
        "current_status": current_status,
        "mode": mode,
        "message": messages.get(
            current_status,
            "Journey status updated."
        ),
        "timestamp": utc_now(),
        "notification_status": "in_app_only"
    }


def publish_aws_notification(journey_id, alert):

    if sns_client is None:
        return "in_app_only"

    try:

        sns_client.publish(
            TopicArn=SNS_TOPIC_ARN,

            Subject=(
                f"FogRelay - {alert['current_status']}"
            ),

            Message=json.dumps({
                "journey_id": journey_id,
                "assessment_mode": alert["mode"],
                "risk_status": alert["current_status"],
                "message": alert["message"],
                "timestamp": alert["timestamp"]
            })
        )

        return "published_to_sns"

    except Exception:

        app.logger.exception(
            "Unable to publish FogRelay notification."
        )

        return "sns_failed"


# ============================================================
# 6. JOURNEY MONITORING ENGINE
# ============================================================

def reassess_journey_record(journey, payload=None):

    if payload is None:
        payload = journey["request"]

    previous_status = journey.get("risk_status")

    result = assess_saved_journey(payload)

    current_status = result["assessment"]["risk_status"]

    journey["request"] = payload

    journey["assessment"] = result

    journey["risk_status"] = current_status

    journey["updated_at"] = utc_now()

    journey["assessment_count"] = (
        journey.get("assessment_count", 0) + 1
    )

    alert = None

    if previous_status != current_status:

        journey["risk_history"].append({
            "previous_status": previous_status,
            "current_status": current_status,
            "timestamp": utc_now()
        })

        if current_status in WARNING_STATUSES:

            alert = generate_alert(
                previous_status,
                current_status,
                payload.get("mode", "historical_replay")
            )

            journey["alerts"].append(alert)

    # Keep recent history to prevent unlimited record growth.

    journey["risk_history"] = journey["risk_history"][-50:]

    journey["alerts"] = journey["alerts"][-50:]

    save_journey_record(journey)

    if alert is not None:

        alert["notification_status"] = (
            publish_aws_notification(
                journey["journey_id"],
                alert
            )
        )

        save_journey_record(journey)

    return journey


# ============================================================
# 7. CREATE JOURNEY
# ============================================================

@app.route("/api/journeys", methods=["POST"])
def create_saved_journey():

    payload = request.get_json()

    journey = {
        "journey_id": str(uuid.uuid4()),
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "risk_status": None,
        "assessment_count": 0,
        "request": payload,
        "assessment": None,
        "risk_history": [],
        "alerts": []
    }

    journey = reassess_journey_record(
        journey,
        payload
    )

    return jsonify({
        "success": True,
        "message": "Journey saved successfully.",
        "storage": STORAGE_MODE,
        "journey": journey
    }), 201


# ============================================================
# 8. GET ALL SAVED JOURNEYS
# ============================================================

@app.route("/api/journeys", methods=["GET"])
def list_saved_journeys():

    journeys = get_all_journey_records()

    return jsonify({
        "success": True,
        "total": len(journeys),
        "storage": STORAGE_MODE,
        "journeys": journeys
    })


# ============================================================
# 9. GET A SPECIFIC JOURNEY
# ============================================================

@app.route("/api/journeys/<journey_id>", methods=["GET"])
def retrieve_saved_journey(journey_id):

    journey = get_journey_record(journey_id)

    if journey is None:

        return jsonify({
            "success": False,
            "error": "Journey not found."
        }), 404

    return jsonify({
        "success": True,
        "journey": journey
    })


# ============================================================
# 10. UPDATE JOURNEY
# ============================================================

@app.route("/api/journeys/<journey_id>", methods=["PUT"])
def update_saved_journey(journey_id):

    journey = get_journey_record(journey_id)

    if journey is None:

        return jsonify({
            "success": False,
            "error": "Journey not found."
        }), 404

    payload = request.get_json()

    journey = reassess_journey_record(
        journey,
        payload
    )

    return jsonify({
        "success": True,
        "message": "Journey updated successfully.",
        "journey": journey
    })


# ============================================================
# 11. REFRESH JOURNEY RISK
# ============================================================

@app.route(
    "/api/journeys/<journey_id>/refresh",
    methods=["POST"]
)
def refresh_saved_journey(journey_id):

    journey = get_journey_record(journey_id)

    if journey is None:

        return jsonify({
            "success": False,
            "error": "Journey not found."
        }), 404

    journey = reassess_journey_record(journey)

    return jsonify({
        "success": True,
        "message": "Journey reassessed successfully.",
        "journey": journey
    })


# ============================================================
# 12. GET JOURNEY ALERTS
# ============================================================

@app.route(
    "/api/journeys/<journey_id>/alerts",
    methods=["GET"]
)
def get_saved_journey_alerts(journey_id):

    journey = get_journey_record(journey_id)

    if journey is None:

        return jsonify({
            "success": False,
            "error": "Journey not found."
        }), 404

    return jsonify({
        "success": True,
        "total": len(journey["alerts"]),
        "alerts": journey["alerts"]
    })


# ============================================================
# 13. DELETE JOURNEY
# ============================================================

@app.route("/api/journeys/<journey_id>", methods=["DELETE"])
def remove_saved_journey(journey_id):

    journey = get_journey_record(journey_id)

    if journey is None:

        return jsonify({
            "success": False,
            "error": "Journey not found."
        }), 404

    delete_journey_record(journey_id)

    return jsonify({
        "success": True,
        "message": "Journey deleted successfully."
    })


# ============================================================
# 14. ENGINE EVALUATION METRICS
# ============================================================

@app.route("/api/metrics", methods=["GET"])
def get_evaluation_metrics():

    metrics_path = (
        Path(engine.DATA_DIR) / "evaluation_metrics.json"
    )

    if not metrics_path.exists():

        return jsonify({
            "success": False,
            "error": "Evaluation metrics file not found."
        }), 404

    with open(metrics_path, "r", encoding="utf-8") as file:

        metrics = json.load(file)

    return jsonify({
        "success": True,
        "evaluation_mode": "historical_validation",
        "metrics": metrics
    })


# ============================================================
# 15. BACKEND CAPABILITIES
# ============================================================

@app.route("/api/capabilities", methods=["GET"])
def get_backend_capabilities():

    return jsonify({
        "project": "FogRelay",
        "storage": STORAGE_MODE,

        "features": {
            "historical_delay_analysis": True,
            "connection_risk_assessment": True,
            "uncertainty_intervals": True,
            "adaptive_transfer_buffers": True,
            "alternative_train_recommendations": True,
            "weather_integration": True,
            "data_freshness": True,
            "historical_replay": True,
            "manual_delay_updates": True,
            "saved_journeys": True,
            "journey_reassessment": True,
            "risk_history": True,
            "in_app_alerts": True,
            "aws_dynamodb_configured": journey_table is not None,
            "aws_sns_configured": sns_client is not None,
            "live_railway_api": False,
            "replay_preview": True,
            "monitor_routes_configured": journey_table is not None,
            "automatic_background_monitoring": False
        }
    })


print("FogRelay final backend module initialized.")
print(f"Storage mode: {STORAGE_MODE}")
print(f"AWS SNS configured: {sns_client is not None}")

def get_replay_stop(train_details, station_code, event):

    if not isinstance(train_details, dict):
        raise ValueError("Invalid train details.")

    train_number = str(
        train_details.get("train_number", "")
    ).zfill(5)

    run_date = train_details.get("start_date")

    seq = train_details.get("seq")

    if not train_number.isdigit() or train_number == "00000":
        raise ValueError("Invalid train number.")

    if not isinstance(run_date, str):
        raise ValueError("Journey start date is required.")

    date.fromisoformat(run_date)

    if isinstance(seq, bool) or not isinstance(seq, int):
        raise ValueError("Valid station sequence is required.")

    schedule = engine.replay_schedule

    stop = schedule[

        (schedule["train_number"] == train_number)

        &

        (schedule["start_date"] == run_date)

        &

        (schedule["station_code"] == station_code)

        &

        (schedule["seq"] == seq)
    ]

    if len(stop) != 1:

        raise ValueError(
            f"Unique train stop not found for {train_number}"
        )

    record = stop.iloc[0]

    time_column = (
        "scheduled_arrival"
        if event == "arrival"
        else "scheduled_departure"
    )

    if pd.isna(record[time_column]):

        raise ValueError(
            f"Scheduled {event} is unavailable."
        )

    return {

        "train_number": train_number,

        "train_name": str(record["train_name"]),

        "start_date": run_date,

        "station_code": station_code,

        "seq": seq,

        "scheduled_time": record[time_column].isoformat()

    }
def resolve_delay_interval(
    train,
    event_type,
    simulated_delay=None
):

    profile = engine.get_delay_profile(

        train_number=train["train_number"],

        station_code=train["station_code"],

        seq=train["seq"],

        event_type=event_type
    )

    if simulated_delay is not None:

        if not isinstance(simulated_delay, dict):

            raise ValueError("Invalid simulated delay.")

        required_fields = [

            "lower_delay",

            "estimated_delay",

            "upper_delay"
        ]

        values = {}

        for field in required_fields:

            value = simulated_delay.get(field)

            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or abs(value) > 10080
            ):

                raise ValueError(
                    f"Invalid delay value: {field}"
                )

            values[field] = float(value)

        if not (

            values["lower_delay"]

            <= values["estimated_delay"]

            <= values["upper_delay"]

        ):

            raise ValueError(
                "Delay interval must follow lower <= estimated <= upper."
            )

        interval = {

            **values,

            "source": "User-supplied simulation"
        }

    else:

        interval = engine.estimate_delay_interval(

            profile,

            mode="historical"
        )

    return interval, profile
def resolve_transfer_buffer(preferences=None):

    if preferences is None:
        preferences = {}

    if not isinstance(preferences, dict):
        raise ValueError("Invalid transfer preferences.")

    base_minutes = preferences.get(
        "base_minutes", 15
    )

    if (

        isinstance(base_minutes, bool)

        or not isinstance(base_minutes, (int, float))

        or not math.isfinite(base_minutes)

        or not 1 <= base_minutes <= 180

    ):

        raise ValueError(
            "Base transfer time must be between 1 and 180 minutes."
        )

    options = {}

    defaults = {

        "luggage": False,

        "mobility_assistance": False,

        "platform_unknown": True
    }

    for key, default in defaults.items():

        value = preferences.get(key, default)

        if not isinstance(value, bool):

            raise ValueError(
                f"{key} must be true or false."
            )

        options[key] = value

    return engine.calculate_transfer_buffer(

        base_minutes=base_minutes,

        **options
    )


@app.route("/api/transfer-buffer", methods=["POST"])
def transfer_buffer_api():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        raise ValueError("Valid JSON body is required.")

    result = resolve_transfer_buffer(data)

    return jsonify({

        "success": True,

        **result
    })
def process_connection_assessment(data):

    if not isinstance(data, dict):

        raise ValueError("Valid JSON body is required.")

    station = data.get("connecting_station")

    if not isinstance(station, str) or not station.strip():

        raise ValueError("Connecting station is required.")

    station = station.strip().upper()

    incoming = get_replay_stop(

        data.get("incoming"),

        station,

        "arrival"
    )

    outgoing = get_replay_stop(

        data.get("outgoing"),

        station,

        "departure"
    )

    if (

        incoming["train_number"] ==
        outgoing["train_number"]

        and

        incoming["start_date"] ==
        outgoing["start_date"]

    ):

        raise ValueError(
            "Incoming and connecting trains must be different."
        )

    if engine.to_ist(

        outgoing["scheduled_time"]

    ) < engine.to_ist(

        incoming["scheduled_time"]

    ):

        raise ValueError(
            "The connecting train must be scheduled after the incoming arrival."
        )

    # Calculate required transfer time
    transfer = resolve_transfer_buffer(
        data.get("transfer")
    )

    # Retrieve incoming arrival delay interval
    arrival_interval, arrival_profile = resolve_delay_interval(

        incoming,

        "arrival",

        data.get("incoming_delay")
    )

    # Retrieve onward departure delay interval
    departure_interval, departure_profile = resolve_delay_interval(

        outgoing,

        "departure",

        data.get("outgoing_delay")
    )

    # Execute our connection risk engine
    assessment = engine.assess_connection(

        scheduled_arrival=incoming["scheduled_time"],

        scheduled_departure=outgoing["scheduled_time"],

        arrival_interval=arrival_interval,

        departure_interval=departure_interval,

        transfer_minutes=transfer[
            "required_transfer_minutes"
        ]
    )

    return {

        "success": True,

        "data_mode": "historical_replay",

        "simulation": (

            data.get("incoming_delay") is not None

            or

            data.get("outgoing_delay") is not None

        ),

        "connecting_station": station,

        "incoming_train": incoming,

        "connecting_train": outgoing,

        "transfer": transfer,

        "arrival_profile": arrival_profile,

        "departure_profile": departure_profile,

        "arrival_interval": arrival_interval,

        "departure_interval": departure_interval,

        "assessment": assessment,

        "disclaimer": (
            "Historical assessment only. Live train operation "
            "and passenger connection success are not guaranteed."
        )
    }
@app.route("/api/assess", methods=["POST"])
def assess_journey_api():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        raise ValueError("Valid JSON body is required.")

    result = process_connection_assessment(data)

    return jsonify(result)
def validate_destination(outgoing, destination_station):

    if not isinstance(destination_station, str):

        raise ValueError(
            "Destination station is required."
        )

    destination_station = (
        destination_station.strip().upper()
    )

    if not destination_station:

        raise ValueError(
            "Destination station is required."
        )

    if destination_station == outgoing["station_code"]:

        raise ValueError(
            "Connecting station and destination must differ."
        )

    schedule = engine.replay_schedule

    destination_stops = schedule[

        (schedule["train_number"] ==
         outgoing["train_number"])

        &

        (schedule["start_date"] ==
         outgoing["start_date"])

        &

        (schedule["station_code"] ==
         destination_station)

        &

        (schedule["seq"] > outgoing["seq"])

        &

        schedule["scheduled_arrival"].notna()

        &

        (
            schedule["scheduled_arrival"] >
            engine.to_ist(outgoing["scheduled_time"])
        )
    ]

    if destination_stops.empty:

        raise ValueError(
            "The selected connecting train does not "
            "have a recorded onward stop at the destination."
        )

    return destination_station
def resolve_recovery_options(data):

    search_hours = data.get(
        "search_hours", 24
    )

    max_results = data.get(
        "max_results", 5
    )

    if (

        isinstance(search_hours, bool)

        or not isinstance(search_hours, int)

        or not 1 <= search_hours <= 48

    ):

        raise ValueError(
            "Search duration must be between 1 and 48 hours."
        )

    if (

        isinstance(max_results, bool)

        or not isinstance(max_results, int)

        or not 1 <= max_results <= 20

    ):

        raise ValueError(
            "Maximum results must be between 1 and 20."
        )

    assessment_time = data.get(
        "assessment_time"
    )

    if not isinstance(assessment_time, str):

        raise ValueError(
            "Historical assessment timestamp is required."
        )

    assessment_time = engine.to_ist(
        assessment_time
    )

    return {

        "search_hours": search_hours,

        "max_results": max_results,

        "assessment_time": assessment_time.isoformat()
    }
def serialize_recovery_result(recovery):

    result = {}

    for key, value in recovery.items():

        if isinstance(value, pd.DataFrame):

            result[key] = dataframe_to_json(value)

        else:

            result[key] = value

    return result
def process_journey_recovery(data):

    if not isinstance(data, dict):

        raise ValueError(
            "Valid JSON body is required."
        )

    # Step 1: Assess the original connection
    connection = process_connection_assessment(data)

    incoming = connection["incoming_train"]

    outgoing = connection["connecting_train"]

    original_assessment = connection["assessment"]

    # Step 2: Validate the destination
    destination = validate_destination(

        outgoing,

        data.get("destination_station")
    )

    # Step 3: Validate recovery search settings
    options = resolve_recovery_options(data)

    assessment_time = engine.to_ist(
        options["assessment_time"]
    )

    # This version evaluates recovery while the
    # passenger is still approaching the connection.
    arrival_interval = connection["arrival_interval"]

    if arrival_interval is not None:

        earliest_arrival = engine.to_ist(
            incoming["scheduled_time"]
        ) + pd.Timedelta(
            minutes=arrival_interval["lower_delay"]
        )

        if assessment_time > earliest_arrival:

            raise ValueError(
                "This replay requires an assessment time "
                "at or before the earliest estimated incoming arrival."
            )

    # Step 4: Exclude the original onward train
    # and the incoming train run
    excluded_runs = [

        (
            incoming["train_number"],
            incoming["start_date"]
        ),

        (
            outgoing["train_number"],
            outgoing["start_date"]
        )

    ]

    # Step 5: Execute adaptive recovery engine
    recovery = engine.recover_journey(

        connecting_station=connection[
            "connecting_station"
        ],

        destination_station=destination,

        incoming_scheduled_arrival=incoming[
            "scheduled_time"
        ],

        incoming_interval=connection[
            "arrival_interval"
        ],

        transfer_minutes=connection[
            "transfer"
        ]["required_transfer_minutes"],

        assessment_time=options[
            "assessment_time"
        ],

        search_hours=options[
            "search_hours"
        ],

        max_results=options[
            "max_results"
        ],

        excluded_runs=excluded_runs
    )

    # Step 6: Convert DataFrames into JSON
    recovery_result = serialize_recovery_result(
        recovery
    )

    # Step 7: Decide whether recovery is suggested
    recovery_suggested = (

        original_assessment["risk_status"]

        in ["At risk", "Likely missed"]
    )

    return {

        "success": True,

        "data_mode": "historical_replay",

        "simulation": connection["simulation"],

        "original_connection": connection,

        "recovery_suggested": recovery_suggested,

        "destination_station": destination,

        "assessment_time": options[
            "assessment_time"
        ],

        "search_hours": options[
            "search_hours"
        ],

        "recovery": recovery_result,

        "disclaimer": (
            "Recommendations are based on historical railway "
            "data. Current train operation, cancellation status "
            "and seat availability are not verified."
        )
    }
@app.route("/api/recover", methods=["POST"])
def recover_journey_api():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        raise ValueError(
            "Valid JSON body is required."
        )

    result = process_journey_recovery(data)

    return jsonify(result)
def dataframe_to_json(df):

    df = df.copy()

    for column in df.columns:

        if column == "start_date":

            df[column] = pd.to_datetime(
                df[column],
                errors="coerce"
            ).dt.strftime("%Y-%m-%d")

        elif pd.api.types.is_datetime64_any_dtype(
            df[column]
        ):

            df[column] = df[column].map(
                lambda value: value.isoformat()
                if pd.notna(value) else None
            )

    return json.loads(
        df.to_json(orient="records")
    )


def get_limit(default=50):

    limit = int(request.args.get("limit", default))

    if limit < 1 or limit > 500:
        raise ValueError("Limit must be between 1 and 500.")

    return limit


@app.errorhandler(ValueError)
def handle_invalid_value(error):

    return jsonify({
        "success": False,
        "error": str(error)
    }), 400
@app.route("/api/stations", methods=["GET"])
def search_stations_api():

    query = request.args.get(
        "q", ""
    ).strip()

    limit = get_limit()

    stations = engine.station_directory.copy()

    stations["city"] = stations[
        "station_code"
    ].map(engine.STATION_CITIES).fillna("")

    if query:

        stations = stations[

            stations["station_code"].str.contains(
                query,
                case=False,
                regex=False
            )

            |

            stations["city"].str.contains(
                query,
                case=False,
                regex=False
            )
        ]

    return jsonify({

        "success": True,

        "total": len(stations),

        "stations": dataframe_to_json(
            stations.head(limit)
        )
    })
@app.route("/api/trains", methods=["GET"])
def search_trains_api():

    station = request.args.get(
        "station", ""
    ).strip().upper()

    query = request.args.get(
        "q", ""
    ).strip()

    journey_date = request.args.get("date")

    event = request.args.get(
        "event", "all"
    ).lower()

    limit = get_limit()

    if event not in ["all", "arrival", "departure"]:
        raise ValueError("Invalid event type.")

    if journey_date:

        date.fromisoformat(journey_date)

        trains = engine.replay_schedule.copy()

        data_mode = "historical_replay"

    else:

        trains = engine.train_routes.copy()

        data_mode = "historical_route_snapshot"

    if station:

        trains = trains[
            trains["station_code"] == station
        ]

    if query:

        trains = trains[

            trains["train_number"].str.contains(
                query,
                case=False,
                regex=False
            )

            |

            trains["train_name"].str.contains(
                query,
                case=False,
                regex=False
            )
        ]

    if event == "arrival":

        trains = trains[
            trains["scheduled_arrival"].notna()
        ]

    elif event == "departure":

        trains = trains[
            trains["scheduled_departure"].notna()
        ]

    if journey_date:

        arrival_match = (
            trains["scheduled_arrival"]
            .dt.strftime("%Y-%m-%d")
            == journey_date
        )

        departure_match = (
            trains["scheduled_departure"]
            .dt.strftime("%Y-%m-%d")
            == journey_date
        )

        if event == "arrival":

            trains = trains[arrival_match]

        elif event == "departure":

            trains = trains[departure_match]

        else:

            trains = trains[
                arrival_match | departure_match
            ]

    if not station and not journey_date:

        trains = trains.drop_duplicates(
            subset=["train_number"]
        )

    trains = trains.sort_values([
        "train_number",
        "seq"
    ])

    return jsonify({

        "success": True,

        "data_mode": data_mode,

        "total": len(trains),

        "trains": dataframe_to_json(
            trains.head(limit)
        )
    })
@app.route(
    "/api/routes/<train_number>",
    methods=["GET"]
)
def train_route_api(train_number):

    train_number = str(train_number).zfill(5)

    run_date = request.args.get("start_date")

    if run_date:

        date.fromisoformat(run_date)

        route = engine.replay_schedule[

            (engine.replay_schedule["train_number"]
             == train_number)

            &

            (engine.replay_schedule["start_date"]
             == run_date)
        ]

        data_mode = "historical_replay"

    else:

        route = engine.get_train_route(
            train_number
        )

        data_mode = "historical_route_snapshot"

    route = route.sort_values("seq")

    if route.empty:

        return jsonify({

            "success": False,

            "error": "Train route not found"

        }), 404

    return jsonify({

        "success": True,

        "data_mode": data_mode,

        "train_number": train_number,

        "train_name": str(
            route.iloc[0]["train_name"]
        ),

        "total_stations": len(route),

        "route": dataframe_to_json(route)
    })
@app.route("/api/direct-trains", methods=["GET"])
def direct_trains_api():

    source = request.args.get(
        "source", ""
    ).strip().upper()

    destination = request.args.get(
        "destination", ""
    ).strip().upper()

    journey_date = request.args.get("date")

    limit = get_limit()

    if not source or not destination:

        raise ValueError(
            "Source and destination are required."
        )

    if source == destination:

        raise ValueError(
            "Source and destination must differ."
        )

    if not journey_date:

        raise ValueError(
            "Historical journey date is required."
        )

    date.fromisoformat(journey_date)

    start_time = engine.to_ist(
        journey_date + " 00:00:00"
    )

    end_time = start_time + pd.Timedelta(days=1)

    trains = engine.find_alternative_trains(

        connecting_station=source,

        destination_station=destination,

        assessment_time=start_time,

        search_hours=24
    )

    trains = trains[
        trains["scheduled_departure"] < end_time
    ]

    return jsonify({

        "success": True,

        "data_mode": "historical_replay",

        "source": source,

        "destination": destination,

        "date": journey_date,

        "total": len(trains),

        "trains": dataframe_to_json(
            trains.head(limit)
        )
    })
@app.route("/api/replay/dates", methods=["GET"])
def replay_dates_api():

    arrival_dates = (
        engine.replay_schedule["scheduled_arrival"]
        .dropna()
        .dt.strftime("%Y-%m-%d")
        .unique()
    )

    departure_dates = (
        engine.replay_schedule["scheduled_departure"]
        .dropna()
        .dt.strftime("%Y-%m-%d")
        .unique()
    )

    available_dates = sorted(
        set(arrival_dates) |
        set(departure_dates)
    )

    return jsonify({

        "success": True,

        "data_mode": "historical_replay",

        "available_dates": available_dates,

        "note": (
            "Dates represent available archived records, "
            "not verified live railway schedules."
        )
    })
@app.route("/", methods=["GET"])
def home():

    return jsonify({
        "project": "FogRelay",
        "description": (
            "Uncertainty-aware railway connection "
            "risk assessment and adaptive journey recovery"
        ),
        "version": "1.0.0",
        "status": "Running"
    })


@app.route("/api/health", methods=["GET"])
def health_check():

    return jsonify({

        "status": "healthy",

        "engine": "loaded",

        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        "data_mode": "historical_replay",

        "live_railway_api": False,

        "datasets": {

            "stations": len(engine.station_directory),

            "unique_trains": int(
                engine.train_routes["train_number"].nunique()
            ),

            "route_records": len(engine.train_routes),

            "replay_records": len(engine.replay_schedule),

            "arrival_profiles": len(
                engine.arrival_profiles
            ),

            "departure_profiles": len(
                engine.departure_profiles
            )
        }

    })


import sys
from monitor_api import register_monitor_routes
register_monitor_routes(sys.modules[__name__])

if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False
    )