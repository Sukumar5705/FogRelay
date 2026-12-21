"""Attach replay preparation and monitoring endpoints to the existing Flask app."""
import json
import uuid
from datetime import timedelta
from flask import jsonify, request
from monitor_engine import compare_and_save, parse_time, read_record, utc_now


def prepare_snapshot(backend, journey):
    """Use the existing Pandas engine to prepare compact historical evidence."""
    payload = dict(journey["request"])
    if payload.get("mode", "historical_replay") != "historical_replay":
        raise ValueError("Save a historical replay journey before starting monitoring.")
    payload.pop("incoming_delay", None)
    payload.pop("outgoing_delay", None)
    base = backend.process_connection_assessment(payload)
    ap, dp = base["arrival_profile"], base["departure_profile"]
    if not ap or not dp or min(ap["sample_count"], dp["sample_count"]) < 5:
        raise ValueError("The selected trains need at least five usable historical samples.")
    incoming, outgoing = base["incoming_train"], base["connecting_train"]
    dest = backend.validate_destination(outgoing, payload.get("destination_station"))
    station = base["connecting_station"]
    arrival, departure = incoming["scheduled_time"], outgoing["scheduled_time"]
    clock = parse_time(arrival) - timedelta(minutes=180)
    engine = backend.engine
    candidates = engine.find_alternative_trains(
        connecting_station=station, destination_station=dest,
        assessment_time=clock.isoformat(), search_hours=24,
        excluded_runs=[(incoming["train_number"], incoming["start_date"]),
                       (outgoing["train_number"], outgoing["start_date"])])
    rows = []
    # Bound the item size and use historically supported candidates only.
    for _, t in candidates.iterrows():
        profile = engine.get_delay_profile(str(t.train_number), station,
                                           int(t.boarding_seq), "departure")
        interval = engine.estimate_delay_interval(profile, mode="historical")
        if interval is None:
            continue
        destination = engine.estimate_destination_arrival(
            str(t.train_number), dest, int(t.destination_seq), t.scheduled_arrival)
        if destination["estimated_arrival"] is None:
            continue
        rows.append({
            "train_number": str(t.train_number), "train_name": str(t.train_name),
            "start_date": str(t.start_date),
            "scheduled_departure": t.scheduled_departure.isoformat(),
            "departure_interval": {k: float(interval[k]) for k in
                                   ("estimated_delay", "lower_delay", "upper_delay")},
            "destination_eta": destination["estimated_arrival"],
            "historical_support": min(profile["sample_count"], destination["sample_count"])
        })
        if len(rows) >= 100:
            break
    return {"arrival": arrival, "departure": departure, "arrival_profile": ap,
            "departure_profile": dp,
            "transfer_minutes": base["transfer"]["required_transfer_minutes"],
            "clock_start": clock.isoformat(), "candidates": rows,
            "connecting_station": station, "destination_station": dest}


