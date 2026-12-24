"""Draw an overhead view in SUMO coordinates. The geometry and signals come from the network."""
from functools import lru_cache
from math import cos, hypot, radians, sin

from PIL import Image, ImageDraw, ImageFont

TEXT = "#f3f7f8"
MUTED = "#a8c3ce"
GREEN = "#46e3ad"
AMBER = "#ffbe55"
RED = "#ff7e74"
INK = "#0a1924"
ROAD = "#37505f"
COLOURS = {"passenger": "#dbeefa", "delivery": "#47c2e8", "truck": "#cba6ff",
           "bus": "#ff8063", "person": "#ffe274"}


@lru_cache(maxsize=64)
def font(size, bold):
    for name in (("seguisb.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def label(draw, x, y, text, size=18, colour=TEXT, bold=False, anchor="lm", limit=None):
    face = font(size, bold)
    if limit:
        while face.getlength(text) > limit and size > 11:
            size -= 1
            face = font(size, bold)
    draw.text((x, y), text, fill=colour, font=face, anchor=anchor)


def _across(point, direction, half):
    x, y = point
    dx, dy = direction
    return [(x - dy*half, y + dx*half), (x + dy*half, y - dx*half)]


def _unit(a, b):
    d = hypot(b[0]-a[0], b[1]-a[1])
    return (b[0]-a[0])/d, (b[1]-a[1])/d


def _at(path, fraction):
    """Return the centre and tangent of a link at a fraction of its length."""
    left = sum(hypot(d[0]-a[0], d[1]-a[1]) for a, d in zip(path, path[1:])) * fraction
    for a, d in zip(path, path[1:]):
        length = hypot(d[0]-a[0], d[1]-a[1])
        if length > 0 and left <= length:
            dx, dy = _unit(a, d)
            return (a[0]+left*dx, a[1]+left*dy), (dx, dy)
        left -= length
    raise ValueError("Missing lane geometry")


def _arrow(draw, path, size, colour):
    (x, y), (dx, dy) = _at(path, .63)
    draw.polygon([(x + dx*size, y + dy*size),
                  *_across((x - dx*size, y - dy*size), (dx, dy), size*.74)], colour)


def _position(actor, following, fraction):
    """Visual interpolation only. Do not use these subframes as extra traffic observations."""
    if not following or fraction == 0:
        return actor.x, actor.y, actor.angle
    t = fraction
    dx = following.x - actor.x
    dy = following.y - actor.y
    distance = hypot(dx, dy)
    if distance > 40:
        return actor.x, actor.y, actor.angle
    if actor.kind == "person":
        return actor.x + dx*t, actor.y + dy*t, 0
    # A short Hermite segment preserves the measured headings through a turn.
    start, end = radians(actor.angle), radians(following.angle)
    u = t*t*(3-2*t)
    v, w = t*(1-t)**2*distance, -(1-t)*t*t*distance
    return (actor.x+u*dx+v*sin(start)+w*sin(end), actor.y+u*dy+v*cos(start)+w*cos(end),
            actor.angle+t*((following.angle-actor.angle+180)%360-180))


class Map:
    """Fixed camera with a double-resolution background and cached active links."""

    def __init__(self, network, size, *, overview=False):
        self.network = network
        self.size = size
        self.w, self.h = (v*2 for v in size)
        nodes = network["nodes"]
        self.x = sum(n["x"] for n in nodes)/len(nodes)
        self.y = sum(n["y"] for n in nodes)/len(nodes)
        self.rotated = len(nodes) > 1
        if self.rotated:
            extent = max(n["y"] for n in nodes)-min(n["y"] for n in nodes)
            self.scale = self.w/(extent+110)
        else:
            self.scale = self.h/(94 if overview else 119)
        self.base = Image.new("RGB", (self.w, self.h), "#122b36")
        self.draw_roads()
        self.cache = {}

    def point(self, x, y):
        dx, dy = (x-self.x)*self.scale, (y-self.y)*self.scale
        return ((self.w/2 + dy, self.h/2 + dx) if self.rotated
                else (self.w/2 + dx, self.h/2 - dy))

    def path(self, path):
        return [self.point(x, y) for x, y in path]

    def draw_roads(self):
        d = ImageDraw.Draw(self.base)
        spacing = max(45, round(10*self.scale))
        for x in range((self.w//2)%spacing, self.w, spacing):
            d.line((x, 0, x, self.h), "#193642", 2)
        for y in range((self.h//2)%spacing, self.h, spacing):
            d.line((0, y, self.w, y), "#193642", 2)
        lanes = self.network["lanes"]
        for extra, c in ((1.2, "#567182"), (0, ROAD)):
            for lane in lanes:
                if lane["kind"] == "road":
                    d.line(self.path(lane["path"]), c, round((lane["width"]+extra)*self.scale))
        for node in self.network["nodes"]:
            d.polygon(self.path(node["shape"]), fill=ROAD)
        for lane in lanes:
            path, kind = self.path(lane["path"]), lane["kind"]
            width = lane["width"]*self.scale
            if kind == "walk":
                d.line(path, "#788991", round(width))
            elif kind == "crossing":
                length = hypot(path[-1][0]-path[0][0], path[-1][1]-path[0][1])
                n = max(1, round(length/(1.45*self.scale)))
                for i in range(n):
                    pt, direction = _at(path, (i+.5)/n)
                    d.line(_across(pt, direction, width*.42), "#c5cfd3", max(2, round(.55*self.scale)))
            else:
                for a, b in zip(path, path[1:]):
                    dx, dy = _unit(a, b)
                    length = hypot(b[0]-a[0], b[1]-a[1])
                    n = int(length/(5*self.scale))
                    for sign in (-1, 1):
                        x = a[0] + sign*dy*width/2
                        y = a[1] - sign*dx*width/2
                        for i in range(n):
                            l, h = (5*i+1)*self.scale, (5*i+3)*self.scale
                            d.line((x+dx*l, y+dy*l, x+dx*h, y+dy*h), "#8295a1",
                                   max(1, round(.11*self.scale)))
        for node in self.network["nodes"]:
            for link in node["links"]:
                if not link["crossing"]:
                    d.line(self.path(link["path"]), "#4a606d", max(1, round(.14*self.scale)))

    def signal_image(self, signals):
        if signals in self.cache:
            return self.cache[signals]
        image = self.base.copy()
        d = ImageDraw.Draw(image)
        for node, signal in zip(self.network["nodes"], signals, strict=True):
            for link in node["links"]:
                state = signal[link["index"]].lower()
                colour = {"g": GREEN, "y": AMBER, "r": RED}[state]
                path = self.path(link["path"])
                if not link["crossing"] and state != "r":
                    d.line(path, "#287565" if state == "g" else "#925d38",
                           max(4, round(1.5*self.scale)), joint="curve")
                    d.line(path, colour, max(2, round(.26*self.scale)), joint="curve")
                    _arrow(d, path, max(4, self.scale), colour)
                unit = _at(path, 0)[1]
                bar = _across(path[0], unit, self.scale*1.25)
                d.line(bar, INK, max(6, round(self.scale)))
                d.line(bar, colour, max(4, round(self.scale*.56)))
        if len(self.cache) > 12:
            self.cache.clear()
        self.cache[signals] = image
        return image

    def actor(self, d, user, other, fraction):
        a, b, angle = _position(user, other, fraction)
        x, y = self.point(a, b)
        length = user.length*self.scale
        if x < -length or y < -length or x > self.w+length or y > self.h+length:
            return
        fill = COLOURS[user.kind]
        if user.kind == "person":
            r = .43*self.scale
            d.ellipse((x-r, y-r, x+r, y+r), fill, INK, 2)
            return
        half = max(2.2, user.width*self.scale/2)
        h = radians(angle + (90 if self.rotated else 0))
        direction = dx, dy = sin(h), -cos(h)

        def strip(f, k=1):
            return _across((x-dx*f*length, y-dy*f*length), direction, half*k)

        d.polygon([*strip(0, .68), *strip(.07)[1:], *strip(.94)[1:], *strip(1, .74)[::-1],
                   strip(.94)[0], strip(.07)[0]], fill, "#112632", 1)
        if length >= 14:
            d.polygon([*strip(.18, .85), *strip(.30, .85)[::-1]], "#315265")
            if user.kind == "passenger":
                d.polygon([*strip(.72, .82), *strip(.81, .82)[::-1]], "#537582")
            else:
                d.line(strip(.37), "#315265", 2)

    def frame(self, current=None, following=None, fraction=0):
        if current:
            image = self.signal_image(current.signals).copy()
            d = ImageDraw.Draw(image)
            for key, actor in current.actors.items():
                self.actor(d, actor, following.actors.get(key) if following else None, fraction)
        else:
            image = self.signal_image(tuple(n["stages"][0]["state"] for n in self.network["nodes"]))
        view = image.resize(self.size, Image.Resampling.BILINEAR)
        d = ImageDraw.Draw(view)
        d.rounded_rectangle((10, 10, 78, 41), radius=5, fill=INK)
        label(d, 21, 24, "N →" if self.rotated else "N ↑", 16, bold=True)
        dist = 25 if self.rotated else 10
        scale = round(dist*self.scale/2)
        y = view.height - 16
        d.rounded_rectangle((10, y-34, max(76, scale+26), y+8), radius=5, fill=INK)
        label(d, 18, y-21, f"{dist} m", 14)
        d.line((18, y, 18+scale, y), TEXT, 2)
        return view
