"""Shared state: updates, failures, snapshot shape, and stale handling."""
from conftest import SHUNT, fill


def test_snapshot_has_every_source_with_timestamp_and_stale_flag(store):
    snap = store.snapshot()
    assert snap["schema_version"] == 1
    assert snap["mode"] == "mock"
    assert snap["generated_at"]
    assert set(snap["sources"]) == {"shunt", "mppt", "gps", "stream"}
    for source in snap["sources"].values():
        assert {"status", "stale", "updated_at", "age_s", "error", "data"} <= set(source)
    assert "alternator" in snap["estimates"]


def test_source_that_never_reported_is_waiting_and_stale(store):
    shunt = store.snapshot()["sources"]["shunt"]
    assert shunt["status"] == "waiting"
    assert shunt["stale"] is True
    assert shunt["data"] is None
    assert shunt["updated_at"] is None


def test_update_makes_source_fresh(store):
    store.update("shunt", SHUNT)
    shunt = store.snapshot()["sources"]["shunt"]
    assert shunt["status"] == "ok"
    assert shunt["stale"] is False
    assert shunt["age_s"] == 0
    assert shunt["data"]["soc_pct"] == 82.4


def test_source_goes_stale_after_its_threshold(store, clock):
    store.update("shunt", SHUNT)
    clock.advance(60)
    assert store.snapshot()["sources"]["shunt"]["stale"] is False  # exactly at the limit
    clock.advance(1)
    shunt = store.snapshot()["sources"]["shunt"]
    assert shunt["stale"] is True
    assert shunt["status"] == "stale"
    assert shunt["age_s"] == 61


def test_thresholds_are_per_source(store, clock):
    fill(store)
    clock.advance(100)
    sources = store.snapshot()["sources"]
    assert sources["shunt"]["stale"] and sources["mppt"]["stale"]
    assert not sources["gps"]["stale"] and not sources["stream"]["stale"]


def test_stale_source_keeps_its_last_data(store, clock):
    store.update("shunt", SHUNT)
    clock.advance(600)
    shunt = store.snapshot()["sources"]["shunt"]
    assert shunt["stale"] is True
    assert shunt["data"]["soc_pct"] == 82.4


def test_failure_keeps_data_and_records_error_but_not_freshness(store, clock):
    store.update("gps", {"fix": True, "lat": -44.0, "lon": 170.4, "alt_m": 700.0})
    clock.advance(130)
    store.fail("gps", "ConnectError: refused")
    gps = store.snapshot()["sources"]["gps"]
    assert gps["error"] == "ConnectError: refused"
    assert gps["data"]["lat"] == -44.0
    assert gps["stale"] is True  # a failure does not refresh the timestamp


def test_success_after_failure_clears_error(store):
    store.fail("gps", "boom")
    store.update("gps", {"fix": False, "lat": None, "lon": None, "alt_m": None})
    gps = store.snapshot()["sources"]["gps"]
    assert gps["error"] is None and gps["status"] == "ok"


def test_failing_source_does_not_affect_others(store, clock):
    fill(store)
    clock.advance(30)
    store.fail("mppt", "no adverts")
    store.update("shunt", SHUNT)
    sources = store.snapshot()["sources"]
    assert sources["shunt"]["error"] is None and not sources["shunt"]["stale"]


def test_disabled_source(clock):
    from van_display.state import StateStore

    store = StateStore({"shunt": 60, "mppt": 60}, enabled={"mppt": False}, clock=clock)
    assert store.snapshot()["sources"]["mppt"]["status"] == "disabled"


def test_version_increments_on_every_write(store):
    v = store.version
    store.update("shunt", SHUNT)
    store.fail("shunt", "x")
    assert store.version == v + 2