def register_monitor_routes(backend):
    app = backend.app

    def failure(message, code):
        return jsonify(success=False, error=message), code

    def load(journey_id):
        old = read_record(backend.journey_table, journey_id)
        return old, json.loads(old) if old else None

    def public_state(m):
        if m is None:
            return None
        state = {k: v for k, v in m.items() if k != "snapshot"}
        state["candidate_count"] = len(m["snapshot"]["candidates"])
        return state

    @app.post("/api/replay/preview")
    def preview():
        from monitor_engine import evaluate_stage, decision
        body = request.get_json()
        if not isinstance(body, dict) or not isinstance(body.get("journey"), dict):
            return failure("Provide a journey object and observations.", 400)
        snapshot = prepare_snapshot(backend, {"request": body["journey"]})
        prepare_observations(backend, snapshot, body.get("observations"))
        results = []
        previous = None
        for step in range(len(snapshot["observations"])):
            result = evaluate_stage(snapshot, step)
            result["alert_decision"] = decision(previous, result)
            previous = result["risk_status"]
            results.append(result)
        return jsonify(success=True, mode="historical_simulation", results=results)

    @app.post("/api/journeys/<journey_id>/monitor/start")
    def monitor_start(journey_id):
        if backend.journey_table is None:
            return failure("Configure DynamoDB for monitoring.", 503)
        old, record = load(journey_id)
        if record is None:
            return failure("Journey not found.", 404)
        if (record.get("monitoring") or {}).get("active"):
            return failure("Monitoring already active.", 409)
        options = request.get_json() if request.get_data() else {}
        if not isinstance(options, dict) or set(options) - {"observations"}:
            return failure("Expected a JSON object with observations.", 400)
        snapshot = prepare_snapshot(backend, record)
        if "observations" in options:
            prepare_observations(backend, snapshot, options["observations"])
        m = {"run_id": str(uuid.uuid4()), "mode": "historical_simulation",
             "active": True, "completed_steps": 0, "total_steps": len(snapshot["observations"]) if "observations" in snapshot else 4,
             "next_due_epoch": 0, "started_at": utc_now(),
             "latest": None, "history": [], "snapshot": snapshot}
        record["monitoring"] = m
        record["updated_at"] = utc_now()
        if not compare_and_save(backend.journey_table, journey_id, old, record):
            return failure("Journey changed; reload and retry.", 409)
        return jsonify(success=True, journey_id=journey_id, monitoring=public_state(m)), 201

    @app.get("/api/journeys/<journey_id>/monitor")
    def monitor_status(journey_id):
        if backend.journey_table is None:
            return failure("Configure DynamoDB for monitoring.", 503)
        _, record = load(journey_id)
        if record is None:
            return failure("Journey not found.", 404)
        return jsonify(success=True, journey_id=journey_id,
                       monitoring=public_state(record.get("monitoring")))

    @app.post("/api/journeys/<journey_id>/monitor/stop")
    def monitor_stop(journey_id):
        if backend.journey_table is None:
            return failure("Configure DynamoDB for monitoring.", 503)
        old, record = load(journey_id)
        if record is None:
            return failure("Journey not found.", 404)
        m = record.get("monitoring")
        if not m:
            return failure("Monitoring has not started.", 409)
        m["active"] = False
        m["stopped_at"] = utc_now()
        record["updated_at"] = utc_now()
        if not compare_and_save(backend.journey_table, journey_id, old, record):
            return failure("Journey changed; retry stopping.", 409)
        return jsonify(success=True, monitoring=public_state(m))

    @app.before_request
    def prevent_manual_reassessment_while_monitoring():
        # Avoid competing writes from the demo UI while a cloud replay is running.
        if request.endpoint not in ("update_saved_journey", "refresh_saved_journey"):
            return None
        if backend.journey_table is None:
            return None
        jid = (request.view_args or {}).get("journey_id")
        _, record = load(jid)
        if record and (record.get("monitoring") or {}).get("active"):
            return failure("Stop monitoring before editing or refreshing the journey.", 409)
        return None


def prepare_observations(backend, snapshot, rows):
    """Offsets use the replay clock. Omitted train updates retain their original time."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= 60:
        raise ValueError("Provide 1 to 60 observations.")
    last = {}
    previous = -1
    transfer = snapshot["transfer_minutes"]
    normalized = []
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"minute", "incoming", "outgoing", "transfer"}:
            raise ValueError("Use minute, incoming, outgoing and transfer fields only.")
        minute = row.get("minute")
        if type(minute) is not int or not previous < minute <= 180:
            raise ValueError("Minutes must increase within 0 to 180 from the replay start.")
        previous = minute
        if "transfer" in row:
            prefs = row["transfer"]
            if not isinstance(prefs, dict) or set(prefs) != {
                    "base_minutes", "luggage", "platform_unknown", "mobility_assistance"}:
                raise ValueError("Provide all four transfer preferences.")
            transfer = backend.resolve_transfer_buffer(prefs)["required_transfer_minutes"]
        point = {"minute": minute, "transfer_minutes": transfer}
        for leg in ("incoming", "outgoing"):
            if leg in row:
                delay = row[leg]
                if delay is None:
                    last.pop(leg, None)
                elif type(delay) in (int, float) and -180 <= delay <= 1440:
                    last[leg] = (delay, minute)
                else:
                    raise ValueError("Delay must be null or a number from -180 to 1440 minutes.")
            if leg in last:
                delay, observed = last[leg]
                point[leg] = {"delay": delay, "age": minute - observed}
        normalized.append(point)
    snapshot["observations"] = normalized
