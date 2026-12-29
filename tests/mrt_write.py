"""Writes small MRT files for the tests (the opposite of leakradar.mrt)."""
import gzip
import ipaddress
import struct


def nlri(prefix):
    n = ipaddress.ip_network(prefix)
    return bytes([n.prefixlen]) + n.network_address.packed[:(n.prefixlen + 7) // 8]


def attr(kind, body):
    return struct.pack("!BBH", 0x50, kind, len(body)) + body


def record(ts, peer_asn, peer, path=(), announce=(), withdraw=(), size=4, micro=None, as4=None):
    v4 = lambda ps: b"".join(nlri(p) for p in ps if ":" not in p)
    v6 = lambda ps: b"".join(nlri(p) for p in ps if ":" in p)
    code, at = ("I" if size == 4 else "H"), b""
    if announce:
        segs = b""
        for part in path if any(isinstance(x, list) for x in path) else [tuple(path)]:
            asns = part if isinstance(part, (list, tuple)) else (part,)
            segs += struct.pack(f"!BB{len(asns)}{code}", 1 if isinstance(part, list) else 2, len(asns), *asns)
        at += attr(2, segs)
        if as4:
            at += attr(17, struct.pack(f"!BB{len(as4)}I", 2, len(as4), *as4))
        if v6(announce):
            at += attr(14, struct.pack("!HBB", 2, 1, 16) + bytes(16) + b"\0" + v6(announce))
    if v6(withdraw):
        at += attr(15, struct.pack("!HB", 2, 1) + v6(withdraw))
    w = v4(withdraw)
    body = struct.pack("!H", len(w)) + w + struct.pack("!H", len(at)) + at + v4(announce)
    msg = b"\xff" * 16 + struct.pack("!HB", 19 + len(body), 2) + body
    ip = ipaddress.ip_address(peer)
    head = struct.pack(f"!{code}{code}HH", peer_asn, 12654, 0, 1 if ip.version == 4 else 2) + ip.packed + bytes(len(ip.packed))
    rec = (struct.pack("!I", micro) if micro is not None else b"") + head + msg
    return struct.pack("!IHHI", int(ts), 16 if micro is None else 17, 4 if size == 4 else 1, len(rec)) + rec


def write(path, recs):
    with gzip.open(path, "wb") as f:
        f.write(b"".join(recs))
