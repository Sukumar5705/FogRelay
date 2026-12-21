import pytest
from monitor_api import prepare_observations
from monitor_engine import current_interval, assess

@pytest.mark.parametrize("rows", [[], [{}], [{"minute":False}], [{"minute":0,"incoming":True}],
    [{"minute":1},{"minute":1}], [{"minute":2},{"minute":1}], [{"minute":181}],
    [{"minute":1,"outgoing":float("nan")}], [{"minute":1,"transfer":{}}]])
def test_invalid(rows):
    with pytest.raises(ValueError):
        prepare_observations(None, {"transfer_minutes":20}, rows)

def test_missing():
    s = {"transfer_minutes":20}
    prepare_observations(None,s,[{"minute":0,"incoming":5,"outgoing":0},
        {"minute":11,"incoming":None},{"minute":12}])
    assert "incoming" not in s["observations"][2]
    assert s["observations"][2]["outgoing"] == {"delay":0,"age":12}

def test_expiry_and_zero():
    p = {"sample_count":5,"p10":0,"p50":0,"p90":0}
    fresh = current_interval(p,0,10)
    assert current_interval(p,0,60)["upper_delay"] > fresh["upper_delay"]
    assert current_interval(p,0,61) is None
    for transfer in (10,30):
        assert assess("2026-12-16T08:00:00+05:30","2026-12-16T08:20:00+05:30",
                      fresh,fresh,transfer)["risk_status"] == "At risk"
