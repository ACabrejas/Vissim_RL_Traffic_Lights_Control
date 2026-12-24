"""Typography and small multiples for the local replay films."""
from collections import Counter

from PIL import Image, ImageDraw

from .mapview import AMBER, COLOURS, GREEN, INK, MUTED, RED, TEXT, Map, label
from .networks import LAYOUTS, SCENARIOS
from .tracks import FILMS

PLAYBACK_SPEED = 4
SIZE = (1280, 720)
CARD = "#122837"
DIVIDER = "#2b4555"
ACCENTS = ("#65d6f1", "#65e8b3", "#ffc877")
CAPTIONS = {
    "networks": "The queue rule requests a stage every 3 s. Each clip shows the same 80 s window on a different layout.",
    "mixed": "The protected cross serves pedestrians in a separate interval. Counts include the entire network.",
    "signals": "A request can wait for minimum green. A change takes 3 s of amber followed by 3 s of all-red.",
    "corridor": "North points right. A coordinated fixed programme offsets the three signals, 180 m apart.",
}


def _header(title, subtitle, clock):
    image = Image.new("RGB", SIZE, INK)
    d = ImageDraw.Draw(image)
    for i, colour in enumerate((GREEN, AMBER, RED)):
        x = 32 + i*13
        d.ellipse((x, 26, x+8, 34), colour)
    label(d, 82, 29, subtitle, 16, GREEN, True)
    label(d, 32, 72, title, 34, TEXT, True)
    label(d, 1248, 63, clock, 28, TEXT, True, anchor="rm")
    return image


def _status(node, state):
    for i, stage in enumerate(node["stages"]):
        if state == stage["state"]:
            return GREEN, f"Stage {i}", stage["name"]
    if "G" in state.upper():
        return GREEN, "Walk", "Pedestrian crossing"
    if "y" in state.lower():
        return AMBER, "Amber", "Leaving green"
    return RED, "All-red", "Clearance"


def _pill(d, x, y, colour, text):
    d.ellipse((x, y-5, x+10, y+5), colour)
    label(d, x+20, y-1, text, 19, colour, True)


def _spark(d, samples, index, top, left, width, height, peak, colour):
    def pos(i):
        return left + i*width/(len(samples)-1)
    d.line((left, top+height, left+width, top+height), DIVIDER, 2)
    d.line((left, top, left+width, top), DIVIDER)
    points = [(pos(i), top+height-height*s.queue/peak) for i, s in enumerate(samples[:index+1])]
    if len(points) > 1:
        d.line(points, colour, width=3, joint="curve")
    x, y = points[-1]
    d.ellipse((x-4, y-4, x+4, y+4), colour)


def _ticker(d, x, y, track, i, colour, width, peak):
    samples = track.samples
    label(d, x, y, f"{samples[i].queue}", 36, TEXT, True)
    label(d, x, y+30, "queued", 17, MUTED)
    _spark(d, samples, i, y-14, x+100, width-105, 42, peak, colour)
    label(d, x+100, y+44, f"0–{peak} vehicles", 16, MUTED)
    label(d, x+width-5, y+44, f"{samples[0].second}–{samples[-1].second} s", 16, MUTED, anchor="rm")


