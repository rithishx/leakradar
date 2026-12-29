"""Read RIPE RIS archive files (MRT format, RFC 6396) without extra libraries.

`messages(path, host)` yields the same dicts as RIS Live's `data` objects (timestamp, host, peer,
peer_asn, path, announcements, withdrawals), so archived and live data go through the same code.

Read: BGP UPDATE messages in BGP4MP / BGP4MP_ET records, 2- and 4-byte AS numbers, IPv4 and IPv6
unicast. Left out: session state changes (the live recordings do not have them either), table dumps,
multicast, and broken records (counted in `stats`).
Checked against the sample files and expected output of RIPE's own reader, bgpdump: see tests/test_mrt.py.
"""
import gzip
import struct
from functools import lru_cache
from socket import AF_INET, AF_INET6, inet_ntop

BGP4MP, BGP4MP_ET = 16, 17
# subtype -> (bytes per AS number, ADD-PATH)
SUBTYPES = {1: (2, False), 4: (4, False), 6: (2, False), 7: (4, False),
            8: (2, True), 9: (4, True), 10: (2, True), 11: (4, True)}
AS_SET, AS_SEQUENCE = 1, 2


def records(f):
    """(timestamp, type, subtype, body) of every MRT record; stops at a cut-off end of file."""
    while True:
        try:
            head = f.read(12)
            if len(head) < 12:
                return
            ts, typ, sub, n = struct.unpack("!IHHI", head)
            body = f.read(n)
        except EOFError:                      # .gz cut short
            return
        if len(body) < n:
            return
        yield ts, typ, sub, body


@lru_cache(maxsize=200000)
def _prefix(raw, bits, v6):
    size = 16 if v6 else 4
    if bits > 8 * size:
        raise ValueError("prefix too long")
    if bits % 8:                              # bits after the mask must not count
        raw = raw[:-1] + bytes([raw[-1] & (0xFF << (8 - bits % 8)) & 0xFF])
    return f"{inet_ntop(AF_INET6 if v6 else AF_INET, raw + bytes(size - len(raw)))}/{bits}"


def _nlri(b, v6, add_path):
    out, i, n = [], 0, len(b)
    while i < n:
        if add_path:
            i += 4
        bits = b[i]
        j = i + 1 + (bits + 7) // 8
        if j > n:
            raise ValueError("prefix runs past the end")
        out.append(_prefix(b[i + 1:j], bits, v6))
        i = j
    return out


@lru_cache(maxsize=200000)
def _segments(b, size):
    """((segment type, (ASNs...)), ...)"""
    out, i = [], 0
    while i < len(b):
        kind, n = b[i], b[i + 1]
        j = i + 2 + n * size
        if j > len(b):
            raise ValueError("AS path runs past the end")
        out.append((kind, struct.unpack(f"!{n}{'I' if size == 4 else 'H'}", b[i + 2:j])))
        i = j
    return tuple(out)


def _flat(segments):
    """RIS Live's form: a list of ASNs, an AS_SET as a list inside it. Confederation parts are left out."""
    out = []
    for kind, asns in segments:
        if kind == AS_SEQUENCE:
            out.extend(asns)
        elif kind == AS_SET:
            out.append(list(asns))
    return out


def _path(raw, size, as4):
    path = _flat(_segments(raw, size))
    if as4 is not None and size == 2:         # RFC 6793: the real numbers behind AS23456
        new = _flat(_segments(as4, 4))
        if len(new) <= len(path):
            path = path[:len(path) - len(new)] + new
    return path


def parse_update(b, size, add_path=False):
    """BGP UPDATE body -> (path, announced prefixes, withdrawn prefixes)."""
    n = struct.unpack_from("!H", b, 0)[0]
    i = 2 + n
    withdrawn = _nlri(b[2:i], False, add_path) if n else []
    n = struct.unpack_from("!H", b, i)[0]
    i += 2
    end = i + n
    if end > len(b):
        raise ValueError("attributes run past the end")
    raw = as4 = None
    announced = _nlri(b[end:], False, add_path) if end < len(b) else []
    while i < end:
        flags, kind = b[i], b[i + 1]
        if flags & 0x10:
            n = struct.unpack_from("!H", b, i + 2)[0]
            i += 4
        else:
            n = b[i + 2]
            i += 3
        if i + n > end:
            raise ValueError("attribute runs past the end")
        if kind == 2:
            raw = b[i:i + n]
        elif kind == 17:
            as4 = b[i:i + n]
        elif kind in (14, 15) and n >= 3:     # IPv6 (and IPv4 sent the new way)
            afi, safi = struct.unpack_from("!HB", b, i)
            if afi in (1, 2) and safi == 1:
                if kind == 14:
                    start = i + 4 + b[i + 3] + 1
                    announced += _nlri(b[start:i + n], afi == 2, add_path)
                else:
                    withdrawn += _nlri(b[i + 3:i + n], afi == 2, add_path)
        i += n
    return (_path(raw, size, as4) if raw else []), announced, withdrawn


def messages(path, host, stats=None):
    """RIS Live-like dicts for one updates.*.gz file. `host` as in RIS Live, e.g. rrc00.ripe.net."""
    stats = stats if stats is not None else {}
    peers = {}
    with gzip.open(path, "rb") as f:
        for ts, typ, sub, b in records(f):
            if typ == BGP4MP_ET:
                ts += struct.unpack_from("!I", b, 0)[0] / 1e6
                b = b[4:]
            elif typ != BGP4MP:
                continue
            if sub not in SUBTYPES:
                stats["state_changes"] = stats.get("state_changes", 0) + (sub in (0, 5))
                continue
            size, add_path = SUBTYPES[sub]
            try:
                afi = struct.unpack_from("!H", b, 2 * size + 2)[0]
                i = 2 * size + 4
                ip = 16 if afi == 2 else 4
                key = (b[:size], b[i:i + ip])
                peer = peers.get(key)
                if peer is None:
                    peer = peers[key] = (str(int.from_bytes(key[0], "big")),
                                         inet_ntop(AF_INET6 if afi == 2 else AF_INET, key[1]))
                i += 2 * ip
                n, kind = struct.unpack_from("!HB", b, i + 16)      # after the 16-byte marker
                if kind != 2:                                       # only UPDATE
                    continue
                if i + n > len(b) or n < 23:
                    raise ValueError("message cut short")
                as_path, ann, wd = parse_update(b[i + 19:i + n], size, add_path)
            except (struct.error, IndexError, ValueError):
                stats["broken"] = stats.get("broken", 0) + 1
                continue
            stats["updates"] = stats.get("updates", 0) + 1
            yield dict(timestamp=ts, peer=peer[1], peer_asn=peer[0], host=host, type="UPDATE", path=as_path,
                       announcements=[{"prefixes": ann}] if ann else [], withdrawals=wd)
