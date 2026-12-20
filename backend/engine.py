
import pandas as pd
import numpy as np
import requests
import json

from pathlib import Path
from functools import lru_cache

DATA_DIR = Path(__file__).resolve().parent / "data"

station_directory = pd.read_csv(
    DATA_DIR / "stations.csv",
    dtype={"station_code": str}
)

train_routes = pd.read_parquet(
    DATA_DIR / "train_routes.parquet"
)

replay_schedule = pd.read_parquet(
    DATA_DIR / "replay_schedule.parquet"
)

arrival_profiles = pd.read_parquet(
    DATA_DIR / "arrival_profiles.parquet"
)

departure_profiles = pd.read_parquet(
    DATA_DIR / "departure_profiles.parquet"
)

arrival_index = arrival_profiles.set_index([
    "train_number", "station_code", "seq"
])

departure_index = departure_profiles.set_index([
    "train_number", "station_code", "seq"
])

MINIMUM_SAMPLES = 5

RECOVERY_COLUMNS = ['train_number', 'train_name', 'start_date', 'connecting_station', 'destination_station', 'scheduled_departure', 'estimated_departure', 'scheduled_destination_arrival', 'estimated_destination_arrival', 'earliest_destination_arrival', 'latest_destination_arrival', 'expected_margin', 'lower_margin', 'upper_margin', 'risk_status', 'departure_samples', 'destination_samples', 'reason']

STATION_CITIES = {'CNB': 'Kanpur', 'NDLS': 'New Delhi', 'DLI': 'Delhi', 'LKO': 'Lucknow', 'PRYJ': 'Prayagraj', 'AGC': 'Agra', 'BPL': 'Bhopal', 'SC': 'Secunderabad', 'HYB': 'Hyderabad', 'BZA': 'Vijayawada', 'MAS': 'Chennai', 'UMB': 'Ambala', 'LDH': 'Ludhiana', 'PNBE': 'Patna'}


def search_trains(station_code):

    station_code = station_code.strip().upper()

    results = train_routes[
        train_routes["station_code"] == station_code
    ]

    return results[[
        "train_number",
        "train_name",
        "station_code",
        "scheduled_arrival",
        "scheduled_departure"
    ]].reset_index(drop=True)


def get_train_route(train_number):

    train_number = str(train_number).zfill(5)

    return train_routes[
        train_routes["train_number"] == train_number
    ].sort_values("seq")


def search_direct_trains(source, destination):

    source = source.strip().upper()
    destination = destination.strip().upper()

    source_trains = train_routes[
        train_routes["station_code"] == source
    ]

    destination_trains = train_routes[
        train_routes["station_code"] == destination
    ]

    common = source_trains.merge(
        destination_trains,
        on="train_number",
        suffixes=("_source", "_destination")
    )

    return common[
        (common["seq_source"] < common["seq_destination"]) &
        common["scheduled_departure_source"].notna() &
        common["scheduled_arrival_destination"].notna()
    ]


def get_delay_profile(
    train_number,
    station_code,
    seq,
    event_type="arrival"
):

    train_number = str(train_number).zfill(5)
    station_code = station_code.strip().upper()

    if event_type == "arrival":
        profiles = arrival_index

    elif event_type == "departure":
        profiles = departure_index

    else:
        raise ValueError("Invalid event type")

    key = (train_number, station_code, int(seq))

    if key not in profiles.index:
        return None

    profile = profiles.loc[key]

    return {
        "train_number": train_number,
        "station_code": station_code,
        "event_type": event_type,
        "sample_count": int(profile["sample_count"]),
        "mean_delay": float(profile["mean_delay"]),
        "p10": float(profile["p10_delay"]),
        "p50": float(profile["p50_delay"]),
        "p90": float(profile["p90_delay"]),
        "sample_support": profile["sample_support"]
    }


