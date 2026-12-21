"""FogRelay disruption replay worker. Python standard library + Boto3."""
import argparse
import copy
import json
import math
import os
import time
from datetime import datetime, timedelta, timezone

STEP_SECONDS = 60
LABELS = ["Fresh update", "Aging update and increased delay",
          "Severe delay", "Expired incoming update"]
OFFSETS = [0, 35, 45, 125]
AGES = [0, 25, 0, 80]


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def freshness(age):
    status = ("Unavailable" if age is None else
              "Invalid timestamp" if age < 0 else
              "Fresh" if age <= 10 else "Aging" if age <= 30 else
              "Stale" if age <= 60 else "Expired")
    return {"status": status, "age_minutes": age,
            "usable": age is not None and 0 <= age <= 60}


def current_interval(profile, delay, age):
    """Same freshness penalty and minimum spread as engine.py."""
    if not profile or profile["sample_count"] < 5 or delay is None:
        return None
    state = freshness(age)
    if not state["usable"] or not math.isfinite(delay):
        return None
    lo = max(5, profile["p50"] - profile["p10"])
    hi = max(5, profile["p90"] - profile["p50"])
    penalty = max(0, age - 10) * 0.5
    return {"estimated_delay": delay,
            "lower_delay": delay - lo - penalty,
            "upper_delay": delay + hi + penalty,
            "source": "Simulated update + historical variability",
            "freshness": state["status"]}


def assess(arrival_time, departure_time, incoming, outgoing, transfer):
    """Transfer-margin logic, equivalent to the existing risk engine."""
    if incoming is None or outgoing is None:
        return {"risk_status": "Insufficient data",
                "reason": "Railway updates expired or historical evidence is insufficient.",
                "expected_margin": None, "lower_margin": None,
                "upper_margin": None}
    arr, dep = parse_time(arrival_time), parse_time(departure_time)
    gap = (dep - arr).total_seconds() / 60 - transfer
    midpoint = gap + outgoing["estimated_delay"] - incoming["estimated_delay"]
    lower = gap + outgoing["lower_delay"] - incoming["upper_delay"]
    upper = gap + outgoing["upper_delay"] - incoming["lower_delay"]
    risk = ("Likely missed" if upper < 0 else
            "Likely feasible" if lower > 0 else "At risk")
    return {
        "risk_status": risk, "expected_margin": round(midpoint, 2),
        "lower_margin": round(lower, 2), "upper_margin": round(upper, 2),
        "estimated_arrival": (arr + timedelta(minutes=incoming["estimated_delay"])).isoformat(),
        "estimated_departure": (dep + timedelta(minutes=outgoing["estimated_delay"])).isoformat(),
        "reason": {"Likely feasible": "The transfer interval is positive.",
                   "Likely missed": "Even the optimistic transfer margin is negative.",
                   "At risk": "The uncertainty interval crosses zero."}[risk]
    }


def alternatives(snapshot, incoming, replay_time):
    if incoming is None:
        return []
    choices = []
    for train in snapshot["candidates"]:
        if parse_time(train["scheduled_departure"]) < replay_time:
            continue
        result = assess(snapshot["arrival"], train["scheduled_departure"],
                        incoming, train["departure_interval"], snapshot["transfer_minutes"])
        if result["risk_status"] not in ("Likely feasible", "At risk"):
            continue
        if parse_time(result["estimated_departure"]) <= replay_time:
            continue
        if parse_time(train["destination_eta"]) <= parse_time(result["estimated_departure"]):
            continue
        choices.append({
            "train_number": train["train_number"], "train_name": train["train_name"],
            "start_date": train["start_date"],
            "estimated_departure": result["estimated_departure"],
            "estimated_destination_arrival": train["destination_eta"],
            "risk_status": result["risk_status"], "lower_margin": result["lower_margin"],
            "upper_margin": result["upper_margin"], "expected_margin": result["expected_margin"],
            "historical_support": train["historical_support"]
        })
    choices.sort(key=lambda x: (x["risk_status"] != "Likely feasible",
                                parse_time(x["estimated_destination_arrival"]),
                                -x["lower_margin"], -x["historical_support"]))
    return choices[:5]


