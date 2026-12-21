import json
import os
from moto import mock_aws
import boto3

@mock_aws
def test_demo():
    os.environ["AWS_REGION"] = "ap-south-1"
    os.environ["FOGRELAY_DYNAMODB_TABLE"] = "FogRelayJourneys"
    region = os.environ["AWS_REGION"]
    ddb = boto3.resource("dynamodb", region_name=region)
    table = ddb.create_table(TableName="FogRelayJourneys",
                             KeySchema=[{"AttributeName": "journey_id", "KeyType": "HASH"}],
                             AttributeDefinitions=[{"AttributeName": "journey_id", "AttributeType": "S"}],
                             BillingMode="PAY_PER_REQUEST")
    sns = boto3.client("sns", region_name=region)
    topic = sns.create_topic(Name="FogRelayAlerts")["TopicArn"]
    os.environ["FOGRELAY_SNS_TOPIC_ARN"] = topic
    import app as backend
    from monitor_api import register_monitor_routes
    from monitor_engine import run_one, read_record, evaluate_stage, current_interval, assess, parse_time
    from datetime import timedelta
    client = backend.app.test_client()
    body = {"mode":"historical_replay", "connecting_station":"CNB",
            "destination_station":"NDLS", "incoming":{"train_number":"15206","start_date":"2026-12-15","seq":19},
            "outgoing":{"train_number":"22415","start_date":"2026-12-16","seq":3},
            "transfer":{"base_minutes":20,"platform_unknown":False}}
    response = client.post("/api/journeys", json=body)
    assert response.status_code == 201, response.get_data(as_text=True)
    jid = response.json["journey"]["journey_id"]
    path = f"/api/journeys/{jid}/monitor"
    response = client.post(path+"/start")
    assert response.status_code == 201, response.get_data(as_text=True)
    print("Snapshot prepared:", response.json["monitoring"]["candidate_count"], "supported candidates")
    assert client.post(path+"/start").status_code == 409
    assert client.post(f"/api/journeys/{jid}/refresh").status_code == 409
    snap = json.loads(read_record(table,jid))["monitoring"]["snapshot"]
    for i in range(4):
        r = evaluate_stage(snap,i)
        t = parse_time(r["replay_time"])
        ap,dp = snap["arrival_profile"],snap["departure_profile"]
        ain = backend.engine.estimate_delay_interval(ap,mode="current",
            current_delay=r["incoming_estimated_delay"],
            last_updated=r["incoming_last_updated"],assessment_time=r["replay_time"])
        bout = backend.engine.estimate_delay_interval(dp,mode="current",
            current_delay=r["outgoing_estimated_delay"],last_updated=t.isoformat(),assessment_time=t.isoformat())
        ref=backend.engine.assess_connection(snap["arrival"],snap["departure"],ain,bout,snap["transfer_minutes"])
        assert r["risk_status"]==ref["risk_status"]
        if ain is not None and bout is not None:
            for k in ("expected_margin","lower_margin","upper_margin"): assert abs(r[k]-ref[k])<0.01,(k,r,ref)
    outputs=[]
    for i in range(4):
        r=run_one(table,sns,topic,jid,force=(i>0))
        assert r["status"]=="assessed",r
        outputs.append(r["result"]["risk_status"])
        print("Stage",r["stage"],r["result"]["risk_status"],
              "age",r["result"]["incoming_freshness"]["age_minutes"],
              "margin",r["result"]["expected_margin"],
              "alternative",[(x["train_number"],x["risk_status"]) for x in r["result"]["alternatives"]][:1],
              "notification",r.get("notification_status"))
        if i==0:
            assert run_one(table,sns,topic,jid)["status"]=="not_due"
    assert outputs==["Likely feasible","At risk","Likely missed","Insufficient data"],outputs
    assert run_one(table,sns,topic,jid,force=True)["status"]=="inactive"
    j=json.loads(read_record(table,jid))
    assert len(j["alerts"])==3
    assert all(a["notification_status"]=="published_to_sns" for a in j["alerts"])
    assert client.get(path).json["monitoring"]["completed_steps"]==4
    assert client.post(path+"/start").status_code==201
    assert client.post(path+"/stop").status_code==200
    assert run_one(table,sns,topic,jid,force=True)["status"]=="inactive"
    demo = json.loads((__import__("pathlib").Path(__file__).with_name("example.json")).read_text())
    response = client.post("/api/replay/preview", json=demo)
    assert response.status_code == 200, response.get_data(as_text=True)
    results = response.json["results"]
    print([(item["risk_status"],item["alert_decision"],item["expected_margin"]) for item in results])
    assert results[0]["risk_status"] == "Likely feasible"
    assert results[1]["risk_status"] == "At risk"
    assert results[1]["expected_margin"] == results[0]["expected_margin"] - 20
    assert results[2]["alert_decision"] == "unchanged"
    assert results[3]["outgoing_freshness"]["status"] == "Expired"
    assert results[3]["risk_status"] == "Insufficient data"
    assert results[4]["alert_decision"] == "recovered"
    assert client.post(path+"/start",json={"observations":demo["observations"]}).status_code == 201
    for expected in results:
        real = run_one(table,sns,topic,jid,force=True)
        assert real["result"] == expected
        assert ("notification_status" in real) == (expected["alert_decision"] not in {"unchanged","initially_feasible"})
    assert not real["active"]
    print("PASS: real engine parity, replay lifecycle, alternative ranking, simulated SNS, due guard, stop.")

if __name__ == "__main__":
    test_demo()