def calculate_transfer_buffer(
    base_minutes=15,
    luggage=False,
    mobility_assistance=False,
    platform_unknown=True
):

    if base_minutes <= 0:
        raise ValueError("Transfer time must be positive.")

    buffer = base_minutes

    breakdown = {
        "base_transfer": base_minutes
    }

    if luggage:
        buffer += 5
        breakdown["luggage"] = 5

    if mobility_assistance:
        buffer += 10
        breakdown["mobility_assistance"] = 10

    if platform_unknown:
        buffer += 5
        breakdown["unknown_platform"] = 5

    return {
        "required_transfer_minutes": buffer,
        "breakdown": breakdown
    }


def to_ist(value):

    timestamp = pd.Timestamp(value)

    if pd.isna(timestamp):
        raise ValueError("Invalid timestamp")

    if timestamp.tzinfo is None:
        return timestamp.tz_localize("Asia/Kolkata")

    return timestamp.tz_convert("Asia/Kolkata")


def assess_data_freshness(
    last_updated,
    assessment_time=None
):

    if last_updated is None:
        return {
            "status": "Unavailable",
            "age_minutes": None,
            "usable": False
        }

    now = (
        pd.Timestamp.now(tz="Asia/Kolkata")
        if assessment_time is None
        else to_ist(assessment_time)
    )

    updated = to_ist(last_updated)

    age = (now - updated).total_seconds() / 60

    if age < 0:
        return {
            "status": "Invalid timestamp",
            "age_minutes": age,
            "usable": False
        }

    if age <= 10:
        status = "Fresh"

    elif age <= 30:
        status = "Aging"

    elif age <= 60:
        status = "Stale"

    else:
        status = "Expired"

    return {
        "status": status,
        "age_minutes": round(age, 2),
        "usable": age <= 60
    }


def estimate_delay_interval(
    profile,
    mode="historical",
    current_delay=None,
    last_updated=None,
    assessment_time=None
):

    if profile is None:
        return None

    if profile["sample_count"] < MINIMUM_SAMPLES:
        return None

    p10 = profile["p10"]
    p50 = profile["p50"]
    p90 = profile["p90"]

    if mode == "historical":

        return {
            "estimated_delay": p50,
            "lower_delay": p10,
            "upper_delay": p90,
            "source": "Historical profile"
        }

    if mode != "current":
        raise ValueError("Invalid assessment mode.")

    if current_delay is None:
        return None

    if not np.isfinite(current_delay):
        return None

    freshness = assess_data_freshness(
        last_updated,
        assessment_time
    )

    if not freshness["usable"]:
        return None

    age = freshness["age_minutes"]

    freshness_penalty = max(0, age - 10) * 0.5

    lower_spread = max(5, p50 - p10)
    upper_spread = max(5, p90 - p50)

    return {
        "estimated_delay": current_delay,
        "lower_delay": (
            current_delay
            - lower_spread
            - freshness_penalty
        ),
        "upper_delay": (
            current_delay
            + upper_spread
            + freshness_penalty
        ),
        "source": "Current estimate + historical variability",
        "freshness": freshness["status"]
    }


def classify_connection(lower_margin, upper_margin):

    if lower_margin is None or upper_margin is None:
        return "Insufficient data"

    if not np.isfinite([lower_margin, upper_margin]).all():
        return "Insufficient data"

    if lower_margin > upper_margin:
        raise ValueError("Invalid margin interval")

    if upper_margin < 0:
        return "Likely missed"

    if lower_margin > 0:
        return "Likely feasible"

    return "At risk"


