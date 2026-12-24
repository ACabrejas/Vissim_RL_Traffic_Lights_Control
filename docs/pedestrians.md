# Pedestrians in SUMO

Set `pedestrians` to an integer from 0 to 3,600 persons per hour per junction to place foot traffic on signal-controlled crossings. The parameter defaults to zero and works across all 13 SUMO layouts (five isolated junctions, four `SingleCross` variants and four corridor layouts) alongside any vehicle fleet. Supplying a negative number, a float or a value above 3,600 raises a `ValueError` immediately when constructing the environment.

```python
from junctionrl.junction_env import JunctionEnv

with JunctionEnv("protected_cross", pedestrians=360, composition="mixed_urban") as env:
    _, info = env.reset(options={"sumo_seed": 42})
    done = False
    while not done:
        _, _, done, _, info = env.step(env.baseline("fixed"))
    print(info["traffic_metrics"]["pedestrians"])
```

## Sidewalks and walking paths

Enabling positive pedestrian demand invokes `netconvert` with `--sidewalks.guess`, `--sidewalks.guess.max-speed 40` and `--crossings.guess`. Those options add 2 m pedestrian-only sidewalk lanes along each road arm and signal-controlled crosswalks across every approach. Because `netconvert` inserts each sidewalk at lane index zero, vehicle lanes shift upward by one index whenever pedestrians are enabled. If you inspect raw SUMO lane identifiers directly inside `env.network.lanes` or TraCI subscriptions, expect vehicle lane `_0` to become `_1`.

SUMO links adjacent sidewalks through walking areas at each corner. Every scheduled walker uses the synthetic `sidewalk-walker` type (`maxSpeed="1.4"`, `speedFactor="1"`, `speedDev="0"`), spawns 4 m from one end of a crosswalk approach, crosses one road arm in either direction and finishes 4 m along the opposite sidewalk. Arrival trials and crossing selections draw from separate per-junction random streams derived from the SUMO seed (`walk-times` and `walk-routes`). Turning pedestrians on preserves the scheduled vehicle IDs, departure times and route choices from the vehicle-only run so you can compare mixed and vehicle-only episodes fairly.

## Exclusive phase and clearance

JunctionRL serves walkers through an exclusive all-walk phase managed by `PedestrianService`. A walker approaching or waiting near a crossing requests that phase, though vehicles hold priority until at least 25 vehicle-service seconds have elapsed and every active vehicle green has met its configured `minimum_green_s`. Once the service accepts the request, outgoing vehicle movements show 3 seconds of amber followed by all-red.

Before walkers receive a green WALK signal, the junction must pass a vehicle-clearance check. Every internal vehicle lane (including both halves of a split turn) must report occupancy of at most `1e-9` for 4 consecutive seconds. Checking lane occupancy catches long vehicle tails that still overhang the junction even after their front bumper exits the internal path. If lingering vehicles keep the junction occupied for 16 seconds, `PedestrianService` defers the request, increments `deferred_walk_phases` and returns green to vehicles so congestion can unwind.

When the box clears in time, pedestrians receive 10 seconds of WALK across every crossing simultaneously, followed by a mandatory **pedestrian clearance** interval before vehicles return. The clearance length equals the longest crossing in metres divided by 0.8 m/s, rounded up to the next whole second, with 2 extra seconds added. Consider a junction whose widest road crossing measures 14 m. Dividing 14 by 0.8 gives 17.5 seconds, rounding up yields 18 seconds and adding the 2-second margin sets pedestrian clearance to 20 seconds. Vehicle service resumes only after both that full duration has elapsed and zero walkers remain on any crossing edge. While a pedestrian phase runs, the vehicle signal clocks pause so active stages retain their green-age accounting. In corridors, every junction pauses together, keeping relative fixed-plan offsets intact. Meanwhile, elapsed simulation time and vehicle queue accumulation continue to tick every second.

## Read pedestrian measurements

The environment enables junction and intermodal collision checking via `--collision.check-junctions true` and `--intermodal-collision.action warn`, then stores summary counts under `info["traffic_metrics"]["pedestrians"]`. Compare `scheduled`, `departed`, `entered_crossing`, `completed_crossing`, `arrived` and `unfinished` in order to verify how many walkers moved through the crosswalk before the cutoff. Both `mean_arrival_travel_time_s` and `mean_arrival_wait_s` average over completed walks alone, returning `None` when zero walkers finish in time. Operational counts include `walk_phases`, `deferred_walk_phases` and total `service_seconds` spent outside vehicle green. Safety checks appear in `vehicle_person_collisions` and `vehicle_collisions`. Remember that the observation vector and action space keep their vehicle-only dimensions, so a learning policy never selects the walk phase directly and never observes pedestrian counts in its default observation.

## Vehicle composition

Combine pedestrian demand with mixed vehicle classes by setting `composition` to a preset name or a custom probability mapping.

| Preset | Cars | Delivery vans | Buses | Trucks |
| --- | ---: | ---: | ---: | ---: |
| `cars` | 100% | 0% | 0% | 0% |
| `mixed_urban` | 83% | 10% | 4% | 3% |
| `freight` | 65% | 15% | 0% | 20% |
| `bus_corridor` | 80% | 6% | 12% | 2% |

These shares represent illustrative mixes. To define your own fleet, pass a mapping such as `composition={"passenger": 0.9, "bus": 0.1}` using any subset of `passenger`, `delivery`, `bus` and `truck`. Values must stay between zero and one and sum to one (within floating-point tolerance `1e-9`). Any unknown key or incorrect total raises a `ValueError` during fleet assignment.

A separate random stream derived from the traffic seed (`vehicle_composition`) assigns a class after departure times and routes are fixed. Larger vehicles take more road space and accelerate more slowly, which can delay entry onto a busy approach and keep internal lanes occupied longer during the 16-second pedestrian clearance check. SUMO supplies the default physical dimensions and dynamics for each [vehicle class](https://sumo.dlr.de/docs/Vehicle_Type_Parameter_Defaults.html). Buses travel inside ordinary mixed traffic without passenger service, roadside stops or timetables. To examine how queues, offsets and spillback evolve along linked junctions, continue to the [SUMO corridor tutorial](sumo-corridor.md) or review geometry effects in [layouts](layouts.md).
