"""A made-up archive, replayed end to end: a constant false alarm, and a real leak in the period."""
import json
from datetime import datetime, timezone

from leakradar import pastleaks as pl
from mrt_write import record, write

T0 = datetime(2020, 1, 2, 12, tzinfo=timezone.utc).timestamp()      # start of the period
P1, P2 = (20, "198.51.100.1"), (30, "198.51.100.2")


def archive(root, leak_link_flagged_before):
    """10, 20 = providers of 1 (the leaker) and of 2 (always flagged: wrong relationship)."""
    a = pl.parse_utc("2020-01-01 12:00:00")
    for t in pl.slots(a, T0 + 7200):
        ts = t.timestamp()
        recs = [record(ts + 1, *P1, [20, 2, 10, 6], ["192.0.2.0/24"])]
        if leak_link_flagged_before and ts < T0:
            recs.append(record(ts + 2, *P1, [20, 1, 40, 8], ["198.18.0.0/24"]))          # same link [1] > 20
        if ts == T0 + 1800:
            recs += [record(ts + 5, *P1, [20, 1, 10, 6], [f"10.0.{i}.0/24" for i in range(9)]),
                     record(ts + 9, *P2, [30, 20, 1, 10, 6], ["10.0.0.0/24"])]
        if ts == T0 + 3600:
            recs += [record(ts, *p, withdraw=[f"10.0.{i}.0/24" for i in range(9)]) for p in (P1, P2)]
        p = pl.local_path(root, "rrc00", t)
        import os
        os.makedirs(os.path.dirname(p), exist_ok=True)
        write(p, recs)


def run(tmp_path, **kw):
    (tmp_path / "refs").mkdir()
    (tmp_path / "refs/20200101.as-rel2.txt.bz2").write_bytes(__import__("bz2").compress(
        "\n".join(f"{p}|{c}|-1|x" for p, c in ((10, 1), (20, 1), (40, 1), (10, 2), (20, 2), (10, 6), (40, 8), (20, 30))).encode()))
    (tmp_path / "refs/hegemony_2020-01-01.csv").write_text("region,asn,hege\nFR,6,0.5\n")
    (tmp_path / "cc.txt").write_text("ripencc|FR|asn|1|50|20200101|allocated|x\n")
    inc = dict(id="t", window=["2020-01-02 12:00:00", "2020-01-02 14:00:00"], expected_leaker=1, note="n", source="s",
               leak=["2020-01-02 12:30:00", "2020-01-02 13:00:00"])
    (tmp_path / "inc.json").write_text(json.dumps([inc]))
    archive(str(tmp_path / "arc"), **kw)
    pl.main(["run", "--incidents", str(tmp_path / "inc.json"), "--archive", str(tmp_path / "arc"), "--workers", "1",
             "--refs", str(tmp_path / "refs"), "--countries", str(tmp_path / "cc.txt"), "--out", str(tmp_path / "out")])
    return json.loads((tmp_path / "out/results.json").read_text())[0], (tmp_path / "out/report.md").read_text()


def test_real_leak_is_found_and_the_constant_false_alarm_is_not(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "week_cutoffs", lambda: {"mixture": 2400.0, "Otsu": 45.0})
    r, text = run(tmp_path, leak_link_flagged_before=False)
    main = r["variants"]["main"]
    assert pl.verdict(r) == "FOUND" and main["incidents"] == 1
    assert (main["start"], main["end"]) == (T0 + 1805, T0 + 3600) and (main["n_points"], main["n_prefixes"]) == (2, 9)
    assert r["variants"]["unfiltered"]["incidents"] == 2
    assert main["Otsu"]["rank"] == 1 and main["Otsu"]["country"] == "FR"
    assert main["mixture"]["score"] == 0 and "0 (brief)" in text            # 30 minutes < 2,400 s
    assert "Archive files missing: rrc03 312" in text


def test_leak_over_an_already_flagged_link_is_reported_as_hidden(tmp_path):
    r, text = run(tmp_path, leak_link_flagged_before=True)
    assert pl.verdict(r) == "HIDDEN by the baseline filter"
    assert "[1] > 20" in r["baseline_links"] and r["variants"]["exact_hop"]["found"]
    assert "0 of 1 found" in text


def test_leak_blamed_on_the_next_network_is_found_but_said_so():
    """Safe Host 2019: CAIDA had no entry for AS21217-AS4134, so AS4134 was blamed."""
    v = lambda **k: dict(dict(found=True, n_prefixes=100, blamed_on=4134), **k)
    r = dict(variants=dict(unfiltered=v(), main=v()))
    assert pl.verdict(r) == "FOUND, but blamed on the next network, AS4134"
    r["variants"]["main"]["n_prefixes"] = 73
    assert pl.verdict(r).endswith("AS4134; the filter removed 27% of its prefixes")


def test_unknown_link_blames_the_next_network(tmp_path):
    changed = "\n".join(f"{p}|{c}|-1|x" for p, c in ((10, 1), (40, 1), (10, 2), (20, 2), (10, 6), (40, 8), (20, 30))
                        ) + "\n20|99|0|x\n"                    # 1-20 unknown; 20 passes it on to its peer 99
    from leakradar import week
    from leakradar.reference import load_rels
    (tmp_path / "r.txt").write_text(changed)
    hop, _ = week.classify([99, 20, 1, 10, 6], load_rels(str(tmp_path / "r.txt")), None, {})
    assert hop == (1, 20, 99, 0)


def test_five_minute_files_cover_the_period():
    s = [f"{t:%H%M}" for t in pl.slots(T0 + 299, T0 + 601)]
    assert s == ["1200", "1205", "1210"]