def assess_connection(
    scheduled_arrival,
    scheduled_departure,
    arrival_interval,
    departure_interval,
    transfer_minutes
):

    if arrival_interval is None or departure_interval is None:

        return {
            "risk_status": "Insufficient data",
            "reason": "Reliable delay estimates are unavailable."
        }

    if transfer_minutes <= 0:
        raise ValueError("Invalid transfer time.")

    arrival = to_ist(scheduled_arrival)
    departure = to_ist(scheduled_departure)

    def add_delay(timestamp, minutes):
        return timestamp + pd.Timedelta(minutes=minutes)

    arrival_expected = add_delay(
        arrival, arrival_interval["estimated_delay"]
    )

    arrival_earliest = add_delay(
        arrival, arrival_interval["lower_delay"]
    )

    arrival_latest = add_delay(
        arrival, arrival_interval["upper_delay"]
    )

    departure_expected = add_delay(
        departure, departure_interval["estimated_delay"]
    )

    departure_earliest = add_delay(
        departure, departure_interval["lower_delay"]
    )

    departure_latest = add_delay(
        departure, departure_interval["upper_delay"]
    )

    def margin(departure_time, arrival_time):

        return (
            (departure_time - arrival_time)
            .total_seconds() / 60
        ) - transfer_minutes

    expected_margin = margin(
        departure_expected, arrival_expected
    )

    lower_margin = margin(
        departure_earliest, arrival_latest
    )

    upper_margin = margin(
        departure_latest, arrival_earliest
    )

    status = classify_connection(
        lower_margin,
        upper_margin
    )

    explanations = {
        "Likely feasible":
            "The estimated margin remains positive across the interval.",

        "At risk":
            "The margin interval includes zero, so the connection may be missed.",

        "Likely missed":
            "Even the optimistic transfer margin is negative.",

        "Insufficient data":
            "Available information is insufficient."
    }

    return {
        "risk_status": status,

        "scheduled_arrival": arrival.isoformat(),

        "scheduled_departure": departure.isoformat(),

        "estimated_arrival": arrival_expected.isoformat(),

        "estimated_departure": departure_expected.isoformat(),

        "transfer_minutes": transfer_minutes,

        "expected_margin": round(expected_margin, 2),

        "lower_margin": round(lower_margin, 2),

        "upper_margin": round(upper_margin, 2),

        "arrival_data_source": arrival_interval["source"],

        "departure_data_source": departure_interval["source"],

        "reason": explanations[status]
    }


def find_alternative_trains(
    connecting_station,
    destination_station,
    assessment_time,
    search_hours=24,
    excluded_runs=None,
    known_cancelled_runs=None,
    schedule=None
):

    connecting_station = connecting_station.strip().upper()
    destination_station = destination_station.strip().upper()

    if connecting_station == destination_station:
        raise ValueError(
            "Connecting station and destination must differ."
        )

    if search_hours <= 0:
        raise ValueError("Search duration must be positive.")

    assessment_time = to_ist(assessment_time)

    search_end = assessment_time + pd.Timedelta(
        hours=search_hours
    )

    timetable = (
        replay_schedule if schedule is None else schedule
    )

    excluded_runs = set(excluded_runs or [])

    known_cancelled_runs = set(
        known_cancelled_runs or []
    )

    # Trains departing from the connecting station
    boarding_stops = timetable[
        (timetable["station_code"] == connecting_station) &
        (timetable["scheduled_departure"] >= assessment_time) &
        (timetable["scheduled_departure"] <= search_end)
    ][[
        "train_number",
        "train_name",
        "start_date",
        "seq",
        "scheduled_departure"
    ]].rename(columns={
        "seq": "boarding_seq"
    })

    # Trains reaching the final destination
    destination_stops = timetable[
        (timetable["station_code"] == destination_station) &
        timetable["scheduled_arrival"].notna()
    ][[
        "train_number",
        "start_date",
        "seq",
        "scheduled_arrival"
    ]].rename(columns={
        "seq": "destination_seq"
    })

    # Match stops belonging to the same train run
    alternatives = boarding_stops.merge(
        destination_stops,
        on=["train_number", "start_date"],
        how="inner"
    )

    # Ensure the train travels in the correct direction
    alternatives = alternatives[
        (alternatives["boarding_seq"] <
         alternatives["destination_seq"]) &

        (alternatives["scheduled_departure"] <
         alternatives["scheduled_arrival"])
    ].copy()

    # Exclude original connection and known cancellations
    blocked_runs = excluded_runs | known_cancelled_runs

    if blocked_runs:

        run_keys = alternatives[
            ["train_number", "start_date"]
        ].apply(tuple, axis=1)

        alternatives = alternatives[
            ~run_keys.isin(blocked_runs)
        ]

    alternatives["connecting_station"] = connecting_station
    alternatives["destination_station"] = destination_station

    alternatives["scheduled_travel_minutes"] = (
        alternatives["scheduled_arrival"] -
        alternatives["scheduled_departure"]
    ).dt.total_seconds() / 60

    return alternatives.sort_values(
        "scheduled_departure"
    ).reset_index(drop=True)


