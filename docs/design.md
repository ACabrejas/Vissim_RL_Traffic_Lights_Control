# Design an experiment

In the first lesson you could inspect two controllers on a single traffic sequence. Suppose a colleague now asks whether a policy trained to reduce long queues would give drivers on the side road a better chance of getting through. What would you need to change in that exercise to give a useful answer?

## Decide what counts as improvement

Consider two lanes with six waiting vehicles between them. In the first snapshot the queues are three and three. In the second they are six and zero. Summing the counts gives six in both snapshots. Summing their squares gives eighteen and thirty-six. The second formula penalises concentration, which is one reason to try it on a road where queues build up unevenly.

There is still a problem. A long wait on the side road can occur with a queue of one. The same driver may have been there for several cycles while the controller kept serving a busy approach. A single queue snapshot cannot reveal that history. To answer your colleague, measure waiting by approach over time. Check which drivers were still waiting when the simulation ended. If the standard report lacks that breakdown, arrange to record it before you collect the full dataset. The [reward catalogue](reward-reference.md) tells you which quantities can be reconstructed from each kind of record.

Suppose the question is whether a controller can reduce long waits by penalising large lane queues. Changing the reward, observation, decision interval and demand at the same time would leave several plausible explanations for any result. Vary one factor or predefine a factorial comparison and keep the other inputs matched.

## Write the question down first

| Decision | Record before training |
| --- | --- |
| Intervention | Reward formula, measurements, units, time window and scaling |
| Primary outcome | E.g. total vehicle time loss accrued through a specified horizon |
| Service constraints | Minimum green, intergreens, permissible movements, pedestrian service |
| Population | Scheduled or admitted traffic, vehicle classes and pedestrians |
| Comparison | Reference programmes, permitted phases, sensor access, calibration budget |
| Uncertainty | Number of learners, demand draws, pairing and summarisation |
| Generalisation | Which layouts, demand profiles and seeds are held back |
| Stopping rule | Training budget, checkpoint selection and invalid-run criteria |

Choose a primary outcome before inspecting the held-out data. Record complementary outcomes such as vehicles waiting outside the network, unresolved journeys, approach waits and pedestrian delay. A lower mean among completed journeys can coincide with more people waiting at the end.

## Choose the time horizon

Draw the arrival profile and the expected period of saturation. Allow enough time for the queue to form and discharge if the question concerns recovery. For an established peak, introduce a warm-up period and define exactly which vehicles and observations contribute to evaluation. For a controller taking over an empty junction, the transient belongs to the task. The example runner begins from empty and includes the whole episode. A new warm-up protocol needs explicit implementation and checks.

Inspect a pilot's cumulative arrivals and departures, boundary queues, completed cycles and uninserted vehicles. Lengthening an episode can stretch demand bins. If testing horizon effects, keep the arrival schedule on the common prefix fixed. Test the measurement window separately from the traffic generator.

## Compare two timetables on paper

Imagine that a decision takes six seconds and the episode lasts ten minutes. That gives 100 decisions. With a three-second interval, the learner makes 200 requests during the same traffic exposure. If you keep the rollout size at 200 decisions in both cases, the first learner sees two episodes before its first update while the second sees one. A difference in performance could now arise from either the signalling opportunities or the learning schedule.

Use a table of time, requests, episodes and optimiser updates when planning a comparison. Decide which quantity answers your question. Equal hours of simulated demand may suit a traffic engineer. Equal numbers of interactions may suit a study of how efficiently a learner uses data.

## Decide how often to act

Distinguish the interval between requests from the interval between accepted changes. With a held request a change can begin between decisions. Count actual green changes, starts of clearance, decisions and boundaries at which an immediate switch is possible. For controlled comparisons specify whether the budget fixes simulated time, decisions, updates or wall time.

To keep a discount time of τ seconds, use γ = exp(−Δ/τ) over a fixed hold of Δ seconds. Count offsets from zero in the experiment runner. Weight the reward at offset k by exp(−k/τ) within that hold. Using only the outer factor preserves the timing of bootstrap values but changes the relative weight of intermediate rewards. If a trace factor also decays exponentially, the rates of decay add. The [decision timing guide](timing.md) covers other intervals.

## Calibrate the learner

1. Reserve separate traffic for calibration. Examine the scale and variance of rewards on common trajectories. For a categorical return model, check support bounds and resolution. For value regression, examine critic targets and prediction errors.
2. Pick a small architecture that can represent the relevant observations. If memory is under study, compare with a memoryless control under the same sensing assumptions. Keep the parameter counts or resource differences visible.
3. Choose the update frequency, minibatch and exploration schedule together. A replay buffer should include the conditions under comparison. A policy-gradient rollout should span informative changes in traffic.
4. Plot independent validation outcomes at planned checkpoints. Check for continued improvement, instability and collapse over several seeds. Choose the final budget and selection rule before testing. An episode count alone cannot establish convergence.
5. Keep the calibration budget comparable across algorithms and rewards. Record any failed runs and the rule used to exclude them. Preserve the raw episode data even when displaying a smoothed curve.

## Replication and inference

For a small numerical example, take two learner initialisations and three evaluation traffic draws. Suppose the first trained policy saves 2, 5 and 2 seconds per vehicle relative to its matched reference. Its mean saving is 3 seconds. A second learner loses 1 second on each of those same draws. The overall mean saving is 1 second per vehicle. That single value hides the fact that the second training run made things worse. You have two independent training outcomes here. Treating the six pairwise differences as six independent training runs would overstate what you know.

Draw several learner seeds and keep evaluation traffic disjoint from training and calibration. Matching traffic seeds controls the scheduled demand across controllers. Their actions can still change insertion and travel. For each learner form differences against a reference on the same traffic, then average these differences over demand draws. Report the learner estimates individually.

More demand draws sharpen the estimate for a particular fitted policy. They cannot replace independent training runs. Use a pilot estimate of between-learner variation and a practically important difference to plan replication. If the traffic curriculum is held fixed, the result remains conditional on that sequence. Resampling only demand draws measures uncertainty conditional on the trained models.

A useful sensitivity check asks whether the conclusion changes after including time awaiting insertion, altering the observation window, accounting for unfinished trips or changing the representation of a state. Label analyses chosen after seeing the results.

## Make the run auditable

Save the configuration, source revision and local changes, package versions, hardware, all seed sets, network, demand profile and terminal convention. Retain the checkpoint and report identifiers together. For a data study also record the measurement profile, family split and any policy used after a branch. Use the [resource estimator](performance.md) before allocating storage and [check the report](reports.md) before discarding temporary data.

For background see [Agarwal et al. on evaluating reinforcement learning](https://papers.nips.cc/paper/2021/hash/f514cec81cb148559cf475e7426eed5e-Abstract.html), [Tallec et al. on time discretisation](https://proceedings.mlr.press/v97/tallec19a.html) and [Ault and Sharon on traffic signal benchmarks](https://datasets-benchmarks-proceedings.neurips.cc/paper_files/paper/2021/hash/f0935e4cd5920aa6c7c996a5ee53a70f-Abstract-round1.html).
