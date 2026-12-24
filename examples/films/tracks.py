"""Capture positions at the native one-second SUMO step, one process-local session at a time."""
from dataclasses import dataclass
from itertools import chain

from junctionrl.corridor import Corridor, mean_rates
from junctionrl.demand import PROFILES
from junctionrl.junction_env import JunctionEnv
from junctionrl.plans import Plan

from .networks import JUNCTIONS, TITLES, geometry

CROSS = "protected_cross"
SEED = 400007
FILMS = {
    "networks": "Five junctions, five stage plans",
    "mixed": "Sharing the junction",
    "signals": "From request to green",
    "corridor": "Following a platoon",
}


@dataclass(frozen=True)
class Actor:
    x: float
    y: float
    angle: float
    length: float
    width: float
    kind: str


@dataclass(frozen=True)
class Sample:
    second: int
    actors: dict[str, Actor]
    signals: tuple[str, ...]
    queue: int
    request: int | None


@dataclass
class Track:
    label: str
    network: dict
    samples: list[Sample]
    source: dict


def _sample(conn, network, queues, request=None):
    vehicle = conn.vehicle
    users = {v: Actor(*vehicle.getPosition(v), vehicle.getAngle(v), vehicle.getLength(v),
                      vehicle.getWidth(v), vehicle.getVehicleClass(v)) for v in vehicle.getIDList()}
    for p in conn.person.getIDList():
        users[f"person:{p}"] = Actor(*conn.person.getPosition(p), 0, 0, 0, "person")
    signals = tuple(conn.trafficlight.getRedYellowGreenState(n["id"]) for n in network["nodes"])
    return Sample(int(conn.simulation.getTime()), users, signals, sum(queues), request)


def _capture(label, *, layout=CROSS, seed=SEED, start=300, end=600, policy="queue", hold=3,
             mixed=False):
    network = geometry(layout, mixed)
    samples = []
    metadata = dict(layout=layout, seed=seed, demand="arterial", duration_s=900, interval=hold,
                    policy=policy, composition="mixed_urban" if mixed else "cars",
                    pedestrians=600 if mixed else 0)
    env = JunctionEnv(layout, duration=900, demand=PROFILES["arterial"], decision_s=hold,
                      composition=metadata["composition"], pedestrians=metadata["pedestrians"])

    def watch(conn, queues):
        if start <= env.time <= end:
            samples.append(_sample(conn, network, queues, action))

    try:
        env.reset(options={"sumo_seed": seed})
        env.on_second = watch
        while env.time < end:
            action = env.baseline(policy)
            env.step(action)
    finally:
        env.close()
    return Track(label, network, samples, metadata)


def _corridor():
    samples = []
    layout = "arterial3"
    network = geometry(layout)
    with Corridor(scenario=layout, seed=SEED, duration=900, demand="arterial") as sim:
        plan = Plan("coordinated", sim.count, sim.spacing, rates=mean_rates(layout, "arterial"))
        for _ in range(600):
            sim.advance(lambda: plan.step(sim.queues, sim.downstream))
            if sim.time >= 300:
                samples.append(_sample(sim._connection, network, chain.from_iterable(sim.queues)))
    return Track("Three signals", network, samples, dict(layout=layout, seed=SEED, demand="arterial",
                 duration_s=900, policy="coordinated", spacing_m=sim.spacing))


def scenes(film):
    """Yield consecutive scenes. Tracks within a scene share the same simulation clock."""
    if film == "networks":
        for name in JUNCTIONS:
            yield [_capture(TITLES[name], layout=name, start=330, end=410)]
    elif film == "mixed":
        yield [_capture("Mixed urban fleet", mixed=True)]
    elif film == "signals":
        yield [_capture("Eight stages")]
    elif film == "corridor":
        yield [_corridor()]
    else:
        raise ValueError(f"Unknown film {film!r}")