def estimate_destination_arrival(
    train_number,
    destination_station,
    destination_seq,
    scheduled_arrival
):

    profile = get_delay_profile(
        train_number=train_number,
        station_code=destination_station,
        seq=destination_seq,
        event_type="arrival"
    )

    interval = estimate_delay_interval(
        profile,
        mode="historical"
    )

    if interval is None:
        return {
            "estimated_arrival": None,
            "earliest_arrival": None,
            "latest_arrival": None,
            "sample_count": (
                profile["sample_count"]
                if profile else 0
            ),
            "source": "Insufficient historical data"
        }

    scheduled_arrival = to_ist(scheduled_arrival)

    estimated_arrival = scheduled_arrival + pd.Timedelta(
        minutes=interval["estimated_delay"]
    )

    earliest_arrival = scheduled_arrival + pd.Timedelta(
        minutes=interval["lower_delay"]
    )

    latest_arrival = scheduled_arrival + pd.Timedelta(
        minutes=interval["upper_delay"]
    )

    return {
        "estimated_arrival": estimated_arrival.isoformat(),

        "earliest_arrival": earliest_arrival.isoformat(),

        "latest_arrival": latest_arrival.isoformat(),

        "sample_count": profile["sample_count"],

        "source": "Historical delay profile"
    }


def evaluate_alternatives(
    alternatives,
    incoming_scheduled_arrival,
    incoming_interval,
    transfer_minutes
):

    results = []

    for _, train in alternatives.iterrows():

        # Retrieve historical departure delay statistics
        profile = get_delay_profile(
            train_number=train["train_number"],
            station_code=train["connecting_station"],
            seq=train["boarding_seq"],
            event_type="departure"
        )

        alternative_interval = estimate_delay_interval(
            profile,
            mode="historical"
        )

        # Check whether the alternative can be caught
        risk = assess_connection(
            scheduled_arrival=incoming_scheduled_arrival,
            scheduled_departure=train["scheduled_departure"],
            arrival_interval=incoming_interval,
            departure_interval=alternative_interval,
            transfer_minutes=transfer_minutes
        )

        # Estimate arrival at the final destination
        destination = estimate_destination_arrival(
            train_number=train["train_number"],
            destination_station=train["destination_station"],
            destination_seq=train["destination_seq"],
            scheduled_arrival=train["scheduled_arrival"]
        )

        estimated_departure = risk.get("estimated_departure")

        # Reject inconsistent independent ETA estimates
        if (
            estimated_departure is not None and
            destination["estimated_arrival"] is not None and
            to_ist(destination["estimated_arrival"]) <
            to_ist(estimated_departure)
        ):
            destination["estimated_arrival"] = None
            destination["earliest_arrival"] = None
            destination["latest_arrival"] = None

        results.append({

            "train_number": train["train_number"],

            "train_name": train["train_name"],

            "start_date": train["start_date"],

            "connecting_station":
                train["connecting_station"],

            "destination_station":
                train["destination_station"],

            "scheduled_departure":
                train["scheduled_departure"].isoformat(),

            "estimated_departure":
                estimated_departure,

            "scheduled_destination_arrival":
                train["scheduled_arrival"].isoformat(),

            "estimated_destination_arrival":
                destination["estimated_arrival"],

            "earliest_destination_arrival":
                destination["earliest_arrival"],

            "latest_destination_arrival":
                destination["latest_arrival"],

            "expected_margin":
                risk.get("expected_margin"),

            "lower_margin":
                risk.get("lower_margin"),

            "upper_margin":
                risk.get("upper_margin"),

            "risk_status":
                risk["risk_status"],

            "departure_samples":
                profile["sample_count"] if profile else 0,

            "destination_samples":
                destination["sample_count"],

            "reason":
                risk["reason"]
        })

    return pd.DataFrame(
        results,
        columns=RECOVERY_COLUMNS
    )


