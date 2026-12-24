"""Geometry, display and independent counter checks for the optional local film gallery."""
import os
import sys

import pytest

pytest.importorskip("gymnasium")
pytest.importorskip("sumo")
pytest.importorskip("PIL")
pytest.importorskip("traci")
if os.environ.get("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci") == "libsumo":
    pytest.importorskip("libsumo")

from examples.films.layout import Scene, diagram
from examples.films.mapview import _position
from examples.films.networks import LAYOUTS, geometry
from examples.films.tracks import Actor, _capture


def test_signal_links_match_each_programme():
    assert len(LAYOUTS) == 13
    for name in LAYOUTS:
        g = geometry(name)
        lanes = {lane["id"] for lane in g["lanes"]}
        for node in g["nodes"]:
            assert all(path["fromLane"] in lanes and path["toLane"] in lanes for path in node["links"])
            links = {link["index"] for link in node["links"]}
            assert all(links == set(range(len(stage["state"]))) for stage in node["stages"])
            assert all(any(stage["state"][i] == "G" for stage in node["stages"]) for i in links)
        assert diagram(g).size == (1280, 720)


def test_interpolation_respects_heading_and_endpoints():
    first = Actor(0, 0, 355, 5, 1.8, "passenger")
    last = Actor(0, 10, 5, 5, 1.8, "passenger")
    assert _position(first, last, .5)[2] % 360 == 0
    assert _position(first, last, 0) == (0, 0, 355)
    assert _position(first, last, 1)[:2] == (0, 10)
    assert _position(first, None, .5) == (0, 0, 355)


def test_rendering_never_interpolates_traffic_counts():
    a = _capture("Fixed", policy="fixed", start=41, end=50)
    b = _capture("Queue", start=42, end=50)
    assert [s.second for s in a.samples] == list(range(41, 51))
    original = [s.queue for s in a.samples]
    shot = Scene("signals", [a])
    first = shot.frame(3)
    assert first.size == (1280, 720)
    # The clock and side panel use the measured second on every interpolated frame.
    side = (826, 114, 1248, 636)
    assert shot.frame(3, .5).crop(side).tobytes() == first.crop(side).tobytes()
    assert shot.frame(4).crop(side).tobytes() != first.crop(side).tobytes()
    assert shot.frame(3).tobytes() == first.tobytes()
    assert [s.queue for s in a.samples] == original
    with pytest.raises(ValueError, match="matched timestamps"):
        Scene("signals", [a, b, b])


def test_all_films_render_without_saved_runs(tmp_path, monkeypatch):
    pytest.importorskip("imageio_ffmpeg")
    from examples.films import __main__ as gallery

    rendered = {}

    def preview(name, output):
        frames = [gallery.Scene(name, tracks).frame(gallery.POSTERS[name])
                  for tracks in gallery.scenes(name)]
        assert all(frame.size == gallery.SIZE for frame in frames)
        rendered[name] = len(frames)
        return {"id": name}

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["examples.films", "--all"])
    monkeypatch.setattr(gallery, "encode", preview)
    monkeypatch.setattr(gallery, "export_maps", lambda output: output.mkdir(parents=True))
    gallery.main()
    assert rendered == {"networks": 5, "mixed": 1, "signals": 1, "corridor": 1}
