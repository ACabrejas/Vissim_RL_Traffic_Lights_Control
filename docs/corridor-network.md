# How JunctionRL builds and measures a corridor

In the [previous exercise](sumo-corridor.md), tightening the spacing of a two-signal arterial from 180 m to 45 m changes how quickly a queue fills the link between signals. Before interpreting a jump in blocked-link seconds or a drop in arrivals, you need to separate physical road geometry from the way each metric counts vehicles. This chapter walks through the generated SUMO networks, the seeded demand streams, the signal interface and the exact boundary of every recorded measurement.

## Set up the simulator backend

Install the optional SUMO dependencies with `python -m pip install -e ".[sumo]"`. On Windows, JunctionRL defaults to in-process `libsumo`, which runs SUMO inside the Python process with low communication overhead. On Linux, it defaults to `traci`, which talks to a separate SUMO executable. You can select either backend explicitly through the `RL_TSC_BACKEND` environment variable. If you select `libsumo` on Linux, make sure the installed `libsumo` package matches your SUMO version. Remember one process-level constraint when scripting batches under `libsumo`. Only one simulation can remain active per Python process, so always close one episode before opening the next. Network generation invokes SUMO's `netconvert` tool once per unique combination of layout, spacing and pedestrian option, caching up to 16 generated networks in memory for the life of the process.

## Compare the four generated layouts

All corridor experiments share a single generator in `src/junctionrl/corridor_network.py`. Each exercise in the manual selects one of the four layouts below, moving from an isolated junction to longer roads and shorter storage blocks.

| Layout | Signal geometry | Default centre spacing |
| --- | --- | ---: |
| `tee` | One junction with no north approach. East and west traffic goes straight. South traffic turns right to the east. | None |
| `pair` | Two four-leg signals along a north–south arterial | 180 m |
| `arterial3` | Three four-leg signals along a north–south arterial | 180 m |
| `short_pair` | Two four-leg signals with shorter storage between junctions | 45 m |

Every directed road has one lane with a 12 m/s speed limit. North and south terminal arms measure 180 m from the outer junction centres to the entry and exit boundaries. East and west side arms measure 150 m from each junction centre. On the four-leg layouts, arterial traffic travels through every signal in both directions while each cross street carries local east–west and west–east traffic. Turnarounds are disabled through `--no-turnarounds`, and SUMO models vehicle trajectories across the interior of each junction.

The `spacing` argument sets the centre-to-centre distance in metres between consecutive signals. Notice the physical difference between nominal spacing and usable storage. Because `netconvert` carves out the junction box around each intersection centre, the actual lane length between consecutive stop lines is shorter than the centre-to-centre spacing. Multi-signal layouts require a finite spacing of at least 25 m so the two intersections and intervening storage fit cleanly. Supplying `spacing` to `tee` raises a `ValueError`, because a single junction has no inter-signal distance and reports zero spacing in saved records.

## Trace how arrivals stay matched

Demand profiles define per-approach hourly arrival rates across equal-duration time bins. For every simulated second and every active approach, a seeded Bernoulli trial decides whether a vehicle is scheduled to depart. The north and south arterial boundary streams reuse the same single-junction schedule as the isolated intersection modules. Cross streets draw from separate per-junction streams seeded from the episode seed and junction index. That separation is a deliberate experimental choice. Changing the signal plan, adjusting `spacing` or extending `pair` southwards into `arterial3` preserves the scheduled departures on shared approaches for the same seed and horizon. On `tee`, the remaining approaches keep their compass rate assignments while the absent north arm generates zero arrivals.

Python callers can pass a custom `DemandProfile` object directly to `junctionrl.corridor_run.run` in place of a profile name. The returned JSON record stores the hourly rate bins under `demand`, keyed by compass direction (`N`, `E`, `S` and `W`), so the exact input schedule travels with the saved measurements.

## Send indications and verify non-conflicting movements