def rank_alternatives(evaluated_alternatives):

    ranked = evaluated_alternatives.copy()

    risk_priority = {
        "Likely feasible": 0,
        "At risk": 1,
        "Insufficient data": 2,
        "Likely missed": 3
    }

    ranked["risk_priority"] = (
        ranked["risk_status"].map(risk_priority)
    )

    ranked["destination_eta_sort"] = pd.to_datetime(
        ranked["estimated_destination_arrival"],
        errors="coerce",
        utc=True
    )

    ranked["historical_support"] = ranked[[
        "departure_samples",
        "destination_samples"
    ]].min(axis=1)

    ranked = ranked.sort_values(
        by=[
            "risk_priority",
            "destination_eta_sort",
            "lower_margin",
            "historical_support"
        ],
        ascending=[
            True,
            True,
            False,
            False
        ],
        na_position="last"
    ).reset_index(drop=True)

    ranked["recommendation"] = ranked[
        "risk_status"
    ].map({

        "Likely feasible": "Recommended",

        "At risk": "Backup option",

        "Likely missed": "Not recommended",

        "Insufficient data": "Requires verification"
    })

    # Do not recommend missed or unassessed connections
    recommendable = ranked["risk_status"].isin([
        "Likely feasible",
        "At risk"
    ])

    ranked["rank"] = pd.Series(
        pd.NA,
        index=ranked.index,
        dtype="Int64"
    )

    ranked.loc[recommendable, "rank"] = range(
        1,
        int(recommendable.sum()) + 1
    )

    return ranked.drop(
        columns=["destination_eta_sort"]
    )


def generate_recovery_explanation(train):

    status = train["risk_status"]

    if status == "Likely feasible":

        explanation = (
            f"{train['train_name']} is a suitable alternative "
            f"because its estimated transfer-margin interval "
            f"remains positive "
            f"({train['lower_margin']} to "
            f"{train['upper_margin']} minutes)."
        )

    elif status == "At risk":

        explanation = (
            f"{train['train_name']} is a backup option, "
            f"but its estimated transfer-margin interval "
            f"includes zero."
        )

    elif status == "Likely missed":

        explanation = (
            f"{train['train_name']} is unlikely to be caught "
            f"because even its optimistic transfer margin "
            f"is negative."
        )

    else:

        explanation = (
            f"Insufficient historical information is available "
            f"to assess {train['train_name']} reliably."
        )

    if pd.notna(train["estimated_destination_arrival"]):

        arrival = to_ist(
            train["estimated_destination_arrival"]
        )

        explanation += (
            f" Estimated destination arrival: "
            f"{arrival.strftime('%d %b, %I:%M %p')}."
        )

    else:

        explanation += (
            " Estimated destination arrival is unavailable."
        )

    explanation += (
        " Based on historical replay; current operation "
        "and seat availability are not verified."
    )

    return explanation


