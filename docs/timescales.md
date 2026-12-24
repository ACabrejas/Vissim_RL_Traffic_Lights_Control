# Does the queue remember the controller?

When you plot the queue at a traffic light over fifteen minutes, you will usually see waves rising and falling at regular intervals. It is tempting to treat that repeating period as a property of the arriving traffic and use it to choose a reinforcement learning discount horizon. Before making that leap, separate two different questions. One question asks how strongly the queue repeats under a steady signal timetable. The other asks how long a single change to the signal alters future queues when the timetable resumes.

Run `python examples/timescales.py` with the `sumo` extra installed to reproduce the [recorded output](results/timescales.json). Both experiments run inside `SingleCross` for 900 simulated seconds on the default `single_cross` layout and `balanced` demand profile, using the default `TwoStageTiming` rules of six-second minimum green, three-second extensions, three-second amber and zero all-red.

## Change the signal clock and watch the correlation move

For each of traffic seeds 1001, 1002 and 1003, the script runs two episodes with identical scheduled arrivals. One episode alternates north–south and east–west every 30 seconds, giving a 60-second cycle. The other alternates every 42 seconds, giving an 84-second cycle. In both runs the final three seconds of each half cycle show amber.

The script records north plus south halting counts at the end of every simulated second, subtracts the full-trace mean from every value and computes the biased autocorrelation at lags of 30, 42, 60 and 84 seconds. At lag `k`, it sums products of centred values `k` seconds apart and divides by the full sum of squared deviations across the 900-second trace.

| Signal cycle | Lag 30 s | Lag 42 s | Lag 60 s | Lag 84 s |
| --- | ---: | ---: | ---: | ---: |
| 60 s | −0.41 to −0.26 | −0.20 to −0.11 | +0.39 to +0.65 | −0.33 to −0.24 |
| 84 s | −0.25 to −0.15 | −0.40 to −0.37 | −0.13 to −0.02 | +0.57 to +0.69 |

The ranges cover the three traffic seeds. Under the 60-second cycle, the strongest positive correlation sits at lag 60 and lag 30 is strongly negative because north–south switches between green and red every half cycle. When the timetable changes to 84 seconds while the scheduled arrivals stay identical, the positive peak moves cleanly to lag 84 and the negative trough shifts to lag 42.

A prominent cycle in a queue trace can therefore reflect the controller schedule itself. These measurements remain descriptive because the `balanced` profile also varies its arrival rate across ten equal bins during the 900 seconds. Reading an autocorrelation peak alone cannot tell you how long the effect of one isolated decision survives.

## Delay a single switch by three seconds

To isolate one decision, the script replays the 60-second timetable from the start and delays a single changeover by three seconds at simulation time 267, 447 or 717 seconds. The outgoing stage holds green for three extra seconds, then shows its usual three seconds of amber. The next scheduled switch stays on the original clock, so the incoming stage loses three seconds of green and both runs display the same signal indications again six seconds after the intervention began.

Check how the zero-based sample index maps to simulated seconds. Because `samples[0]` records the second ending at time 1, the slice `base[:267]` covers seconds 1 through 267 before the intervention. The script asserts that every sample in that shared prefix agrees exactly between the baseline and delayed runs, and that `stage` and `indication` match on every second from `start + 6` onward.

| Elapsed seconds after switch | 1 to 3 | 4 to 6 | 7 to 30 | 31 to 33 |
| --- | --- | --- | --- | --- |
| Scheduled run | Amber | New green | New green | Amber |
| Delayed run | Old green | Amber | New green | Amber |

For each second of the 120-second follow-up, the script subtracts the baseline total halting count across all four approaches from the delayed total halting count, then sums those differences in four 30-second blocks. Negative numbers indicate fewer accumulated vehicle-seconds of halting in the delayed run. On traffic seed 1001, the three interventions produced distinct patterns.

| Switch at | 1 to 30 s | 31 to 60 s | 61 to 90 s | 91 to 120 s |
| --- | ---: | ---: | ---: | ---: |
| 267 s | −12 | −27 | −31 | −39 |
| 447 s | +39 | +2 | 0 | −1 |
| 717 s | +8 | −9 | −1 | +8 |

Holding the outgoing green longer reduced total halting steadily over all four windows at second 267, added 39 vehicle-seconds immediately at second 447 before settling near zero, and oscillated between small gains and losses at second 717. Seed choice matters just as much as timing within the episode. At second 267, the same three-second delay gave a negative 120-second sum on seed 1003 and a positive sum on seed 1002. Even with identical departure schedules, downstream vehicle interactions and shifts in the order of simulator random draws can keep small differences alive after the signals realign. With a 120-second follow-up, the experiment also stops observing before deciding whether the divergence at second 267 has ended.

## See how half-life changes the score of one intervention

Now apply the [end-of-second discount weights](timing.md) from `discounted_interval` relative to the moment of the switch at second 267. Each half-life weights the exact same 120 one-second queue differences differently.

| Seed | Switch at | Half-life 15 s | Half-life 60 s | Half-life 120 s |
| --- | ---: | ---: | ---: | ---: |
| 1001 | 267 s | −5.16 | −48.44 | −71.79 |
| 1002 | 267 s | +14.05 | +18.84 | +20.20 |
| 1003 | 267 s | −13.92 | −36.83 | −42.65 |

On seed 1001, the savings grew larger in the later 30-second windows (−12, then −27, −31 and −39). A 15-second half-life heavily shrinks those late savings and leaves a score of −5.16 discounted vehicle-seconds, while a 120-second half-life retains much more of them at −71.79. Do not rank half-lives by the magnitude of those numbers. Larger magnitudes simply reflect higher weight on later seconds, and on seed 1002 the longer half-life retained more penalty (+20.20 against +14.05).

This single-layout example motivates a wider check across road geometries and a longer follow-up window in [switch response across four layouts](switch-response.md). When you later need to choose a discount horizon for reinforcement learning, train separate policies with within-decision rewards and elapsed-time continuation weights, then evaluate them on common undiscounted traffic metrics across independent training and evaluation seeds. See the [reporting guidelines for learned policies](agents.md#report-learned-controller-performance) before drawing conclusions from a training curve.
