"""Live announcement activity per AS link, for the live map's background layer.

Every announcement message adds 1 to each link of its AS path (prepends removed, links
undirected). The count fades with a half-life (stream time), so it reads as "how busy this link
has been over the last few minutes". This is display only: it does not feed leak detection or
scoring.
"""
import heapq
import math


class LinkActivity:
    def __init__(self, half_life_s=300.0, prune_below=0.02):
        self.half_life_s = float(half_life_s)
        self.k = math.log(2) / self.half_life_s
        self.prune_below = prune_below
        # (a, b) with a < b -> [value, t_last, first_seen, total, value_fwd]; value_fwd counts the
        # announcements that travelled a -> b (from the smaller ASN to the larger), fading the same way
        self.links = {}
        self.now = None
        self.messages = 0

    def feed(self, path, ts):
        """One announcement message: its AS path (peer first) and its timestamp. An announcement
        travels from the origin towards the peer, so across a link it goes from path[i+1] to path[i]."""
        if self.now is None or ts > self.now:
            self.now = ts
        self.messages += 1
        links, k = self.links, self.k
        prev = None
        for a in path:
            if prev is not None and a != prev:
                fwd = 1.0 if a < prev else 0.0          # sender a, receiver prev
                key = (prev, a) if prev < a else (a, prev)
                rec = links.get(key)
                if rec is None:
                    links[key] = [1.0, ts, ts, 1, fwd]
                else:
                    dt = ts - rec[1]
                    if dt > 0:
                        f = math.exp(-k * dt)
                        rec[0] = rec[0] * f + 1.0
                        rec[4] = rec[4] * f + fwd
                        rec[1] = ts
                    else:                      # collectors interleave slightly out of order
                        rec[0] += 1.0
                        rec[4] += fwd
                    rec[3] += 1
            prev = a

    def value(self, key, now=None):
        rec = self.links.get(key)
        if rec is None:
            return 0.0
        now = self.now if now is None else now
        return rec[0] * math.exp(-self.k * max(0.0, now - rec[1]))

    def top(self, n=4000, region=None):
        """The `n` busiest links right now (optionally only links touching `region`), as
        [a, b, value, per_min, first_seen, fwd_share] (fwd_share: fraction of the recent announcements
        that went a -> b). Faded-out links are dropped from memory here."""
        now, k = self.now, self.k
        if now is None:
            return []
        dead, cand = [], []
        for key, rec in self.links.items():
            v = rec[0] * math.exp(-k * max(0.0, now - rec[1]))
            if v < self.prune_below:
                dead.append(key)
            elif region is None or key[0] in region or key[1] in region:
                cand.append((v, key, rec[2], rec[4] / rec[0]))
        for key in dead:
            del self.links[key]
        best = heapq.nlargest(n, cand, key=lambda x: x[0]) if n else []
        # a steady rate r (per second) settles at value r / k, so per minute = value * k * 60
        return [[a, b, round(v, 3), round(v * k * 60, 2), round(first, 1), round(share, 2)]
                for v, (a, b), first, share in best]

    def to_dict(self, n=4000, region=None):
        links = self.top(n, region)            # prunes first, so links_tracked is current
        return {"half_life_s": self.half_life_s, "now": self.now, "messages": self.messages,
                "links_tracked": len(self.links), "links": links}