def recover_journey(
    connecting_station,
    destination_station,
    incoming_scheduled_arrival,
    incoming_interval,
    transfer_minutes,
    assessment_time,
    search_hours=24,
    max_results=5,
    excluded_runs=None,
    known_cancelled_runs=None
):

    if transfer_minutes <= 0:
        raise ValueError("Transfer time must be positive.")

    if max_results <= 0:
        raise ValueError("Maximum results must be positive.")

    # Step 1: Find alternatives
    alternatives = find_alternative_trains(
        connecting_station=connecting_station,
        destination_station=destination_station,
        assessment_time=assessment_time,
        search_hours=search_hours,
        excluded_runs=excluded_runs,
        known_cancelled_runs=known_cancelled_runs
    )

    # Step 2: Evaluate connection risk
    evaluated = evaluate_alternatives(
        alternatives=alternatives,
        incoming_scheduled_arrival=incoming_scheduled_arrival,
        incoming_interval=incoming_interval,
        transfer_minutes=transfer_minutes
    )

    # Step 3: Rank alternatives
    ranked = rank_alternatives(evaluated)

    # Step 4: Generate explanations
    if not ranked.empty:

        ranked["explanation"] = ranked.apply(
            generate_recovery_explanation,
            axis=1
        )

    else:

        ranked["explanation"] = pd.Series(
            dtype="object"
        )

    # Step 5: Separate different categories
    recommended = ranked[
        ranked["risk_status"] == "Likely feasible"
    ]

    backup_options = ranked[
        ranked["risk_status"] == "At risk"
    ]

    unassessed = ranked[
        ranked["risk_status"] == "Insufficient data"
    ]

    missed = ranked[
        ranked["risk_status"] == "Likely missed"
    ]

    if not recommended.empty:

        message = "Historically feasible alternatives found."

    elif not backup_options.empty:

        message = (
            "No clearly feasible alternatives found. "
            "Review uncertain backup options."
        )

    elif not unassessed.empty:

        message = (
            "Available alternatives require additional "
            "railway information."
        )

    else:

        message = (
            "No feasible alternatives found within "
            "the selected search window."
        )

    return {

        "mode": "historical_replay",

        "connecting_station": connecting_station,

        "destination_station": destination_station,

        "total_alternatives": len(ranked),

        "feasible_count": len(recommended),

        "backup_count": len(backup_options),

        "insufficient_data_count": len(unassessed),

        "likely_missed_count": len(missed),

        "message": message,

        "recommended": recommended.head(max_results),

        "backup_options": backup_options.head(max_results),

        "requires_verification": unassessed,

        "all_alternatives": ranked
    }


@lru_cache(maxsize=100)
def get_station_coordinates(station_code):

    station_code = station_code.strip().upper()

    city = STATION_CITIES.get(station_code)

    if city is None:
        return None

    url = "https://geocoding-api.open-meteo.com/v1/search"

    params = {
        "name": city,
        "count": 1,
        "countryCode": "IN",
        "language": "en",
        "format": "json"
    }

    try:

        response = requests.get(
            url,
            params=params,
            timeout=10
        )

        response.raise_for_status()

        results = response.json().get("results", [])

        if not results:
            return None

        location = results[0]

        return {
            "station_code": station_code,
            "city": city,
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "location_type": "Approximate city location"
        }

    except (requests.RequestException, ValueError, KeyError):
        return None


def get_station_weather(station_code):

    location = get_station_coordinates(station_code)

    if location is None:

        return {
            "available": False,
            "reason": "Station location unavailable"
        }

    url = "https://api.open-meteo.com/v1/forecast"

    variables = [
        "temperature_2m",
        "relative_humidity_2m",
        "weather_code",
        "visibility"
    ]

    params = {
        "latitude": location["latitude"],
        "longitude": location["longitude"],
        "current": ",".join(variables),
        "timezone": "Asia/Kolkata"
    }

    try:

        response = requests.get(
            url,
            params=params,
            timeout=15
        )

        # Retry without visibility if unsupported
        if response.status_code == 400:

            params["current"] = ",".join(variables[:-1])

            response = requests.get(
                url,
                params=params,
                timeout=15
            )

        response.raise_for_status()

        weather = response.json().get("current", {})

        if not weather:

            return {
                "available": False,
                "reason": "Weather information unavailable"
            }

        return {
            "available": True,

            "station_code": station_code,

            "city": location["city"],

            "temperature":
                weather.get("temperature_2m"),

            "humidity":
                weather.get("relative_humidity_2m"),

            "visibility_meters":
                weather.get("visibility"),

            "weather_code":
                weather.get("weather_code"),

            "weather_valid_time":
                weather.get("time"),

            "fetched_at":
                pd.Timestamp.now(
                    tz="Asia/Kolkata"
                ).isoformat(),

            "source": "Open-Meteo weather model"
        }

    except (requests.RequestException, ValueError) as error:

        return {
            "available": False,
            "reason": str(error)
        }


