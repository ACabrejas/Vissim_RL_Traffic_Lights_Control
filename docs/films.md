# Make a film of a signal change

A short film can explain why a controller's request and the green seen by drivers disagree. Start with the eight-stage crossroads from the [first tutorial](first-run.md). The film uses a three-second decision interval so that you can see a request arrive while a previous change is still in progress.

The renderer runs SUMO locally and draws the traffic on a map. You can make a film without opening a desktop window. For interactive playback of a model you trained yourself, see [Watch a junction](watch.md).

## Make the first clip

Use the source checkout with your project environment active. Run these commands in the folder containing `examples`.

```sh
python -m pip install -e ".[films]"
python -m examples.films --films signals
```

The extra supplies the drawing library, simulator tools and an FFmpeg executable. On Windows the renderer runs SUMO inside Python through libsumo. Other platforms use the configured simulator backend.

Wait for the command to finish, then open `runs/gallery/signals.mp4`. It should last 77 seconds. The folder also contains a poster, `signals.png`, a description of the run in `index.json`, and the network drawings in `maps/`. If you already have a film with the same name, use `--output runs/gallery-two` to keep both versions.

## Follow one request

Pause when **Request** and **Applied signal** differ.

1. Read the stage requested by the queue controller. It asks for a stage every three simulated seconds.
2. Look at the signal on the road. Green arrows show permitted movements, amber marks clearance and red bars indicate closed movements. A minimum green can delay a change. A maximum green can also force one.
3. Follow the next three seconds of amber and three seconds of all-red. Find the first green for the new movement.
4. Read the waiting count next to the graph. It covers all incoming lanes, including vehicles outside the camera view. The dot marks the current value. The numbers below give the vertical range in vehicles and the horizontal window in simulation seconds.

The film shows seconds 300–600 of a 900-second traffic schedule, at four times simulation speed. SUMO starts with an empty network and runs the preceding 300 seconds too. The two-second pause at the end lets you read the final counts.

## Choose another demonstration

Run `python -m examples.films --all` for all four demonstrations. This is also the default. Each demonstration generates its own traffic and requires no saved runs. To select individual films, use `--films`.

```sh
python -m examples.films --films networks mixed corridor
```

All four use traffic seed 400007 and the arterial demand profile. The exact traffic differs across road layouts and fleet settings.

| Film | Length | Where to look |
| --- | ---: | --- |
| `networks` | 105 s | A new layout starts every 21 seconds. The five junctions have 3, 4, 8, 10 and 12 vehicle stages. Each shows seconds 330–410. |
| `mixed` | 77 s | At the protected crossroads, yellow dots show pedestrians. Counts include the whole network. The demand is 600 persons per hour and the fleet is `mixed_urban`. |
| `signals` | 77 s | Compare a request with the green actually served and the queue after the change. |
| `corridor` | 77 s | Follow a group of vehicles through three signals spaced 180 m apart. North points to the right. The fixed programme offsets successive greens. |

## Export the maps alone

```sh
python -m examples.films --maps-only
```

Look in `runs/gallery/maps/` for a PNG and a JSON file for each of the 13 vehicle-only layouts. A drawing shows stage 0, the north arrow and a scale bar. The isolated junction drawings focus on the centre. The accompanying JSON retains the full lane geometry in metres, with positive y pointing north.

To check one controlled movement in the data, choose a node and a stage number `s`. The character at `stages[s].state[link.index]` gives the signal indication for that link.

## View a saved policy

To replay a trusted checkpoint from the lesson run, use the [watch command](watch.md).

```sh
python -m junctionrl.watch --run runs/lesson --gui
```

To compare results across completed runs, open the [offline dashboard](reports.md).

## Use the recorded measurements

The output is silent H.264 video at 1280 × 720 and 24 frames per second. SUMO supplies one-second positions, headings, vehicle dimensions, indications and queues. Intermediate frames interpolate motion. The clock, signals and counts stay at the last observed second. Use the original traffic records for calculations.

The manifest includes the simulation window, seed, settings and the digest of the encoded movie. A change of font or encoding software can change the video bytes even with identical traffic.
