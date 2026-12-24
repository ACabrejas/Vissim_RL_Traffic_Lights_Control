# What happens when a controller asks for green?

You are watching a junction from the end of a queue. The cars in front of you have stopped. Across the junction a stream of traffic is still moving. Would everyone spend less time waiting if the lights changed now?

There is a cost to finding out on a real road. In a simulation you can give the same group of drivers the same departure times, try two different ways of operating the lights, and follow each driver until the experiment ends. This is the comparison we will make in the [first practical exercise](first-run.md).

## Follow a vehicle into the junction

JunctionRL uses SUMO, a microscopic traffic simulator. *Microscopic* means that the simulator follows individual vehicles. A car has a route, changes speed in response to the vehicle ahead and may have to move across lanes to make a turn. The controller influences these journeys by deciding which movements to serve.

A **movement** describes a way through the junction, such as the left turn from the north approach. Two movements whose paths cross may have to run at different times. A **stage** groups movements that can receive green together. A single approach may therefore see the through movement turn green while the left turn stays red.

The first exercise uses `protected_cross`, a four-arm junction with separate turning lanes and eight vehicle stages. The number of arms tells you how many roads meet. The number of stages tells you how many different groups of movements the controller can choose from. In a fixed plan the stages follow a timetable. The time taken to complete one repetition of that timetable is the **cycle**. A controller that responds to traffic can vary its choices as queues change.

## Work through the first eighteen seconds

Suppose a vehicle stage has just turned green. At time zero the controller requests a different stage. At second nine it will have an opportunity to send another request. When will the first car on the new green be allowed to move?

For this example use the generated junction's six-second minimum green, three seconds of amber and three seconds of all-red. The controller makes a decision every nine seconds. Each row gives the indication over the interval starting at the first time and ending just before the second.

| Time in seconds | What the driver sees | Why |
| --- | --- | --- |
| 0 to 6 | The original green continues | A new green has to run for at least six seconds. |
| 6 to 9 | The outgoing movement sees amber | The controller has requested a change and the minimum green has elapsed. |
| 9 to 12 | All vehicle movements see red | Vehicles already in the junction have time to clear it. |
| 12 to 18 | The requested stage has green | The change is complete. The new green starts its own minimum period. |

The answer is **second twelve**. The first decision has finished by then. A recording at second nine shows a request for the new stage and no green for that stage during the preceding decision. Both entries are correct. During clearance the signal ignores the request sent at second nine. Once the target turns green, the minimum green protects it for the rest of this example.

When interpreting a trace, read the **requested action** alongside the **executed intervals**. Counting every change of request as a change of green can give the wrong answer about how often a controller switches. Try the [signal clock exercise](stages.md) to see how the result changes with the length of a decision.

## Count the vehicles that waited

A queue is a count taken at a particular instant. Suppose the simulator reports four halted vehicles, then three, then two at consecutive one-second samples on one lane. The final queue is two vehicles. The accumulated queue over those three seconds is 4 + 3 + 2 = 9 vehicle-seconds. One vehicle stopped for several seconds contributes several times.

A queue-based **reward** gives the learning algorithm a number to associate with the decision. With the negative queue integral, the lane in this example contributes −9. A smaller accumulated queue gives a score closer to zero, so maximising this reward encourages the controller to reduce the time vehicles spend stopped. A vehicle creeping through congestion may lose time without meeting the stopping criterion. That is one reason to check travel outcomes separately.

A **policy** is the rule that chooses the next request. A queue controller follows a rule that the programmer supplied. A learning algorithm adjusts the policy using experience. An **observation** is the information available when the rule runs. A queue of zero may describe an empty road or a group of moving vehicles about to arrive. The usefulness of a policy depends in part on what it can see.

## Read a recorded decision

At the start of a run the environment starts the simulator and returns the first observation. The policy chooses an action. The environment advances traffic, follows the timing rules and returns a reward and a new observation. Together with the information about how the interval ended, these form a **transition**. A sequence of decisions from reset until the run ends is an **episode**.

During training the learner can collect several decisions before adjusting its parameters. Those updates have a different clock from either the road or the controller. A graph with 100 updates on its horizontal axis need not describe 100 decisions or 100 seconds. When comparing two experiments, find out how much traffic each policy experienced.

## Decide whether the comparison is fair

Suppose 100 vehicles were due to depart, 90 entered the network and 60 reached their destination by the end. Thirty vehicles are still inside. Another ten have yet to enter because there was no room at their starting point. A mean journey time calculated over the 60 arrivals leaves out the other 40 vehicles, including some that may have waited longest.

This distinction matters when a long queue reaches the edge of a short simulated road. A policy can appear to have shorter queues simply because vehicles cannot enter. Start by comparing **scheduled**, **inserted** and **arrived** counts. Then compare waiting, time loss and the queues measured inside the network.

## Words you will meet in the junction plans

A **movement** takes a driver from one approach to an exit. A **protected turn** has green while conflicting traffic is held back. A **permitted turn** requires the driver to yield to traffic that can move at the same time. A **stage** groups the movements served together. In a simulator file you may also see **phase** for a particular pattern of lamps, including an amber pattern.

The **intergreen** is the time from the end of green for one movement to the beginning of green for a conflicting movement. Look at the amber and all-red intervals in the example above to account for that time.

When a queue starts to move, the first few vehicles take time to react and accelerate. The extra time compared with an established stream of departing vehicles is the **start-up lost time**. Once that stream has settled, its discharge rate while the signal stays green and a queue remains is the **saturation flow**. An obstruction downstream can stop that discharge even while the signal stays green. If a queue extends back far enough to block traffic at the previous junction, you are seeing **spillback**.

In the [first practical exercise](first-run.md), look for two things. At second 45, find out how long the requested stage takes to turn green. Compare that delay with the twelve seconds in this example. Then check how many vehicles the comparison leaves unfinished. These two checks will help you read the results of a learned policy later in the manual.
