# How long does a switch delay affect queues?

The [single-layout timing example](timescales.md) showed that delaying one switch by three seconds helped at one moment and hurt at another, and that differences were still visible 120 seconds later on `single_cross`. This study widens the view to four SUMO layouts and doubles the observation window to 240 seconds. It asks how much queues diverge when one switch is held three seconds longer under a steady 60-second plan, and whether the queues settle back into agreement before follow-up ends.

From the repository root with the `sumo` extra installed, run `python examples/switch_response.py` to print the JSON measurements. The [recorded output](results/switch-response.json) was produced on Windows with SUMO 1.29.0 and in-process `libsumo`.

## Protocol fixed before evaluation

The study compares all four two-stage layouts described in [layouts](layouts.md). `single_cross` provides the 1,000 m straight baseline. `short_blocks` cuts each arm to 150 m. `right_turns` adds a 25% right-turn share from a shared single lane. `arterial_lanes` gives the north and south approaches two lanes in each direction while keeping one lane east and west.

Every approach receives a constant scheduled rate of 300 vehicles per hour throughout a 720-second episode using `DemandProfile(((300,),) * 4)`. Because `iter_departures` runs independent Bernoulli trials each second, each approach sees five scheduled vehicles per 60-second cycle on average, leaving headroom to clear the queue during 27 seconds of green. Traffic seeds 2003, 2027, 2053 and 2081 run on every layout. Within each seed, every layout receives identical departure times and approaches. On `right_turns`, a separate random stream assigns turns per seed so the arrival clock matches the other layouts. Before interpreting treatment effects, the script records baseline admission counts and mean total queues in an early window (seconds 181 to 300) and a late window (seconds 601 to 720) to check for steady congestion buildup.

Every episode begins with north–south green and alternates 27 seconds of green with three seconds of amber per axis and zero all-red. For each seed and layout, the script replays four treated episodes that delay a single switch at 327, 357, 417 or 447 seconds. Each seed therefore tests two north–south extensions and two east–west extensions. Holding the outgoing green three seconds longer delays its amber, and the following amber stays on the original timetable so the incoming green loses three seconds. Both runs match again six seconds after the scheduled switch. The script verifies identical pre-intervention histories, exact delivery of the six altered signal seconds and full realignment thereafter in every pair.

Follow-up spans 240 seconds after the scheduled switch. Each second, the script subtracts the baseline halting count from the delayed halting count separately on north–south and east–west. Summing the absolute differences across both axes yields absolute divergence in vehicle-seconds, preventing a gain on one axis from cancelling a loss on the other. Summing the signed differences yields net change in vehicle-seconds. The script totals both metrics across five windows covering seconds 1–30, 31–60, 61–120, 121–180 and 181–240.

To summarise duration, the script logs `last_observed_divergence_s`, the final second inside follow-up where either axis differs from the baseline. The return criterion requires an entire 60-second cycle of matching axis queues at the end of follow-up. Because the window closes at second 240, the last divergent second must fall at or before second 180 for 60 equal seconds to remain. Any pair with a divergence after second 180 is marked `right_censored` because we only know the response had not met the return criterion by the cutoff. Pairs with zero observed divergence receive a duration of zero. Keep in mind that the four switch times within a seed reuse a single baseline and arrival trace, so the 16 pairs per layout come from only four independent demand seeds. Report these numbers as descriptive statistics.

## Read one paired replay first

Before looking at layout averages, trace a single pair from [switch-response.json](results/switch-response.json) so the units and cancellation rule stay concrete. On `single_cross` with seed 2003, delaying the north–south switch at second 327 gave north–south three extra seconds of green and took three seconds from east–west.

| Follow-up window | N–S signed (veh-s) | E–W signed (veh-s) | Net (veh-s) | Absolute divergence (veh-s) |
| --- | ---: | ---: | ---: | ---: |
| 1–30 s | −27 | +18 | −9 | 45 |
| 31–60 s | −4 | −3 | −7 | 11 |
| 61–120 s | +5 | +1 | +6 | 10 |
| 121–180 s | +13 | +3 | +16 | 18 |
| 181–240 s | −2 | +29 | +27 | 33 |

