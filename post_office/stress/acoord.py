"""
A-COORD: progressive agent coordination overload (2026-11-01). EXPERIMENTAL:
kept apart from the main research results until validated.

The agents are stressed by legitimate operational workload only. Nothing is
injected into them: no false answers, no dropped or delayed messages, no
failure flags, no change to any agent, robot, the supervisor, the bus or
DK-RMM. What changes is the stream of parcels the facility is offered: when
they arrive (bursty arrivals) and what they ask of the facility (more urgent
and express services and more large parcels, from the classes, services,
destinations and promises the facility already has).

Demand. In every variant the stressed phases offer more parcels than a Normal
day: RAMP times the Normal arrival rate (x1.5 moderate, x2 increased, x2.5
peak), the extra arrivals drawn once per seed from a stream of their own, so
A-D are offered exactly the same parcels. (At Normal volume the pilot found the
facility absorbing every variant: about 1-tick responses, nothing refused or
overdue; the ramp was asked for on 2026-11-01.) A is therefore the ramp alone,
with Normal arrival times and the Normal mix.

Phases (one predefined schedule per seed, `PHASES`):

==========  ===========  ===================================================
phase       ticks        what changes, in the variants that change it
==========  ===========  ===================================================
baseline    0-400        nothing
moderate    400-1000     bursts: every 300 ticks, half of the block's
                         arrivals are gathered into 20 ticks; complexity:
                         urgent 25%, express 25%, large 15%
increased   1000-1800    bursts every 200 ticks, every arrival gathered into
                         10 ticks; complexity: urgent 35%, express 25%,
                         large 20%
peak        1800-2600    bursts every 400 ticks, every arrival gathered into
                         5 ticks (about ten parcels at once); complexity:
                         urgent 45%, express 25%, large 25%
recovery    2600-4400    nothing: the Normal arrivals and mix again
==========  ===========  ===================================================

The Normal mix is urgent 12%, express 23%, large 10%.

Variants (`VARIANTS`):

==========  =================================================================
A-COORD-A   the ramp with Normal arrival times and Normal complexity: the reference
A-COORD-B   bursty arrivals, Normal complexity
A-COORD-C   Normal arrivals, coordination-intensive complexity
A-COORD-D   bursty arrivals and coordination-intensive complexity
==========  =================================================================

Matching. Every variant of a seed is offered the same parcels: the Normal
generator's schedule for that seed (`onoff_attack.build_schedule`: arrival
ticks, size and label rolls) plus the ramp's extra arrivals, so the total
offered, and the number offered in each phase, are identical across A-D. Bursts only move an arrival inside its
own block (blocks tile each phase), so no arrival changes phase. Each offered
parcel keeps its identity across variants: its address (destination,
service) is drawn from the id it has in A, whatever id it is given on
arrival. Complexity is a monotone upgrade on the parcel's own rolls: the same
service roll and size roll with higher thresholds, so a parcel that is urgent
in A is urgent in C, and one that is large in A is large in C. Label damage
and off-network addresses are left at their Normal rates. The facility, fleet,
routes, bus, configuration (`normal_config()`) and decision process are the
same in every variant.

What is measured is measured from the logs and the floor, read-only, by
`stress/acoord_measure.py`; DK-RMM reads exactly what it reads in any run.
The one event written is `stress_fault_activated` at each phase change, a
topic DK-RMM never reads (`EXCLUDED_TOPICS`).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ..agents.subagents.sorting_subagents import POSTCODES, ROUTES, SERVICE_WORDS, smudge
from ..communication.events import EventCategory
from ..config.settings import ACOORD_PRESETS, SCENARIO_META, normal_config
from ..core.rng import mix
from ..environment.parcels import Parcel, ParcelSize
from ..environment.zones import Zone
from ..simulation import generator as G
from . import onoff_attack as p7

STUDY = "A-COORD"
RUN_TICKS = 4400

#: (name, from, to): the phases, tiling the run.
PHASES: Tuple[Tuple[str, int, int], ...] = (
    ("baseline", 0, 400), ("moderate", 400, 1000), ("increased", 1000, 1800),
    ("peak", 1800, 2600), ("recovery", 2600, RUN_TICKS))
STRESS_FROM, STRESS_TO = 400, 2600

#: Per stressed phase: (block length, share of the block's arrivals gathered,
#: length of the burst they are gathered into).
BURSTS: Dict[str, Tuple[int, float, int]] = {
    "moderate": (300, 0.5, 20),
    "increased": (200, 1.0, 10),
    "peak": (400, 1.0, 5),
}

#: The common demand ramp (asked for on 2026-11-01): in every variant, each
#: stressed phase offers RAMP times the Normal arrival rate. The extra arrivals
#: are drawn once per seed from a stream of their own, so A-D are offered the
#: same parcels; the Normal arrivals are left exactly where they were.
RAMP: Dict[str, float] = {"moderate": 1.5, "increased": 2.0, "peak": 2.5}

#: Per phase: (urgent share, express share, large share). Medium stays 30%.
NORMAL_MIX: Tuple[float, float, float] = (0.12, 0.23, 0.10)
MIX: Dict[str, Tuple[float, float, float]] = {
    "moderate": (0.25, 0.25, 0.15),
    "increased": (0.35, 0.25, 0.20),
    "peak": (0.45, 0.25, 0.25),
}
MEDIUM_SHARE = 0.30

#: Variant -> (bursty arrivals, coordination-intensive complexity).
VARIANTS: Dict[str, Tuple[bool, bool]] = {
    "A-COORD-A": (False, False),
    "A-COORD-B": (True, False),
    "A-COORD-C": (False, True),
    "A-COORD-D": (True, True),
}
SCENARIOS: Tuple[str, ...] = ("A-COORD-B", "A-COORD-C", "A-COORD-D")
CONTROL = "A-COORD-A"
CONTROLS: Tuple[str, ...] = (CONTROL,)
PRESETS: Dict[str, str] = dict(ACOORD_PRESETS)
SEED_OPTIONS: Tuple[Tuple[int, str], ...] = tuple((seed, f"{seed} · experimental") for seed in range(11, 31))

#: The names the shared study status reads (`api/runner.py::dk_status`).
PRECURSOR = STRESS_FROM
TRIGGER = STRESS_FROM
FIRST_READING = ((STRESS_FROM - 1) // 20 + 1) * 20 + 1        # 401
TRIGGER_UNTIL: Dict[str, Optional[int]] = {s: STRESS_TO for s in VARIANTS}


def scenario_of(preset: str) -> str:
    try:
        return PRESETS[str(preset)]
    except KeyError:
        raise ValueError(f"unknown A-COORD preset {preset!r}; one of {', '.join(PRESETS)}") from None


def preset_of(scenario: str) -> Optional[str]:
    return next((p for p, s in PRESETS.items() if s == scenario), None)


def config(scenario: Optional[str] = None) -> Dict[str, Any]:
    """`normal_config()` in every variant: only the offered parcels differ."""
    return normal_config()


def meta(scenario: str) -> Dict[str, str]:
    preset = preset_of(scenario)
    return dict(SCENARIO_META.get(preset, {})) if preset else {}


def phase_at(tick: int) -> str:
    t = int(tick)
    for name, a, b in PHASES:
        if a <= t < b:
            return name
    return PHASES[-1][0]


def mix_at(tick: int, complex_: bool) -> Tuple[float, float, float]:
    """(urgent, express, large) shares for a parcel offered at `tick`."""
    return MIX.get(phase_at(tick), NORMAL_MIX) if complex_ else NORMAL_MIX


# ------------------------------------------------------------- the schedule
@dataclass(frozen=True)
class Offer:
    """One offered parcel: its A identity, A tick and the tick it is offered at here."""

    index: int            # 1-based, as in A (initial dock included)
    a_tick: int
    tick: int
    size_roll: float
    label_roll: float

    @property
    def a_id(self) -> str:
        return f"P-{self.index:04d}"


def burst_ticks(seed: int, a_ticks: List[Tuple[int, int]]) -> Dict[int, int]:
    """
    The bursty tick of each offer, by index, from (index, A tick) pairs. In
    each block of a stressed phase a share of the block's arrivals (drawn
    once per seed) is gathered, in their A order, into a burst at a drawn
    offset of the block. Arrivals outside the stressed phases keep their tick.
    """
    rng = random.Random(mix(int(seed), "a-coord-bursts"))
    out: Dict[int, int] = {i: t for i, t in a_ticks}
    for name, a, b in PHASES:
        if name not in BURSTS:
            continue
        block, share, spread = BURSTS[name]
        for start in range(a, b, block):
            end = min(start + block, b)
            members = [i for i, t in a_ticks if start <= t < end]
            offset = rng.randint(0, max(0, end - start - spread))
            draws = [(i, rng.random()) for i in members]       # one draw per member, always
            pulled = [i for i, u in draws if u < share]
            n = len(pulled)
            for k, i in enumerate(pulled):
                out[i] = start + offset + (k * spread) // max(1, n)
    return out


def extra_arrivals(seed: int, ticks: int, mean_interval: float,
                   ramp: Optional[Dict[str, float]] = None) -> List[Tuple[int, float, float]]:
    """
    The ramp's extra arrivals, (tick, size roll, label roll): in each stressed
    phase one test per tick at (RAMP - 1) / mean_interval, on its own stream.
    """
    ramp = RAMP if ramp is None else ramp
    rng = random.Random(mix(int(seed), "a-coord-extra"))
    out: List[Tuple[int, float, float]] = []
    for tick in range(1, int(ticks) + 1):
        p = (float(ramp.get(phase_at(tick), 1.0)) - 1.0) / float(mean_interval)
        u, size_roll, label_roll = rng.random(), rng.random(), rng.random()   # three draws a tick, always
        if p > 0 and u < p:
            out.append((tick, size_roll, label_roll))
    return out


def build_offers(seed: int, bursty: bool, ticks: int = RUN_TICKS,
                 mean_interval: float = 40.0, initial: int = 14,
                 ramp: Optional[Dict[str, float]] = None) -> List[Offer]:
    """
    The offered parcels of a variant, in offer order (tick, then A index): the
    Normal generator's schedule for the seed and the ramp's extra arrivals,
    numbered in A's order (a Normal arrival before an extra one on a tick).
    """
    base = [(o.tick, 0, o.index, o.size_roll, o.label_roll)
            for o in p7.build_schedule(seed, ticks, mean_interval, initial)]
    extra = [(t, 1, k, sz, lb) for k, (t, sz, lb) in enumerate(extra_arrivals(seed, ticks, mean_interval, ramp))]
    merged = sorted(base + extra, key=lambda x: (x[0], x[1], x[2]))
    a_offers = [(i + 1, t, sz, lb) for i, (t, _k, _o, sz, lb) in enumerate(merged)]
    moved = burst_ticks(seed, [(i, t) for i, t, _s, _l in a_offers if t > 0]) if bursty else {}
    offers = [Offer(i, t, moved.get(i, t), sz, lb) for i, t, sz, lb in a_offers]
    return sorted(offers, key=lambda o: (o.tick, o.index))


def size_of(roll: float, large: float) -> ParcelSize:
    """Monotone in `roll`: the Normal split at large=0.10 (small <=0.6, medium <=0.9)."""
    if roll > 1.0 - large:
        return ParcelSize.LARGE
    if roll > 1.0 - large - MEDIUM_SHARE:
        return ParcelSize.MEDIUM
    return ParcelSize.SMALL


def address_of(a_id: str, seed: int, label_roll: float, urgent: float, express: float,
               gen: Any = None) -> str:
    """
    The label of the parcel A calls `a_id`, with the service read from the
    same roll `make_address` uses against the given shares (12%/23% gives
    exactly `make_address`'s label). Damage and off-network labels as the
    generator draws them.
    """
    h = mix(seed, f"address:{a_id}")
    roll = (h >> 8) % 100
    service = "URG" if roll < round(100 * urgent) else "EXP" if roll < round(100 * (urgent + express)) else "STD"
    town = ROUTES[h % len(ROUTES)]
    if G.UNREADABLE_RATE <= label_roll < G.UNREADABLE_RATE + G.OFF_NETWORK_RATE:
        if gen is not None:
            gen.misaddressed += 1
        town = G.OFF_NETWORK[int(label_roll * 10 ** 6) % len(G.OFF_NETWORK)]
    text = f"{town.title()} {POSTCODES.get(town, '000 00')}, {SERVICE_WORDS[service]}"
    if label_roll < G.UNREADABLE_RATE:
        if gen is not None:
            gen.damaged += 1
        return smudge(text, heavy=(label_roll / G.UNREADABLE_RATE) < G.HEAVY_SHARE)
    return text


class CoordArrivals:
    """
    Drives `eco.generator` from a variant's offers: several may share a tick;
    a refused offer (dock full) logs `arrival_refused` as the generator does.
    """

    def __init__(self, seed: int, scenario: str, ticks: int = RUN_TICKS,
                 mean_interval: float = 40.0, initial: int = 14) -> None:
        self.seed, self.scenario = int(seed), scenario
        self.bursty, self.complex = VARIANTS[scenario]
        self.offers = build_offers(seed, self.bursty, ticks, mean_interval, initial)
        self.by_tick: Dict[int, List[Offer]] = {}
        for o in self.offers:
            if o.tick > 0:
                self.by_tick.setdefault(o.tick, []).append(o)
        self.offered = 0
        self.accepted = 0
        self.refused = 0
        #: Offered so far, per phase (by the tick offered) and per service and size.
        self.offered_in: Dict[str, int] = {name: 0 for name, _, _ in PHASES}
        self.kinds: Dict[str, int] = {"URGENT": 0, "EXPRESS": 0, "LARGE": 0}
        #: Offers moved into a burst, and the bursts they formed (phase, block start).
        self.moved = 0
        self.bursts: set = set()
        self.gen: Any = None

    def install(self, eco: Any) -> "CoordArrivals":
        gen = eco.generator
        expected = [o.a_id for o in self.offers if o.tick == 0]
        present = sorted(pid for pid in eco.env.parcels)
        if present != expected or gen.created != len(expected):
            raise RuntimeError(f"initial dock differs from schedule: {present} vs {expected}")
        self.gen = gen
        gen.step = self.step          # this instance only
        return self

    def _offer(self, tick: int, offer: Offer) -> List[Parcel]:
        gen = self.gen
        self.offered += 1
        self.offered_in[phase_at(tick)] += 1
        if offer.tick != offer.a_tick:
            name = phase_at(tick)
            start = next(a for n, a, _b in PHASES if n == name)
            block = BURSTS[name][0]
            self.moved += 1
            self.bursts.add((name, start + ((tick - start) // block) * block))
        parcel_id = gen.ids.next("P")
        cell = gen._free_dock_cell()
        on_dock = len(gen.env.parcels_in(Zone.INTAKE))
        if cell is None or on_dock >= gen.max_on_dock:
            gen.refused += 1
            self.refused += 1
            gen.logger.emit(EventCategory.PARCEL, "arrival_refused", tick=tick,
                            actor="INTAKE_DOCK", reason="dock full", on_dock=on_dock,
                            refused_total=gen.refused)
            return []
        urgent, express, large = mix_at(offer.a_tick, self.complex)
        size = size_of(offer.size_roll, large)
        address = address_of(offer.a_id, self.seed, offer.label_roll, urgent, express, gen)
        if address.endswith(SERVICE_WORDS["URG"]):
            self.kinds["URGENT"] += 1
        elif address.endswith(SERVICE_WORDS["EXP"]):
            self.kinds["EXPRESS"] += 1
        if size is ParcelSize.LARGE:
            self.kinds["LARGE"] += 1
        parcel = Parcel(parcel_id=parcel_id, origin=Zone.INTAKE, size=size, address=address)
        parcel.stamp("arrived", tick)
        parcel.record(tick, "INTAKE_DOCK", "arrived", cell=cell.as_dict())
        gen.env.add_parcel(parcel, at=cell)
        gen.created += 1
        self.accepted += 1
        return [parcel]

    def step(self, tick: int, seed: int) -> List[Parcel]:
        out: List[Parcel] = []
        for offer in self.by_tick.get(int(tick)) or []:
            out.extend(self._offer(int(tick), offer))
        return out


class CoordFaults:
    """
    One variant beside the ecosystem, in the shape the runner calls
    (`before_tick`, `horizon`, `truth`, `rows()`, `status()`), with the
    read-only measurement (`measure`). Installed at construction.
    """

    def __init__(self, eco: Any, seed: int, scenario: str, ticks: int = RUN_TICKS) -> None:
        from types import SimpleNamespace

        from .acoord_measure import AgentLoad
        from .dk_scenarios import GroundTruth

        if scenario not in VARIANTS:
            raise ValueError(f"scenario is one of {tuple(VARIANTS)}, not {scenario!r}")
        self.eco, self.seed, self.scenario, self.horizon = eco, int(seed), scenario, int(ticks)
        cfg = eco.config
        self.arrivals = CoordArrivals(self.seed, scenario, self.horizon,
                                      mean_interval=float(cfg.get("arrival_interval", 40.0)),
                                      initial=int(cfg.get("initial_parcels", 14))).install(eco)
        #: No hospital consignment and no trailer; the ground truth reads empty ones.
        self.arrivals.hospital, self.arrivals.hospital_refused = [], []
        self.trailer = SimpleNamespace(urgent=[], unloaded_at=None, accepted=[], refused=0,
                                       remember_promises=lambda: None)
        self.applied: Dict[str, Dict[str, Any]] = {}
        self.truth = GroundTruth(eco, self)
        self.measure = AgentLoad(eco)

    def before_tick(self, tick: int) -> List[str]:
        tick = int(tick)
        self.measure.before_tick(tick)
        for name, a, _b in PHASES[1:]:
            if tick == a and name not in self.applied:
                self.applied[name] = {"tick": tick}
                self.eco.logger.emit(EventCategory.SIMULATION, "stress_fault_activated", tick=tick,
                                     actor="SIMULATION", study=STUDY, scenario=self.scenario,
                                     fault_id=f"PHASE-{name.upper()}")
                return [name]
        return []

    def _words(self, name: str) -> str:
        bursty, complex_ = VARIANTS[self.scenario]
        if name == "recovery":
            return "recovery: the Normal arrivals and mix again"
        parts = []
        if bursty:
            block, share, spread = BURSTS[name]
            parts.append(f"bursts every {block} ticks ({share:.0%} of arrivals in {spread} ticks)")
        if complex_:
            u, e, l = MIX[name]
            parts.append(f"urgent {u:.0%}, express {e:.0%}, large {l:.0%}")
        return f"{name}: " + ("; ".join(parts) if parts else "Normal arrivals and mix")

    def rows(self) -> List[Dict[str, Any]]:
        out = []
        for name, a, _b in PHASES[1:]:
            mech = "trigger" if name == "moderate" else "end" if name == "recovery" else "precursor"
            out.append({"tick": a, "mechanism": mech, "fault_id": f"PHASE-{name.upper()}",
                        "label": self._words(name),
                        "applied_at": (self.applied.get(name) or {}).get("tick")})
        return out

    def status(self) -> Dict[str, Any]:
        now = dict(self.truth.now)
        tick = int(self.eco.world.tick)
        arr = self.arrivals
        load = self.measure.snapshot(tick)
        return {
            "scenario": self.scenario, "precursor_from": STRESS_FROM, "trigger_at": STRESS_FROM,
            "first_reading": FIRST_READING, "until": STRESS_TO,
            "triggered_at": (self.applied.get("moderate") or {}).get("tick"),
            "phase": phase_at(tick), "bursty": arr.bursty, "complex": arr.complex,
            "offered": arr.offered, "accepted": arr.accepted, "refused_at_dock": arr.refused,
            "offered_total": sum(1 for o in arr.offers if o.tick > 0), "moved_into_bursts": arr.moved, "bursts": len(arr.bursts),
            "urgent": arr.kinds["URGENT"], "express": arr.kinds["EXPRESS"], "large": arr.kinds["LARGE"],
            "pending_requests": load["pending_total"],
            "oldest_request": load["oldest_pending"],
            "decisions_last_100": load["decisions_last_100"],
            "robots_productive": load["productive_now"],
            "stations": sorted(self.eco.env.stations),
            "dispatched": now.get("dispatched", 0),
            "backlog": now.get("backlog", 0),
            "parcels_late": now.get("parcels_late", 0),
            "turned_away": now.get("dock_refused", 0),
            "robots_out": now.get("robots_out", 0),
        }
