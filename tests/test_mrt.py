"""Archive reader. With BGPDUMP_DIR=<clone of github.com/RIPE-NCC/bgpdump> the last test also compares
it, route by route, with the expected output of RIPE's own reader on real files."""
import gzip
import ipaddress
import os
from collections import Counter

import pytest

from leakradar import mrt
from mrt_write import record, write


def read(tmp_path, *recs):
    p, stats = str(tmp_path / "u.gz"), {}
    write(p, recs)
    return list(mrt.messages(p, "rrc00.ripe.net", stats)), stats


def test_same_shape_as_ris_live(tmp_path):
    (m,), _ = read(tmp_path, record(1000, 20, "198.51.100.1", [20, 1, 10], ["192.0.2.0/24", "2001:db8::/32"],
                                    ["203.0.113.0/25"], micro=250000))
    assert m["timestamp"] == 1000.25 and m["host"] == "rrc00.ripe.net"
    assert (m["peer"], m["peer_asn"], m["path"]) == ("198.51.100.1", "20", [20, 1, 10])
    assert sorted(m["announcements"][0]["prefixes"]) == ["192.0.2.0/24", "2001:db8::/32"]
    assert m["withdrawals"] == ["203.0.113.0/25"]


def test_ipv6_session_and_withdrawal(tmp_path):
    (m,), _ = read(tmp_path, record(1, 20, "2001:db8::1", withdraw=["2001:db8:5::/48"]))
    assert m["peer"] == "2001:db8::1" and m["withdrawals"] == ["2001:db8:5::/48"] and m["announcements"] == []


def test_as_set_is_a_list_inside_the_path(tmp_path):
    (m,), _ = read(tmp_path, record(1, 20, "198.51.100.1", [20, 1, [7, 8]], ["192.0.2.0/24"]))
    assert m["path"] == [20, 1, [7, 8]]


def test_old_two_byte_paths_get_their_real_numbers_back(tmp_path):
    (m,), _ = read(tmp_path, record(1, 20, "198.51.100.1", [20, 1, 23456], ["192.0.2.0/24"], size=2, as4=[1, 396531]))
    assert m["path"] == [20, 1, 396531]


def test_bits_after_the_mask_do_not_count():
    assert mrt._nlri(bytes([13, 11, 0x0D]), False, False) == ["11.8.0.0/13"]


def test_broken_record_is_counted_and_a_cut_file_is_read_to_the_cut(tmp_path):
    good = record(1, 20, "198.51.100.1", [20, 1], ["192.0.2.0/24"])
    bad = bytearray(good); bad[-4] = 200                    # a /200 IPv4 prefix
    msgs, stats = read(tmp_path, good, bytes(bad), good, good[:-3])
    assert len(msgs) == 2 and stats["broken"] == 1


@pytest.mark.skipif(not os.environ.get("BGPDUMP_DIR"), reason="needs BGPDUMP_DIR")
@pytest.mark.parametrize("name, multicast", [("updates.20070211.0141", 151), ("updates.20071015.1505", 0),
                                             ("updates.20100722.2015", 0), ("updates.20160811.1600", 0),
                                             ("updates.et-header.2015", 0), ("updates.long_withdrawal", 0)])
def test_equal_to_ripes_reader(name, multicast):
    d = os.environ["BGPDUMP_DIR"]
    ip, net = (lambda x: str(ipaddress.ip_address(x))), (lambda x: str(ipaddress.ip_network(x)))
    want, got = Counter(), Counter()
    with gzip.open(f"{d}/test_expect/{name}.gz.bgp.gz", "rt", errors="replace") as f:
        for line in f:
            x = line.rstrip("\n").split("|")
            if x[2] in "AW":
                want[x[2], int(float(x[1])), ip(x[3]), x[4], net(x[5]), x[6] if x[2] == "A" else ""] += 1
    for m in mrt.messages(f"{d}/test_data/{name}.gz", "rrc00"):
        path = " ".join("{" + ",".join(map(str, a)) + "}" if isinstance(a, list) else str(a) for a in m["path"])
        who = int(m["timestamp"]), ip(m["peer"]), m["peer_asn"]
        for a in m["announcements"]:
            for p in a["prefixes"]:
                got[("A", *who, p, path)] += 1
        for p in m["withdrawals"]:
            got[("W", *who, p, "")] += 1
    assert not got - want
    assert sum((want - got).values()) == multicast          # multicast routes are left out on purpose
