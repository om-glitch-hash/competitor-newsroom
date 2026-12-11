"""Checks for the rules that decide what reaches the dashboard and alerts.
Run from the repo root: python scripts/test_fetch.py  (or pytest)."""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import yaml

import fetch

config = yaml.safe_load((fetch.ROOT / "companies.yaml").read_text(encoding="utf-8"))
for key in fetch.NOISE:
    fetch.NOISE[key] = [str(x) for x in (config.get("noise") or {}).get(key, [])]
fetch.HIGHLIGHT[:] = [c for c in config.get("highlight") or [] if c.get("name")]
GN = "news search (newsroom not indexed)"


def test_classify():
    assert fetch.classify("FDA approves Onapgo for Parkinson's")["flag"] == "regulatory"
    assert fetch.classify("Shareholders approved the merger")["flag"] == "deal"   # `except` skips regulatory
    assert fetch.classify("Topline results from Phase 3 trial")["flag"] == "readout"
    assert fetch.classify("Third quarter financial results") is None


def test_noise():
    assert fetch.is_noise("Amneal stock jumps 8% - MarketBeat", "MarketBeat", GN)
    assert fetch.is_noise("Amneal shares rise on volume", "", GN)
    assert not fetch.is_noise("Amneal shares rise after FDA approval", "", GN)        # keep_titles wins
    assert not fetch.is_noise("Amneal stock jumps 8%", "", "newsroom rss")           # own feed never filtered


def test_parse_date():
    assert fetch.parse_date("March 5, 2026").date().isoformat() == "2026-03-05"
    assert fetch.parse_date("05.03.2026").date().isoformat() == "2026-03-05"
    assert fetch.parse_date("soon") is None


def test_unsafe_links_dropped():
    entries = [{"title": "A", "link": "javascript:alert(1)"}, {"title": "B", "link": "https://x.com/b"}]
    items, _ = fetch.build_items({"name": "X"}, entries, {"feed": "f", "method": GN})
    assert [i["link"] for i in items] == ["", "https://x.com/b"]


def test_empty_configured_feed_falls_back():
    # A site that blocks GitHub's servers may answer with a valid but empty feed: that must not
    # count as working, or the Google News fallback never runs and the company's news goes missing.
    empty = b'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title></channel></rss>'
    real_get = fetch.get
    fetch.get = lambda url: SimpleNamespace(headers={"content-type": "application/rss+xml"}, content=empty)
    try:
        choice = fetch.discover({"name": "X", "rss": "https://x/feed", "site": None})
    finally:
        fetch.get = real_get
    assert choice["method"] != "rss (configured)"


def study(status):
    return {"protocolSection": {"identificationModule": {"nctId": "NCT01", "briefTitle": "Drug in PD"},
                                "statusModule": {"overallStatus": status}}}


def test_trial_status_change_becomes_stop_event():
    real = fetch.TRIALS_FILE, fetch.ct_search, fetch.time.sleep
    with tempfile.TemporaryDirectory() as d:
        fetch.TRIALS_FILE = Path(d) / "trials.json"
        before = dict(fetch.ct_record(study("RECRUITING")), companies=["X"], matched=["DRUG1"])
        fetch.TRIALS_FILE.write_text(json.dumps({"updated": None, "trials": {"NCT01": before}}))
        fetch.ct_search = lambda q: [study("TERMINATED")]
        fetch.time.sleep = lambda s: None
        try:
            items = fetch.update_trials([{"name": "X", "trials": {"terms": ["DRUG1"]}}])
            saved = json.loads(fetch.TRIALS_FILE.read_text())["trials"]["NCT01"]
        finally:
            fetch.TRIALS_FILE, fetch.ct_search, fetch.time.sleep = real
    assert [i["title"] for i in items] == ["Trial status changed Recruiting → Terminated: Drug in PD"]
    assert fetch.classify(items[0]["title"])["flag"] == "stop"
    assert saved["changes"][0]["to"] == "TERMINATED"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("all checks passed")