def evaluate_observation(snapshot, step):
    point = snapshot["observations"][step]
    clock = parse_time(snapshot["clock_start"]) + timedelta(minutes=point["minute"])
    transfer = point["transfer_minutes"]
    details = {"stage": step + 1, "scenario": "Passenger replay",
               "replay_time": clock.isoformat(), "transfer_minutes": transfer}
    intervals, missing = {}, []
    for leg, key in (("incoming", "arrival_profile"), ("outgoing", "departure_profile")):
        update = point.get(leg, {})
        age = update.get("age")
        interval = current_interval(snapshot[key], update.get("delay"), age)
        intervals[leg] = interval
        details[leg + "_freshness"] = freshness(age)
        details[leg + "_last_updated"] = (clock - timedelta(minutes=age)).isoformat() if age is not None else None
        details[leg + "_estimated_delay"] = update["delay"] if interval else None
        if not interval:
            missing.append(leg + " update " + freshness(age)["status"].lower())
    result = assess(snapshot["arrival"], snapshot["departure"], intervals["incoming"],
                    intervals["outgoing"], transfer)
    if missing:
        result["reason"] = "Cannot assess connection. " + ", ".join(missing).capitalize() + "."
    result.update(details)
    result["alternatives"] = alternatives(dict(snapshot, transfer_minutes=transfer),
                                          intervals["incoming"], clock)
    return result


def decision(previous, result):
    current = result["risk_status"]
    if previous == current:
        return "unchanged"
    if current == "Likely feasible":
        return "recovered" if previous else "initially_feasible"
    if current == "Insufficient data":
        return "check_updates"
    return "review_alternatives" if current == "At risk" else "plan_replacement"


def evaluate_stage(snapshot, step):
    """One simulated observation. Recalculate, never hard-code a risk label."""
    if "observations" in snapshot:
        return evaluate_observation(snapshot, step)
    ap, dp = snapshot["arrival_profile"], snapshot["departure_profile"]
    gap = (parse_time(snapshot["departure"]) -
           parse_time(snapshot["arrival"])).total_seconds() / 60
    first = ap["p50"]
    outgoing_delay = dp["p50"]
    critical = gap + outgoing_delay - snapshot["transfer_minutes"]
    worsening = max(first, critical)
    severe = max(worsening + 20, critical +
                 max(5, dp["p90"] - dp["p50"]) +
                 max(5, ap["p50"] - ap["p10"]) + 20)
    delays = [first, worsening, severe, severe]
    replay_time = parse_time(snapshot["clock_start"]) + timedelta(minutes=OFFSETS[step])
    age = AGES[step]
    inc = current_interval(ap, delays[step], age)
    out = current_interval(dp, outgoing_delay, 0)
    result = assess(snapshot["arrival"], snapshot["departure"], inc, out,
                    snapshot["transfer_minutes"])
    result.update({"stage": step + 1, "scenario": LABELS[step],
                   "replay_time": replay_time.isoformat(),
                   "incoming_last_updated": (replay_time - timedelta(minutes=age)).isoformat(),
                   "incoming_freshness": freshness(age), "outgoing_freshness": freshness(0),
                   "incoming_estimated_delay": delays[step] if inc is not None else None,
                   "outgoing_estimated_delay": outgoing_delay,
                   "alternatives": alternatives(snapshot, inc, replay_time)})
    return result


def encode(record):
    raw = json.dumps(record, allow_nan=False)
    if len(raw.encode("utf-8")) > 350 * 1024:
        raise ValueError("Journey exceeds the demo record size limit.")
    return raw


def read_record(table, journey_id):
    item = table.get_item(Key={"journey_id": journey_id},
                          ConsistentRead=True).get("Item")
    return item["journey_data"] if item else None


def compare_and_save(table, journey_id, old, record):
    """Commit only if no other process updated or deleted this exact record."""
    from botocore.exceptions import ClientError
    try:
        table.update_item(
            Key={"journey_id": journey_id},
            UpdateExpression="SET journey_data = :new",
            ConditionExpression="journey_data = :old",
            ExpressionAttributeValues={":old": old, ":new": encode(record)})
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def advance(record, now):
    record = copy.deepcopy(record)
    m = record["monitoring"]
    step = m["completed_steps"]
    result = evaluate_stage(m["snapshot"], step)
    previous = (m.get("latest") or {}).get("risk_status")
    current = result["risk_status"]
    result["alert_decision"] = decision(previous, result)
    result.setdefault("transfer_minutes", m["snapshot"]["transfer_minutes"])
    m["latest"] = result
    m["completed_steps"] = step + 1
    m["active"] = step + 1 < m.get("total_steps", len(LABELS))
    m["last_checked_at"] = now.isoformat()
    m["next_due_epoch"] = int(now.timestamp()) + STEP_SECONDS
    m["history"] = (m.get("history", []) + [{
        "stage": step + 1, "risk_status": current,
        "expected_margin": result["expected_margin"],
        "alert_decision": result["alert_decision"],
        "transfer_minutes": result["transfer_minutes"],
        "outgoing_freshness": result["outgoing_freshness"]["status"],
        "freshness": result["incoming_freshness"]["status"],
        "checked_at": now.isoformat()
    }])[-10:]
    record["updated_at"] = now.isoformat()
    record["assessment_count"] = record.get("assessment_count", 0) + 1
    alert = None
    if result["alert_decision"] not in ("unchanged", "initially_feasible"):
        message = f"Simulated replay: {current}. {result['reason']}"
        message += f" Allow {result['transfer_minutes']} min to change trains."
        if current == "Insufficient data":
            message += " Check both trains with the station before changing plans."
        else:
            message += f" Time left after transfer ranges from {result['lower_margin']} to {result['upper_margin']} min."
        choices = result["alternatives"]
        if choices and current in ("At risk", "Likely missed"):
            best = choices[0]
            message += (f" Alternative: {best['train_number']} {best['train_name']}, "
                        f"estimated departure {best['estimated_departure']}, "
                        f"{best['risk_status']}. Operation and seats unverified.")
        alert = {"alert_id": f"{m['run_id']}:{step + 1}", "previous_status": previous,
                 "current_status": current, "mode": "historical_simulation",
                 "message": message, "timestamp": now.isoformat(),
                 "notification_status": "pending"}
        record["alerts"] = (record.get("alerts", []) + [alert])[-50:]
    return record, alert


