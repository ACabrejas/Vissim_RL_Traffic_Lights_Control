"""Compare simultaneous and travel-time-offset fixed greens in UXsim."""

import argparse
import json
from statistics import mean

from junctionrl.control import TwoStageTiming


TIMING = TwoStageTiming(all_red_s=2)
SPEED_M_S = 12
LINK_LENGTH_M = 180
TRAVEL_TIME_S = round(LINK_LENGTH_M / SPEED_M_S)
CLOSED_PHASE = 2
APPROACHES = ("west_arterial", "west_cross", "east_arterial", "east_cross")
ROUTES = {
    "through": ("west_arterial", "east_arterial", "east_exit"),
    "west_cross": ("west_cross", "west_cross_exit"),
    "east_cross": ("east_cross", "east_cross_exit"),
}


def cycle_plan():
    """Expand the shared timing plan to one entry per simulated second."""
    return tuple(
        (interval.stage, interval.indication)
        for stage in (0, 1)
        for interval in TIMING.fixed(stage)
        for _ in range(interval.seconds)
    )


def departure_schedule(duration):
    """One through vehicle every 5 s and one on each cross street every 9 s."""
    return tuple(sorted(
        (second, movement)
        for movement, start, headway in (("through", 0, 5), ("west_cross", 2, 9), ("east_cross", 6, 9))
        for second in range(start, duration, headway)
    ))


def run(*, duration, offset_s, departures, on_sample=None):
    from uxsim import World

    world = World(deltan=1, reaction_time=1, tmax=duration, random_seed=0,
                  print_mode=0, save_mode=0, show_mode=0)
    # Only the externally controlled phases can permit a transfer.
    for name, x in (("west", 0), ("east", LINK_LENGTH_M)):
        world.addNode(name, x, 0, signal=[duration + 1] * 3)
        world.addNode(f"{name}_north", x, 120)
        world.addNode(f"{name}_south", x, -120)
        world.addLink(f"{name}_cross", f"{name}_north", name, length=120,
                      free_flow_speed=SPEED_M_S, signal_group=[1])
        world.addLink(f"{name}_cross_exit", name, f"{name}_south", length=120,
                      free_flow_speed=SPEED_M_S)
    world.addNode("arterial_entry", -120, 0)
    world.addNode("arterial_exit", LINK_LENGTH_M + 120, 0)
    world.addLink("west_arterial", "arterial_entry", "west", length=120,
                  free_flow_speed=SPEED_M_S, signal_group=[0])
    world.addLink("east_arterial", "west", "east", length=LINK_LENGTH_M,
                  free_flow_speed=SPEED_M_S, signal_group=[0])
    world.addLink("east_exit", "east", "arterial_exit", length=120, free_flow_speed=SPEED_M_S)

    vehicles = {movement: [] for movement in ROUTES}
    for second, movement in departures:
        route = [world.get_link(name) for name in ROUTES[movement]]
        vehicle = world.addVehicle(route[0].start_node, route[-1].end_node, second)
        vehicle.enforce_route(route, set_avoid=True)
        vehicles[movement].append(vehicle)

    nodes = [world.get_node(name) for name in ("west", "east")]
    incoming = [world.get_link(name) for name in APPROACHES]
    plan = cycle_plan()
    queue_seconds = dict.fromkeys(APPROACHES, 0)
    for second in range(duration):
        for node, delay in zip(nodes, (0, offset_s), strict=True):
            stage, indication = plan[(second - delay) % len(plan)]
            node.signal_phase = stage if indication == "green" else CLOSED_PHASE
            node.signal_t = 0
        world.exec_simulation(duration_t2=1)
        queues = [sum(vehicle.v < 0.1 for vehicle in link.vehicles) for link in incoming]
        for name, queue in zip(APPROACHES, queues, strict=True):
            queue_seconds[name] += queue
        if on_sample is not None:
            on_sample(second + 1, tuple(node.signal_log[-1] for node in nodes), tuple(queues))

    movements = {}
    for movement, flow in vehicles.items():
        arrived = [vehicle for vehicle in flow if vehicle.state == "end"]
        movements[movement] = {
            "scheduled": len(flow),
            "arrived": len(arrived),
            "awaiting_insertion": sum(vehicle.state in {"home", "wait"} for vehicle in flow),
            "mean_arrived_travel_s": mean(vehicle.travel_time for vehicle in arrived) if arrived else None,
        }
    return {
        "offset_s": offset_s,
        "mean_queue_vehicles": sum(queue_seconds.values()) / duration,
        "queue_vehicle_seconds_by_approach": queue_seconds,
        "arrived": sum(flow["arrived"] for flow in movements.values()),
        "movements": movements,
    }


def compare(duration=600):
    if type(duration) is not int or duration < 1:
        raise ValueError("duration must be a positive integer number of seconds")
    departures = departure_schedule(duration)
    return {
        "duration_s": duration,
        "cycle_s": len(cycle_plan()),
        "inter_signal_length_m": LINK_LENGTH_M,
        "free_flow_speed_m_s": SPEED_M_S,
        "free_flow_travel_s": TRAVEL_TIME_S,
        "scheduled": len(departures),
        "simultaneous": run(duration=duration, offset_s=0, departures=departures),
        "coordinated": run(duration=duration, offset_s=TRAVEL_TIME_S, departures=departures),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args(argv)
    if args.seconds < 1:
        parser.error("--seconds must be positive")
    print(json.dumps(compare(args.seconds), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