def assess_weather_context(weather):

    if not weather.get("available"):

        return {
            "condition": "Weather unavailable",
            "advisory": "Weather-related uncertainty cannot be assessed."
        }

    visibility = weather.get("visibility_meters")

    weather_code = weather.get("weather_code")

    fog_detected = weather_code in [45, 48]

    if visibility is not None and visibility < 1000:

        condition = "Low visibility"

        advisory = (
            "Low visibility near the connecting station. "
            "Monitor railway updates closely."
        )

    elif fog_detected:

        condition = "Fog indicated"

        advisory = (
            "Weather model indicates fog near the station."
        )

    elif visibility is None:

        condition = "Visibility unavailable"

        advisory = (
            "Visibility cannot currently be assessed."
        )

    else:

        condition = "No low-visibility warning"

        advisory = (
            "The available weather data does not indicate "
            "low visibility at this location."
        )

    return {
        "condition": condition,
        "fog_indicated": fog_detected,
        "visibility_meters": visibility,
        "advisory": advisory
    }


def create_train_update(
    train_number,
    station_code,
    seq,
    scheduled_time,
    estimated_delay,
    last_updated,
    source="Manual entry",
    status="unknown"
):

    if source not in [
        "Manual entry",
        "Historical simulation"
    ]:

        raise ValueError(
            "Live railway provider is not configured."
        )

    return {
        "train_number": str(train_number).zfill(5),

        "station_code": station_code.strip().upper(),

        "seq": int(seq),

        "scheduled_time": to_ist(
            scheduled_time
        ).isoformat(),

        "estimated_delay": estimated_delay,

        "last_updated": (
            to_ist(last_updated).isoformat()
            if last_updated is not None
            else None
        ),

        "source": source,

        "status": status
    }


def assess_updated_journey(
    incoming,
    outgoing,
    transfer_minutes,
    assessment_time=None
):

    if incoming["station_code"] != outgoing["station_code"]:

        raise ValueError(
            "Both trains must use the same connecting station."
        )

    incoming_freshness = assess_data_freshness(
        incoming["last_updated"],
        assessment_time
    )

    outgoing_freshness = assess_data_freshness(
        outgoing["last_updated"],
        assessment_time
    )

    if not (
        incoming_freshness["usable"] and
        outgoing_freshness["usable"]
    ):

        return {
            "risk_status": "Insufficient data",
            "reason": "One or both railway updates are unavailable or expired.",
            "incoming_freshness": incoming_freshness,
            "outgoing_freshness": outgoing_freshness
        }

    if (
        incoming["status"] == "cancelled" or
        outgoing["status"] == "cancelled"
    ):

        return {
            "risk_status": "Likely missed",
            "reason": "A train is marked cancelled in the supplied update."
        }

    arrival_profile = get_delay_profile(
        incoming["train_number"],
        incoming["station_code"],
        incoming["seq"],
        event_type="arrival"
    )

    departure_profile = get_delay_profile(
        outgoing["train_number"],
        outgoing["station_code"],
        outgoing["seq"],
        event_type="departure"
    )

    arrival_interval = estimate_delay_interval(
        profile=arrival_profile,
        mode="current",
        current_delay=incoming["estimated_delay"],
        last_updated=incoming["last_updated"],
        assessment_time=assessment_time
    )

    departure_interval = estimate_delay_interval(
        profile=departure_profile,
        mode="current",
        current_delay=outgoing["estimated_delay"],
        last_updated=outgoing["last_updated"],
        assessment_time=assessment_time
    )

    result = assess_connection(
        scheduled_arrival=incoming["scheduled_time"],
        scheduled_departure=outgoing["scheduled_time"],
        arrival_interval=arrival_interval,
        departure_interval=departure_interval,
        transfer_minutes=transfer_minutes
    )

    result["incoming_freshness"] = incoming_freshness

    result["outgoing_freshness"] = outgoing_freshness

    result["incoming_update_source"] = incoming["source"]

    result["outgoing_update_source"] = outgoing["source"]

    return result