In the first 30 seconds, north–south saved 27 vehicle-seconds while east–west lost 18. The net score of −9 hides most of that redistribution, while the absolute divergence of 45 vehicle-seconds captures the full disruption across both axes. Notice also that in the final minute, long after the signals realigned at second 333, east–west still differed by +29 vehicle-seconds. That pair recorded `last_observed_divergence_s` of 240 and is therefore right-censored.

## Results across the four layouts

Each row summarises 16 paired replays. The first five numeric columns report mean absolute divergence in vehicle-seconds across both axes. The net column shows the minimum and maximum signed total over the full 240-second follow-up, where positive numbers mean more accumulated halting in the delayed run.

| Layout | 1–30 s | 31–60 s | 61–120 s | 121–180 s | 181–240 s | Net range | Right-censored |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `single_cross` | 28.3 | 7.6 | 8.6 | 12.1 | 13.6 | −51 to +34 | 16/16 |
| `short_blocks` | 23.9 | 4.6 | 8.1 | 4.2 | 6.2 | −21 to +62 | 15/16 |
| `right_turns` | 29.0 | 7.8 | 8.3 | 7.1 | 11.3 | −37 to +61 | 16/16 |
| `arterial_lanes` | 32.2 | 7.9 | 9.3 | 8.7 | 9.3 | −53 to +50 | 15/16 |

Divide the window totals by window length to compare rates on a common per-second scale. The first 30 seconds averaged 0.80 to 1.07 vehicles of absolute queue divergence per second across layouts, dropping to 0.10 to 0.23 vehicles per second in the final minute. That steep drop shows the main response arriving right after the delayed switch, followed by smaller residual differences several cycles later.

Only two of the 64 pairs satisfied the return criterion before the cutoff. On `short_blocks` (seed 2003, switch at 447 s, north–south extended), the last divergent second was 155, leaving 85 matching seconds. On `arterial_lanes` (seed 2027, switch at 447 s, north–south extended), the last divergent second was 169, leaving 71 matching seconds. Even those two results only guarantee equality of axis-level halting counts, which can hide shifting imbalances between individual approaches or vehicles still moving through the junction.

## Check admission and geometry effects

Across all four layouts and seeds, episodes scheduled 228 to 258 vehicles and inserted all scheduled trips except one on seed 2053, where 227 of 228 entered on every layout. Baseline mean total queues across the four seeds ranged from 2.23 to 3.00 vehicles in seconds 181–300 and from 3.02 to 3.72 vehicles in seconds 601–720. Those modest totals indicate low congestion and almost complete admission at 300 vehicles per hour per approach.

Comparing raw finished-trip counts across layouts still requires caution. On seed 2003, every layout scheduled and inserted 245 vehicles in the baseline run, yet `single_cross` recorded 181 arrived trips while `short_blocks` recorded 230. Those extra 49 finished trips reflect the shorter 150 m exit arms allowing vehicles to leave the network sooner before the 720-second clock stops. Always keep comparisons of raw trip counts inside a single layout.

## What these findings leave open

The signed net change spanned both negative and positive values on every layout, from −53 to +50 on `arterial_lanes` and −21 to +62 on `short_blocks`. Small differences persisting into seconds 181–240 can come from genuine queue propagation, downstream vehicle interactions or subtle changes in the ordering of simulator random draws after the delayed switch. Separating traffic memory from simulator randomness would require dedicated controls beyond paired replay.

Because 62 of 64 pairs remained right-censored at second 240, this study bounds the question of how quickly queues converge without assigning a single universal decay time. When choosing a discount horizon for a learning controller, evaluate candidate horizons through matched training and held-out evaluation runs under the [reporting rules for trained agents](agents.md#report-learned-controller-performance) and review the candidate algorithms in [choosing a learning method](methods.md).
