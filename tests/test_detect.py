from leakradar.detect import valley_free


def rels(pairs):
    rel = {}
    for a, b, t in pairs:
        if t == "p2c":
            rel[(a, b)], rel[(b, a)] = "p2c", "c2p"
        else:
            rel[(a, b)] = rel[(b, a)] = "p2p"
    return rel


# 10 is provider of 1 (origin) and of 2; 20 is provider of 2 and 30; 10 and 20 are peers
R = rels([(10, 1, "p2c"), (10, 2, "p2c"), (20, 2, "p2c"), (10, 20, "p2p"), (20, 30, "p2c")])


def test_clean_hill():
    assert valley_free([1, 10, 20, 30], R)[0] == "clean"


def test_type1_hairpin():
    v, leaker, t, _ = valley_free([1, 10, 2, 20], R)
    assert (v, leaker, t) == ("leak", 2, 1)


def test_type4_peer_to_provider():
    R2 = rels([(10, 1, "p2c"), (10, 40, "p2p"), (50, 40, "p2c")])
    assert valley_free([1, 10, 40, 50], R2)[:3] == ("leak", 40, 4)


def test_type2_peer_to_peer():
    R3 = rels([(10, 1, "p2c"), (10, 40, "p2p"), (40, 60, "p2p")])
    assert valley_free([1, 10, 40, 60], R3)[:3] == ("leak", 40, 2)


def test_siblings_skipped():
    assert valley_free([1, 10, 2, 20], R, org={2: "o", 20: "o"})[0] == "clean"


def test_unknown_link_is_uncertain():
    assert valley_free([1, 10, 99], R)[0] == "uncertain"
