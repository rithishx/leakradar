"""One record type for every source (live, archive, file replay)."""
import ipaddress
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class RouteObs:
    ts: float                    # UTC seconds, time seen at the collector
    collector: str               # e.g. "rrc21"
    peer_asn: int                # the network feeding the collector (an "observation point")
    peer_ip: str
    kind: str                    # "A" announce, "W" withdraw
    prefix: str
    as_path: tuple = ()          # raw, peer first, origin last
    has_as_set: bool = False
    source: str = "live"         # "live" | "archive" | "file"

    @property
    def point(self):
        """An observation point = one peer session at one collector."""
        return (self.collector, self.peer_asn, self.peer_ip)

    @property
    def route_key(self):
        return (self.collector, self.peer_asn, self.peer_ip, self.prefix)


def compress(path):
    """Remove prepending: (3215, 3215, 1299) -> (3215, 1299)."""
    return tuple(a for i, a in enumerate(path) if i == 0 or a != path[i - 1])


# Reserved / private ASNs that should never appear in a real path.
def is_reserved(asn: int) -> bool:
    return (
        asn == 0
        or asn == 23456                       # AS_TRANS
        or 64496 <= asn <= 64511              # documentation
        or 64512 <= asn <= 65534              # private use
        or asn == 65535
        or 65536 <= asn <= 65551              # documentation
        or 4200000000 <= asn <= 4294967294    # private use
        or asn == 4294967295
    )


@lru_cache(maxsize=200000)
def canonical_prefix(prefix):
    """RIS Live writes an announced IPv6 prefix as 2a0b:4e07:63ff::/48 but its withdrawal as
    2a0b:4e07:63ff:0:0:0:0:0/48. Both must become the same text, or the withdrawal is never matched."""
    if ":" not in prefix:
        return prefix
    try:
        return str(ipaddress.ip_network(prefix, strict=False))
    except ValueError:
        return prefix
