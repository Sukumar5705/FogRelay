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


register_monitor_routes(sys.modules[__name__])

if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False
    )