Low-level code drives a corridor episode through `Corridor.advance`, passing one indication per junction in north-to-south order. The indications `G0` and `Y0` grant green and amber to the north–south axis, `G1` and `Y1` serve the east–west axis, and `R` sets every movement to red. The caller controls all amber and all-red clearance durations. During network generation, JunctionRL inspects the link indices, controlled movements and foe bitmasks produced by `netconvert` and rejects any generated state in which two movements served together conflict.

Each episode launches SUMO with `--time-to-teleport -1` so stuck vehicles remain on the road for inspection, `--collision.action warn` so collisions are flagged and `--tripinfo-output.write-unfinished true` so incomplete trips are still written at the horizon. Two lifecycle rules prevent silent data corruption. Create a fresh `Corridor` instance for every episode and call `advance` only while `time` is strictly less than `duration`. Read `metrics()` after the final second while still inside the `with` block. Calling `metrics()` closes the SUMO connection first so `trips.xml` flushes to disk before parsing, and calling it outside the context fails because the temporary directory has already been cleaned up.

## Read every metric alongside its boundary

Every measurement in `Corridor.metrics()` summarises a specific physical event inside a well-defined boundary. Read them together so you notice when a boundary shifts.

Incoming and receiving queues count halted vehicles travelling below 0.1 m/s on each lane at the end of each simulated second. Rows follow north, east, south, west order for each junction from north to south. For an incoming approach, the paired downstream observation reads the halted count on the receiving lane for its modelled movement. Through movements pair with the opposite leg on four-leg layouts, while the south approach of `tee` pairs with the east leg. The absent north arm of `tee` reports zero in both incoming and downstream arrays. The network metric `mean_queue_vehicles` sums every incoming lane once per second, including the inter-signal links between junctions, then divides by episode duration in seconds.

The `mean_side_queue_vehicles` metric isolates cross-movement waiting. On four-leg junctions it sums the east and west incoming approaches. On `tee` it covers the south incoming approach, which serves the turning leg against the main east–west road.

Internal link blocking targets spillback risk. The `blocked_internal_link_seconds` counter checks every directed lane between two signals at the end of each second. Whenever a halted vehicle travelling below 0.1 m/s has its front within 12 m of the upstream lane start, that lane adds one lane-second. Twelve metres corresponds roughly to two stopped passenger cars with gaps. Consider how the same 12 m boundary behaves on two layouts. On `pair` at 180 m spacing, a queue needs to fill nearly the entire block before a vehicle halts near the upstream start. On `short_pair` at 45 m spacing, a much smaller platoon reaches that same 12 m band within seconds. The counter measures lane occupancy near the entrance as a storage proxy, and it stops short of proving that a specific upstream vehicle was prevented from entering the link.

Trip counts and stops come from SUMO's `tripinfo` output. When an upstream queue reaches a terminal entry boundary, SUMO delays scheduled departures outside the network. The `inserted` count therefore captures vehicles that actually entered by the cutoff, including trips still travelling when the simulation stopped. The `stops` total sums SUMO's `waitingCount` over every inserted trip, so halted events by unfinished vehicles are included too. By contrast, `mean_arrival_travel_time_s` averages `duration` from insertion to completion exclusively over trips that arrived before the horizon. Always compare `scheduled`, `inserted` and `arrived` counts before trusting a change in mean arrival travel time, and check `teleports` to confirm no vehicles jumped past congestion.

Time–space traces track southbound through vehicles whose IDs begin with `N.` and measure their distance south from the `north` entry boundary. Stop-line positions come from the actual SUMO lane shapes measured from that same origin, keeping the visual line aligned with the physical stop bar. Because `tee` has no southbound through route, calling `positions()` on a T-junction episode returns an empty dictionary.

With the road geometry and measurement rules clear, move to the [signal plans guide](signal-plans.md) to compare five ways of setting the lights across the same corridor layouts.
