# Watch a junction in SUMO

Use playback to answer a question about a run. When the cross street starts to queue, does the controller ask for a change? How long before vehicles on that approach begin to move?

The commands below run from the source checkout with the [first tutorial](first-run.md) environment active. For fixed timing alone install `python -m pip install -e ".[gymnasium]"`. The experiment extra includes the dependencies to load PPO. Models from the [advanced methods](methods.md) can need the advanced extra as well.

## Check playback without a window

```sh
python -m junctionrl.watch --headless --scenario protected_cross --policy fixed --seed 40 --duration 72 --demand arterial
```

Find `scenario`, `sumo_seed`, `duration_s` and `gui` in the output. You should see `protected_cross`, 40, 72 and `false`. Under `traffic_metrics`, compare the number of vehicles scheduled with the number that entered and finished. The standalone junction uses a three-second decision interval. With SUMO 1.29.0 on Windows we observed 44 scheduled vehicles and 11 completed trips. The tutorial used nine-second decisions, so the fixed rule can change stages at different times. Use the run directory below to reproduce a particular experiment's settings.

On Windows the default headless engine runs inside Python through libsumo. Omitting both display flags also chooses headless playback.

## Inspect a change in the desktop viewer

On a computer with SUMO-GUI, try the following command.

```sh
python -m junctionrl.watch --gui --scenario protected_cross --policy fixed --seed 40 --duration 72 --demand arterial --speed slow
```

The viewer uses TraCI, which connects Python to a separate SUMO process. Windows may ask about network access. To stay in process on Windows, use the headless command or make a [local MP4](films.md).

Watch a turning lane while adjacent through traffic has green. A driver waiting to turn may still face a red signal. Follow the change through amber and all-red to the next green. Allow the episode to finish to obtain the final JSON measurements.

| Speed | Initial delay per simulation step |
| --- | ---: |
| `slow` | 350 ms |
| `normal` | 100 ms |
| `fast` | 25 ms |
| `unlimited` | 0 ms |

The delay changes how long you wait between displayed steps. The simulated clock still advances in the same increments. You can also adjust the delay in the [SUMO viewer](https://sumo.dlr.de/docs/sumo-gui.html#command-line-options).

## Compare the saved PPO policy with fixed timing

First finish [training the small example](first-run.md). From its original checkout, use the same run directory and traffic seed for both commands.

```sh
python -m junctionrl.watch --run runs/lesson --policy fixed --seed 40 --headless
python -m junctionrl.watch --run runs/lesson --policy learned --policy-seed 15 --seed 40 --headless
```

The first command uses the fixed rule under the saved demand, timing and duration. It should reproduce the tutorial's fixed run on validation seed 40. The second loads the most recent completed checkpoint for learner 15, asks for deterministic actions on the CPU and prints the checkpoint name. Load only checkpoints from trusted sources.

To see these two runs, replace `--headless` with `--gui --speed normal` in each command. Look at the same approach at the same simulated second. Different controllers can admit vehicles at different times, even with identical scheduled traffic.

| Choice | How playback selects it |
| --- | --- |
| Controller | Fixed for a standalone simulation, learned when you supply `--run`. Set `--policy fixed` to use the saved experiment settings with fixed timing. |
| Learner | Supply `--policy-seed` for a run containing several learners. |
| Checkpoint | Use `--checkpoint NAME` with a completed checkpoint directory name. The default is `latest`. |
| Traffic | Supply `--seed` explicitly. The default is the run's first evaluation seed, or 1001 for standalone fixed timing. |

Keep validation and evaluation traffic separate when selecting a policy. If `--run` is set, leave out `--scenario`, `--demand`, `--composition` and `--pedestrians`. The manifest supplies them. Changing `--duration` also changes how demand bins fit the episode, so avoid that override for matched playback.

## Add traffic to a standalone run

```sh
python -m junctionrl.watch --scenario urban_t --composition mixed_urban --pedestrians 240 --seed 1001 --gui
```

The rate is 240 pedestrians per hour at the junction. The mixed fleet includes cars, vans, trucks and buses. Check the [pedestrian measurements](pedestrians.md) to distinguish people completing a crossing from people finishing a journey.

If the desktop command fails, repeat it with `--headless`. A successful headless run narrows the problem to the graphical installation or its connection. For a missing model check the run path, completed checkpoint and learner seed. See [troubleshooting](troubleshooting.md).
