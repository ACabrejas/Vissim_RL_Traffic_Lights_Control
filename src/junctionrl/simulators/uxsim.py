"""Replay a fixed signal plan using UXsim link transfers."""

from junctionrl.control import TwoStageTiming
from junctionrl.demand import APPROACHES, PROFILES, iter_departures
from junctionrl.rewards import queue_sum
from junctionrl.observations import Sample


def run(*, seed=1001, duration=600, demand=PROFILES["balanced"], timing=TwoStageTiming(), on_sample=None):
    from uxsim import World

    if type(duration) is not int or duration < 1:
        raise ValueError("duration must be a positive integer number of seconds")
    world = World(
        deltan=1, reaction_time=1, tmax=duration, random_seed=seed,
        print_mode=0, save_mode=0, show_mode=0,
    )
    # No phase expires automatically. The shared timing plan sets every change.
    closed = 2
    cross = world.addNode("cross", 0, 0, signal=[duration + 1] * 3)
    coordinates = ((0, 1), (1, 0), (0, -1), (-1, 0))
    incoming = {}
    for index, (direction, (x, y)) in enumerate(zip(APPROACHES, coordinates, strict=True)):
        origin = world.addNode(f"i{direction}", x, y)
        destination = world.addNode(f"o{direction}", x, y)
        incoming[direction] = world.addLink(
            f"in_{direction}", origin, cross, length=992.8, free_flow_speed=13.89,
            signal_group=[index % 2],
        )
        world.addLink(f"out_{direction}", cross, destination, length=992.8, free_flow_speed=13.89)

    opposite = dict(zip(APPROACHES, ("S", "W", "N", "E"), strict=True))
    scheduled = 0
    for second, direction in iter_departures(demand, seed, duration):
        world.addVehicle(f"i{direction}", f"o{opposite[direction]}", second)
        scheduled += 1

    stage = 0
    time = 0
    queue_reward = 0.0
    while time < duration:
        for interval in timing.fixed(stage):
            # UXsim gates link transfers and has no separate amber indication.
            cross.signal_phase = interval.stage if interval.indication == "green" else closed
            cross.signal_t = 0
            for _ in range(min(interval.seconds, duration - time)):
                world.exec_simulation(duration_t2=1)
                time += 1
                queues = tuple(
                    sum(vehicle.v < 0.1 for vehicle in link.vehicles) for link in incoming.values()
                )
                queue_reward += queue_sum(queues)
                if on_sample is not None:
                    on_sample(Sample(time, interval.stage, interval.indication, queues))
        stage = 1 - stage

    return {
        "scheduled": scheduled,
        "arrived": sum(vehicle.state == "end" for vehicle in world.VEHICLES.values()),
        "mean_queue_vehicles": -queue_reward / duration if queue_reward else 0.0,
        "queue_reward_vehicle_seconds": queue_reward,
    }
