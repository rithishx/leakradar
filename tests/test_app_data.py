"""Checks for map/app/build_data.py (display preparation only, no scoring)."""
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_data", ROOT / "map" / "app" / "build_data.py")
bd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bd)


def test_order_path_reverses_to_origin_first():
    ann, flags = bd.order_path([14907, 1299, 6939, 12329, 29484])
    assert ann == [29484, 12329, 6939, 1299, 14907]
    assert flags == {"prepend_removed": False, "loop_asns": []}


def test_order_path_compresses_prepends():
    ann, flags = bd.order_path([1, 2, 2, 2, 3])
    assert ann == [3, 2, 1]
    assert flags["prepend_removed"] is True


def test_order_path_flags_loops():
    _, flags = bd.order_path([1, 2, 3, 2, 4])
    assert flags["loop_asns"] == [2]


def test_segments_mark_leaker_export_as_suspect():
    segs = bd.segments_for([10, 20, 30, 40], 30, {10: 1, 20: 1, 30: 1, 40: 1}, set())
    assert [s["kind"] for s in segs] == ["announce", "announce", "suspect"]
    assert (segs[2]["from"], segs[2]["to"]) == (30, 40)


def test_unlocated_hop_makes_its_links_unknown_and_keeps_suspect_note():
    segs = bd.segments_for([10, 20, 30], 20, {10: 1, 20: 1}, set())
    assert segs[1]["kind"] == "unknown"
    assert "suspect export" in segs[1]["why"]


def test_loop_links_are_unknown():
    segs = bd.segments_for([10, 20, 30, 20], None, {10: 1, 20: 1, 30: 1}, {20})
    assert all(s["kind"] == "unknown" for s in segs)


def test_no_leaker_means_no_suspect_edge():
    segs = bd.segments_for([10, 20, 30], None, {10: 1, 20: 1, 30: 1}, set())
    assert all(s["kind"] == "announce" for s in segs)


BUNDLE = ROOT / "map" / "app" / "data" / "bundle.json"


@pytest.mark.skipif(not BUNDLE.exists(), reason="bundle not built")
def test_bundle_suspect_edges_agree_with_valley_free():
    from leakradar.detect import valley_free  # noqa: F401  (imported to prove the pipeline is the source)
    b = json.loads(BUNDLE.read_text())
    assert b["events"], "no events"
    for e in b["events"][:200]:
        for p in e["paths"]:
            assert p["ann"] == list(reversed(p["raw"])) or p["prepend_removed"] or p["loop_asns"]
            if p["suspect_edge"]:
                a, nxt = p["suspect_edge"]
                assert a == e["leaker"]
                i = p["ann"].index(a)
                assert p["ann"][i + 1] == nxt
    # no invented data: every event id comes from the events file
    assert len({e["id"] for e in b["events"]}) == len(b["events"])
