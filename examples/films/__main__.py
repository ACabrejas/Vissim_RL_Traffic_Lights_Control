"""Build the offline SUMO gallery from network definitions and short local replays."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path

from imageio_ffmpeg import write_frames

from .layout import CAPTIONS, PLAYBACK_SPEED, SIZE, Scene, diagram
from .networks import LAYOUTS, geometry
from .tracks import FILMS, scenes

FPS = 24
POSTERS = dict(networks=47, mixed=57, signals=59, corridor=33)


def _json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf-8")


def export_maps(output):
    destination = output / "maps"
    destination.mkdir(exist_ok=True, parents=True)
    for name in LAYOUTS:
        network = geometry(name)
        _json(destination / (name+".json"), network)
        diagram(network).save(destination / (name+".png"))


def encode(name, output):
    """Only publish complete clips. A failed job does not replace a previous film."""
    target = output / f"{name}.mp4"
    temporary = output / f"{name}.tmp.mp4"
    writer = write_frames(str(temporary), SIZE, fps=FPS, codec="libx264", pix_fmt_out="yuv420p",
                          quality=None, output_params=["-threads", "2", "-crf", "17", "-preset", "fast",
                                                       "-movflags", "+faststart"])
    count, metadata = 0, []
    writer.send(None)
    try:
        for tracks in scenes(name):
            shot = Scene(name, tracks)
            samples = tracks[0].samples
            metadata.append(dict(start_s=samples[0].second, end_s=samples[-1].second,
                                 tracks=[dict(label=t.label, **t.source) for t in tracks]))
            if name != "networks" or len(metadata) == 5:
                shot.frame(POSTERS[name]).save(output / f"{name}.png")
            divisions = FPS // PLAYBACK_SPEED
            for i in range(shot.n-1):
                for j in range(divisions):
                    writer.send(shot.frame(i, j/divisions).tobytes())
                    count += 1
            # Hold on the final measured counters.
            final = shot.frame(shot.n-1).tobytes()
            pause = FPS if name == "networks" else FPS*2
            for _ in range(pause):
                writer.send(final)
            count += pause
    finally:
        writer.close()
    temporary.replace(target)
    return dict(id=name, title=FILMS[name], caption=CAPTIONS[name], mp4=target.name,
                poster=f"{name}.png", sha256=sha256(target.read_bytes()).hexdigest(),
                fps=FPS, speed=PLAYBACK_SPEED, duration=count/FPS, scenes=metadata)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runs/gallery"))
    task = parser.add_mutually_exclusive_group()
    task.add_argument("--films", nargs="+", choices=FILMS)
    task.add_argument("--all", action="store_true", help="Render all four demonstrations (default)")
    task.add_argument("--maps-only", action="store_true")
    args = parser.parse_args()
    if os.name == "nt":
        os.environ["RL_TSC_BACKEND"] = "libsumo"
    export_maps(args.output)
    if args.maps_only:
        return
    index = args.output / "index.json"
    records = {}
    if index.exists():
        records = {f["id"]: f for f in json.loads(index.read_text(encoding="utf8"))["films"]}
    backend = os.environ.get("RL_TSC_BACKEND", "traci")
    package = "libsumo" if backend == "libsumo" else "eclipse-sumo"
    for name in args.films or FILMS:
        print("Rendering", name, flush=True)
        records[name] = encode(name, args.output)
        _json(index, dict(layouts=list(LAYOUTS), films=[records[k] for k in FILMS if k in records],
                          simulator=f"{backend} {version(package)}", resolution=SIZE,
                          interpolation="Positions and headings between one-second SUMO observations. "
                                        "Counters and signal states use the last observed second."))


if __name__ == "__main__":
    main()