def publish(table, sns, topic, journey_id, alert):
    message_id = None
    try:
        if sns is None or not topic:
            status = "in_app_only"
        else:
            response = sns.publish(TopicArn=topic, Subject="FogRelay replay - " + alert["current_status"],
                                   Message=alert["message"] + "\nJourney: " + journey_id)
            message_id = response.get("MessageId")
            status = "published_to_sns"
    except Exception as exc:
        print("SNS error:", type(exc).__name__, flush=True)
        status = "sns_failed"
    # Write only the delivery metadata, preserving concurrent edits.
    for _ in range(3):
        old = read_record(table, journey_id)
        if old is None:
            break
        record = json.loads(old)
        match = next((a for a in record.get("alerts", [])
                      if a["alert_id"] == alert["alert_id"]), None)
        if match is None:
            break
        match["notification_status"] = status
        if message_id:
            match["sns_message_id"] = message_id
        if compare_and_save(table, journey_id, old, record):
            break
    return status


def run_one(table, sns, topic, journey_id, force=False):
    old = read_record(table, journey_id)
    if not old:
        return {"journey_id": journey_id, "status": "not_found"}
    record = json.loads(old)
    m = record.get("monitoring") or {}
    if not m.get("active"):
        return {"journey_id": journey_id, "status": "inactive"}
    if not force and time.time() < m["next_due_epoch"]:
        return {"journey_id": journey_id, "status": "not_due"}
    updated, alert = advance(record, datetime.now(timezone.utc))
    if not compare_and_save(table, journey_id, old, updated):
        return {"journey_id": journey_id, "status": "concurrent_change"}
    out = {"journey_id": journey_id, "status": "assessed",
           "stage": updated["monitoring"]["completed_steps"],
           "result": updated["monitoring"]["latest"],
           "active": updated["monitoring"]["active"]}
    if alert:
        out["notification_status"] = publish(table, sns, topic, journey_id, alert)
    return out


def clients():
    import boto3
    region = os.getenv("AWS_REGION", "ap-south-1")
    table = boto3.resource("dynamodb", region_name=region).Table(os.environ["FOGRELAY_DYNAMODB_TABLE"])
    topic = os.getenv("FOGRELAY_SNS_TOPIC_ARN")
    sns = boto3.client("sns", region_name=region) if topic else None
    return table, sns, topic


def lambda_handler(event, context):
    """EventBridge will invoke this handler in the next phase."""
    table, sns, topic = clients()
    if event.get("journey_id"):  # optional targeted console test
        return run_one(table, sns, topic, event["journey_id"])
    options = {"ProjectionExpression": "journey_id"}
    counts = {"assessed": 0, "skipped": 0, "errors": 0}
    while True:
        response = table.scan(**options)
        for item in response.get("Items", []):
            if context and context.get_remaining_time_in_millis() < 2000:
                print(json.dumps(counts), flush=True)
                return counts
            try:
                result = run_one(table, sns, topic, item["journey_id"])
                if result["status"] == "assessed":
                    counts["assessed"] += 1
                    print(json.dumps(result), flush=True)
                else:
                    counts["skipped"] += 1
            except Exception as exc:
                counts["errors"] += 1
                print("Worker error", item["journey_id"], type(exc).__name__, flush=True)
        key = response.get("LastEvaluatedKey")
        if not key:
            break
        options["ExclusiveStartKey"] = key
    print(json.dumps(counts), flush=True)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="FogRelay local worker test")
    parser.add_argument("--journey-id", required=True)
    parser.add_argument("--force", action="store_true",
                        help="Advance one stage immediately for local testing only")
    args = parser.parse_args()
    print(json.dumps(run_one(*clients(), args.journey_id, args.force), indent=2))
