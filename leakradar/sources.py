"""Three ways to get BGP updates, all yielding RouteObs in time order.

- ris_live():   live WebSocket stream from RIPE RIS Live (needs `websocket-client`)
- archive():    historical MRT updates via CAIDA's pybgpstream (needs `pybgpstream`)
- jsonl_file(): replay a file of saved RIS Live messages (no extra dependencies)
"""
import json
import time

from .model import RouteObs

RIS_LIVE_URL = "wss://ris-live.ripe.net/v1/ws/?client=cs5-leak-severity"


def from_ris_message(d, source="live"):
    """Convert the `data` part of one RIS Live `ris_message` into RouteObs records."""
    path = d.get("path", []) or []
    has_set = bool(path) and isinstance(path[-1], list)   # AS_SET arrives as a trailing list
    flat = tuple(int(a) for a in path if isinstance(a, (int, str)) and str(a).isdigit())
    base = dict(ts=float(d["timestamp"]), collector=d["host"], peer_asn=int(d["peer_asn"]),
                peer_ip=d["peer"], has_as_set=has_set, source=source)
    for ann in d.get("announcements", []) or []:
        for p in ann.get("prefixes", []):
            yield RouteObs(kind="A", prefix=p, as_path=flat, **base)
    for p in d.get("withdrawals", []) or []:
        yield RouteObs(kind="W", prefix=p, as_path=(), **base)


def ris_live(collectors, save_to=None):
    """Yield RouteObs forever from RIS Live, reconnecting on errors.

    If `save_to` is a path, every raw message is also appended to it, so a live
    session can be replayed later with jsonl_file() (useful for the demo).
    """
    import websocket  # pip install websocket-client

    out = open(save_to, "a") if save_to else None
    while True:
        try:
            ws = websocket.WebSocket()
            ws.connect(RIS_LIVE_URL, timeout=30)
            for host in collectors:
                ws.send(json.dumps({"type": "ris_subscribe",
                                    "data": {"host": host, "type": "UPDATE"}}))
            for raw in ws:
                msg = json.loads(raw)
                if msg.get("type") == "ris_error":
                    print("RIS Live error:", msg.get("data"))
                    continue
                if msg.get("type") != "ris_message":
                    continue
                if out:
                    out.write(json.dumps(msg["data"]) + "\n")
                yield from from_ris_message(msg["data"])
        except KeyboardInterrupt:
            raise
        except Exception as e:  # network hiccup: wait and reconnect
            print("RIS Live reconnecting after:", e)
            time.sleep(5)


def jsonl_file(path):
    """Replay saved RIS Live `data` objects (one JSON object per line), in file order."""
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                yield from from_ris_message(json.loads(line), source="file")


def archive(start, end, collectors):
    """Historical updates from RIS / RouteViews archives via pybgpstream.

    start, end: 'YYYY-MM-DD hh:mm:ss' (UTC). Example for the 2019 Safe Host leak:
    archive('2019-06-06 08:00:00', '2019-06-06 14:00:00', ['rrc00', 'rrc03', 'rrc12', 'rrc21'])
    """
    import pybgpstream  # see CAIDA's install guide (needs libBGPStream)

    stream = pybgpstream.BGPStream(from_time=start, until_time=end,
                                   collectors=collectors, record_type="updates")
    for elem in stream:
        if elem.type not in ("A", "W"):
            continue
        toks = elem.fields.get("as-path", "").split()
        has_set = any(t.startswith("{") for t in toks)
        path = tuple(int(t) for t in toks if t.isdigit())
        yield RouteObs(ts=float(elem.time), collector=elem.collector, peer_asn=int(elem.peer_asn),
                       peer_ip=elem.peer_address, kind=elem.type, prefix=elem.fields["prefix"],
                       as_path=path if elem.type == "A" else (), has_as_set=has_set, source="archive")
