"""Group leaked announcements into events with a start, an end and a duration.

Definitions (write these in docs/decisions.md; they are your Methodology):
- A *leaked route* is one (observation point, prefix) whose current path is flagged as a leak.
- A leaked route *ends* when the same observation point announces a clean path for that
  prefix, or withdraws it. Its persistence = end time - first flagged time.
- An *event* collects the leaked routes of one leaker AS. A new leaked route joins the
  leaker's open event if that event saw activity within `join_window` seconds;
  otherwise it starts a new event.
- An event *closes* when all its leaked routes have ended. Duration = close - start.
- *Observation points* = distinct (collector, peer) sessions that carried any leaked route.
- A point's *span* runs from its first leaked route to the end of its last one. Event
  duration equals the union of spans; resampling points gives a confidence interval.
- *Accepting ASes* = ASes between the observation point and the leaker on leaked paths:
  networks that adopted the leaked route (a second spread measure).
"""
from dataclasses import dataclass, field

from .detect import valley_free
from .model import compress, is_reserved


@dataclass
class Event:
    id: int
    leaker: int
    start: float
    last_activity: float
    end: float = None
    leak_types: set = field(default_factory=set)
    points: set = field(default_factory=set)          # observation points that saw it
    prefixes: set = field(default_factory=set)
    origins: set = field(default_factory=set)
    active: dict = field(default_factory=dict)        # route_key -> first flagged ts
    route_persistence: list = field(default_factory=list)  # seconds, one per ended route
    example_paths: list = field(default_factory=list)
    point_spans: dict = field(default_factory=dict)   # point -> [first flagged ts, end ts or None]
    point_active: dict = field(default_factory=dict)  # point -> number of active leaked routes
    accepting: set = field(default_factory=set)       # ASes that adopted the leaked route

    @property
    def status(self):
        return "closed" if self.end is not None else "open"

    def duration(self, now=None):
        stop = self.end if self.end is not None else now
        return None if stop is None else stop - self.start

    def to_dict(self, now=None, total_points=None):
        d = dict(
            id=self.id, leaker=self.leaker, status=self.status,
            start=self.start, end=self.end, duration_s=self.duration(now),
            leak_types=sorted(t for t in self.leak_types if t),
            n_points=len(self.points), n_prefixes=len(self.prefixes),
            n_origins=len(self.origins), still_active_routes=len(self.active),
            max_route_persistence_s=max(self.route_persistence) if self.route_persistence else None,
            example_paths=[" ".join(map(str, p)) for p in self.example_paths],
            origins=sorted(self.origins),
            n_accepting=len(self.accepting),
            accepting=sorted(self.accepting)[:1000],
            point_spans=[["|".join(map(str, pt)), sp[0], sp[1]]
                         for pt, sp in sorted(self.point_spans.items(), key=lambda kv: kv[1][0])],
        )
        if total_points:
            d["spread"] = round(len(self.points) / total_points, 4)   # share of points that saw it
            d["total_points"] = total_points
        return d


class EventBuilder:
    def __init__(self, rel, region_asns=None, org=None, join_window=900):
        self.rel = rel
        self.region = region_asns          # None = keep everything
        self.org = org or {}
        self.join_window = join_window
        self.events = []                   # all events, in creation order
        self.open_by_leaker = {}           # leaker -> Event
        self.route_owner = {}              # route_key -> Event currently holding it
        self.all_points = set()            # every observation point seen (for spread)
        self.now = None
        self.stats = dict(obs=0, kept=0, reserved=0, as_set=0, flagged=0)

    # --- public -----------------------------------------------------------
    def feed(self, obs):
        """Process one RouteObs. Returns the Event it touched, or None."""
        self.stats["obs"] += 1
        self.now = obs.ts
        self.all_points.add(obs.point)
        if obs.kind == "W":
            return self._end_route(obs.route_key, obs.ts)

        path = compress(obs.as_path)
        if obs.has_as_set:
            self.stats["as_set"] += 1
        if any(is_reserved(a) for a in path):
            self.stats["reserved"] += 1
            return self._end_route(obs.route_key, obs.ts)
        if self.region is not None and not any(a in self.region for a in path):
            return self._end_route(obs.route_key, obs.ts)   # left the region: no longer ours
        self.stats["kept"] += 1

        verdict, leaker, ltype, _ = valley_free(tuple(reversed(path)), self.rel, self.org)
        if verdict != "leak":
            return self._end_route(obs.route_key, obs.ts)    # clean path replaces a leaked one
        self.stats["flagged"] += 1
        return self._add_route(obs, leaker, ltype, path)

    def open_events(self):
        return [e for e in self.events if e.end is None]

    # --- internals --------------------------------------------------------
    def _add_route(self, obs, leaker, ltype, path):
        key = obs.route_key
        owner = self.route_owner.get(key)
        if owner is not None and owner.leaker != leaker:
            self._end_route(key, obs.ts)                    # same route, different leaker now
            owner = None
        ev = owner or self._event_for(leaker, obs.ts)
        if key not in ev.active:
            ev.active[key] = obs.ts
            pt = obs.point
            ev.point_active[pt] = ev.point_active.get(pt, 0) + 1
            span = ev.point_spans.setdefault(pt, [obs.ts, None])
            span[1] = None                                   # this point is leaking again
            if leaker in path:
                ev.accepting.update(a for a in path[:path.index(leaker)])
        self.route_owner[key] = ev
        ev.last_activity = obs.ts
        ev.leak_types.add(ltype)
        ev.points.add(obs.point)
        ev.prefixes.add(obs.prefix)
        ev.origins.add(path[-1])
        if len(ev.example_paths) < 5 and path not in ev.example_paths:
            ev.example_paths.append(path)
        return ev

    def _event_for(self, leaker, ts):
        ev = self.open_by_leaker.get(leaker)
        if ev is not None and ts - ev.last_activity <= self.join_window:
            return ev
        ev = Event(id=len(self.events) + 1, leaker=leaker, start=ts, last_activity=ts)
        self.events.append(ev)
        self.open_by_leaker[leaker] = ev
        return ev

    def _end_route(self, key, ts):
        ev = self.route_owner.pop(key, None)
        if ev is None:
            return None
        first = ev.active.pop(key, None)
        if first is not None:
            ev.route_persistence.append(ts - first)
            pt = key[:3]
            ev.point_active[pt] = ev.point_active.get(pt, 1) - 1
            if ev.point_active[pt] <= 0 and pt in ev.point_spans:
                ev.point_spans[pt][1] = ts
        ev.last_activity = ts
        if not ev.active:
            ev.end = ts
            if self.open_by_leaker.get(ev.leaker) is ev:
                del self.open_by_leaker[ev.leaker]
        return ev
