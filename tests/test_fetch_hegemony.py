"""Offline checks for scripts/fetch_hegemony.py (no network)."""
import importlib.util
import os

from leakradar.hegemony import load_hegemony

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("fh", os.path.join(ROOT, "scripts", "fetch_hegemony.py"))
fh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fh)


def test_records_any_envelope():
    rows = [{"asn": 3215, "hege": 0.4}]
    assert fh.records({"count": 1, "next": None, "results": rows}) == rows
    assert fh.records({"data": rows}) == rows
    assert fh.records(rows) == rows
    assert fh.records({"detail": "error"}) == []


def test_next_url():
    assert fh.next_url({"next": "https://x/?page=2"}) == "https://x/?page=2"
    assert fh.next_url({"next": None}) is None
    assert fh.next_url({"hydra:view": {"hydra:next": "/p2"}}) == "/p2"


def test_aggregate_means_bins_and_drops_tiny():
    rows = [{"asn": 3215, "hege": 0.4}, {"asn": "AS3215", "hege": 0.6}, {"asn": 5410, "hege": 0.0005},
            {"asn": 0, "hege": 1.0}, {"asn": 1299, "hege": None}]
    assert fh.aggregate(rows, 0.001) == {3215: 0.5}


def test_written_csv_loads(tmp_path, monkeypatch):
    pages = {"FR": [{"results": [{"asn": 3215, "hege": 0.41}, {"asn": 5410, "hege": 0.2}], "next": None}],
             "DE": [{"results": [{"asn": 3320, "hege": 0.37}], "next": None}]}

    def fake(cc, day, args):
        return pages[cc][0]["results"], pages[cc], "test"
    monkeypatch.setattr(fh, "fetch_country", fake)
    out = tmp_path / "hege.csv"
    assert fh.main(["--date", "2026-12-15", "--countries", "FR,DE", "--out", str(out)]) == 0
    t = load_hegemony(str(out))
    assert t["FR"][3215] == 0.41 and t["DE"][3320] == 0.37