def _single(d, film, t, i, peak):
    sample = t.samples[i]
    node = t.network["nodes"][0]
    colour, status, description = _status(node, sample.signals[0])
    x = 854
    d.rounded_rectangle((826, 114, 1248, 636), 13, CARD)
    label(d, x, 152, t.label, 28, bold=True)
    note = f"{len(node['stages'])} vehicle stages   /   {len(node['links'])} signal links"
    if film == "mixed":
        note = "600 pedestrians/h scheduled on average"
    label(d, x, 193, note, 17, MUTED, limit=367)
    d.line((x, 223, 1220, 223), DIVIDER, 2)
    label(d, x, 258, "REQUEST", 16, MUTED, True)
    label(d, x, 293, f"Stage {sample.request}", 20, bold=True)
    label(d, x+167, 258, "APPLIED SIGNAL", 16, MUTED, True)
    _pill(d, x+167, 294, colour, status)
    label(d, x, 340, description, 21, TEXT, True, limit=365)
    _ticker(d, x, 405, t, i, GREEN, 362, peak)
    d.line((x, 473, 1220, 473), DIVIDER, 2)
    if film == "mixed":
        counts = Counter(a.kind for a in sample.actors.values())
        for j, (kind, name) in enumerate(zip(COLOURS, ("Cars", "Vans", "Trucks", "Buses", "People"), strict=True)):
            _pill(d, x+(j%2)*180, 505+42*(j//2), COLOURS[kind], f"{name}  {counts[kind]}")
    else:
        label(d, x, 503, "SIGNAL HISTORY", 16, MUTED, True)
        step = 364/len(t.samples)
        for j, s in enumerate(t.samples[:i+1]):
            c = _status(node, s.signals[0])[0]
            d.rectangle((x+j*step, 530, x+(j+1)*step, 549), c)
        for j, (c, text) in enumerate(((GREEN, "Green"), (AMBER, "Amber"), (RED, "All-red"))):
            _pill(d, x+124*j, 588, c, text)


def _trio(d, x, track, i, accent, peak):
    sample = track.samples[i]
    d.rounded_rectangle((x, 114, x+394, 636), 13, CARD)
    x += 16
    label(d, x, 145, track.label, 24, accent, True)
    colour, status, description = _status(track.network["nodes"][0], sample.signals[0])
    _pill(d, x+200, 182, colour, status)
    label(d, x, 180, f"Request  {sample.request}", 19, MUTED)
    _ticker(d, x, 537, track, i, accent, 360, peak)
    label(d, x, 612, description, 17, TEXT)


class Scene:
    def __init__(self, film, tracks):
        self.tracks = tracks
        self.film = film
        self._cached_index = None
        self.peak = 5*(1 + max(s.queue for t in tracks for s in t.samples)//5)
        self.n = len(tracks[0].samples)
        if len({tuple(s.second for s in t.samples) for t in tracks}) != 1:
            raise ValueError("Comparison requires matched timestamps")
        if len(tracks) == 3:
            size, self.offsets = (395, 293), [(32+i*411, 208) for i in range(3)]
        elif film == "corridor":
            size, self.offsets = (1216, 367), [(32, 114)]
        else:
            size, self.offsets = (775, 522), [(32, 114)]
        self.maps = [Map(t.network, size, overview=film not in ("networks", "corridor")) for t in tracks]

    def _panel(self, i):
        film = self.film
        first = self.tracks[0]
        stamp = first.samples[i].second
        subtitle = f"SUMO   /   {list(FILMS).index(film)+1:02d}     •     TRAFFIC SEED {first.source['seed']}     •     {PLAYBACK_SPEED}×"
        image = _header(FILMS[film], subtitle, f"{stamp} s")
        d = ImageDraw.Draw(image)
        label(d, 485, 29, "Green arrow · open", 16, GREEN, True)
        label(d, 669, 29, "Amber · clearing", 16, AMBER, True)
        label(d, 831, 29, "Red bar · closed", 16, RED, True)
        for j, (t, camera, at) in enumerate(zip(self.tracks, self.maps, self.offsets, strict=True)):
            if len(self.tracks) == 3:
                _trio(d, at[0], t, i, ACCENTS[j], self.peak)
            elif film == "corridor":
                _ticker(d, 50, 554, t, i, GREEN, 374, self.peak)
                for k, (node, signal) in enumerate(zip(t.network["nodes"], t.samples[i].signals, strict=True)):
                    c, state, name = _status(node, signal)
                    x = 530+(2-k)*242
                    label(d, x, 516, f"SIGNAL {node['id'].upper()}", 14, MUTED, True)
                    _pill(d, x, 552, c, state)
                    label(d, x, 590, name, 17)
                    px, _ = camera.point(node["x"], node["y"])
                    label(d, 32+px/2, 100, node["id"].upper(), 14, MUTED, True, "mm")
            else:
                _single(d, film, t, i, self.peak)
        label(d, 32, 675, CAPTIONS[film], 21, TEXT, limit=1216)
        return image

    def frame(self, i, fraction=0):
        # Only geometry changes between adjacent measured seconds.
        if self._cached_index != i:
            self._panel_image = self._panel(i)
            self._cached_index = i
        image = self._panel_image.copy()
        for t, camera, at in zip(self.tracks, self.maps, self.offsets, strict=True):
            view = camera.frame(t.samples[i], t.samples[min(i+1, self.n-1)], fraction)
            image.paste(view, at)
        return image


def diagram(network):
    n = len(network["nodes"])
    title = network["title"]
    number = LAYOUTS.index(network["scenario"])+1
    image = _header(title, f"SUMO   /   LAYOUT {number:02d} OF 13", f"{n} signal" + ("s" if n > 1 else ""))
    d = ImageDraw.Draw(image)
    image.paste(Map(network, (774, 526), overview=True).frame(), (32, 114))
    node = network["nodes"][0]
    x = 852
    d.rounded_rectangle((826, 114, 1248, 640), radius=13, fill=CARD)
    label(d, x, 149, "VEHICLE STAGES" + (" PER SIGNAL" if n > 1 else ""), 16, MUTED, True)
    for j, stage in enumerate(node["stages"]):
        y = 187 + j*37
        colour = GREEN if j == 0 else TEXT
        label(d, x, y, f"{j:02}", 17, colour, True)
        label(d, x+44, y, stage["name"], 18, colour, limit=331)
    if network["scenario"] in SCENARIOS:
        spec = SCENARIOS[network["scenario"]]
        for j, (key, value) in enumerate([
            ("Centre to boundary", f"{spec.arm_length_m:,} m"),
            ("Incoming lanes", str(sum(spec.lanes_per_approach))),
            ("Right turns", f"{100*spec.right_turn_share:.0f}%"),
        ]):
            label(d, x, 412+j*58, key, 19, MUTED)
            label(d, 1215, 412+j*58, value, 19, TEXT, True, "rm")
    if n > 1:
        spacing = round(abs(network["nodes"][1]["y"]-node["y"]))
        label(d, x, 404, "Distance between signals", 18, MUTED)
        label(d, x, 458, f"{spacing} m", 34, bold=True)
        label(d, x, 542, "The corridor runs north–south.", 18)
        label(d, x, 573, "North points to the right.", 18)
    label(d, 32, 677, "Junction detail   /   Control links in stage 0 are green. Arrows show the direction of permitted movements.", 18, MUTED)
    return image
