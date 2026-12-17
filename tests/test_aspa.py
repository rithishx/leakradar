"""ASPA verification checked against the IETF 122 SIDROPS worked examples."""
import json

import pytest

from leakradar.aspa import aspa_verify, check_event, check_observed_path, load_aspa

A, B, C, D, E, F, G = 1, 2, 3, 4, 5, 6, 7
ASPA = {A: {C, D}, B: {E}, C: {F}, D: {F, G}, G: {0}}   # E and F have no ASPA
N = dict(A=A, B=B, C=C, D=D, E=E, F=F, G=G)


def path(s):   # written neighbour first, as in the slides -> origin first
    return [N[x] for x in reversed(s.split())]


@pytest.mark.parametrize("p, want", [
    ("F C A", "valid"), ("D C A", "invalid"), ("D F C A", "unknown"),
    ("D E B", "unknown"), ("A D E B", "invalid"), ("A D G E B", "invalid"),
    ("A C F", "invalid"), ("A C F G", "invalid"), ("E B", "valid")])
def test_upstream(p, want):
    assert aspa_verify(ASPA, path(p), "upstream") == want


@pytest.mark.parametrize("p, want", [
    ("E G F C A", "unknown"), ("E G D A", "valid"), ("E D C A", "unknown"),
    ("E G D C A", "invalid"), ("C F D G", "unknown"), ("D G E B", "valid"),
    ("C D G E B", "invalid"), ("F C A", "valid"), ("E A", "valid")])
def test_downstream(p, want):
    assert aspa_verify(ASPA, path(p), "downstream") == want


def test_load_rpki_client_json(tmp_path):
    f = tmp_path / "rpki.json"
    f.write_text(json.dumps({"aspas": [{"customer_asid": "AS65000", "providers": ["AS1", 2]}]}))
    assert load_aspa(str(f)) == {65000: {1, 2}}


def test_unknown_relationship_reports_both_directions():
    res = check_observed_path(ASPA, {}, (99, D, C, A))   # verifier 99, relationship unknown
    assert res["direction"] == "unknown" and "upstream_verdict" in res


def test_event_confirmed_if_any_path_invalid():
    rel = {(D, 99): "c2p"}                                # neighbour D is a customer of 99
    ev = {"example_paths": [f"99 {D} {C} {A}"]}           # received D C A, upstream -> invalid
    assert check_event(ASPA, rel, ev)["aspa"] == "confirmed"
