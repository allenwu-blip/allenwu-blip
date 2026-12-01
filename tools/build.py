"""Build every image on the profile page (animated SVGs) and the README.

    python -I tools/build.py

Everything is drawn here and served from this repo, so the page never depends on a third-party
stats service being up. Fonts (Space Grotesk, JetBrains Mono, both OFL) are subset per image and
embedded; icons come from Simple Icons (CC0). The activity graphs are made by .github/workflows.
"""
import base64
import html
import io
import json
import math
import os
import re

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
ASSETS = os.path.join(ROOT, "assets")
os.makedirs(ASSETS, exist_ok=True)

USER = "allenwu-blip"
DEMO = "https://allenwu-blip.github.io/sparkle-demo/"

# ------------------------------------------------------------------ palette
BG0, BG1 = "#05070f", "#0a1020"
CARD = "#0b1222"
LINE = "#1d2742"
TEXT = "#e8edf8"
MUTED = "#8d99b8"
DIM = "#5b6788"
VIOLET, CYAN, PINK, LIME, AMBER = "#8b5cf6", "#22d3ee", "#f472b6", "#a3e635", "#fbbf24"

# ------------------------------------------------------------------ fonts
FONT_SRC = {
    "display": ("SpaceGrotesk.ttf", 700),
    "body": ("SpaceGrotesk.ttf", 500),
    "mono": ("JetBrainsMono.ttf", 500),
    "monob": ("JetBrainsMono.ttf", 700),
}
_static = {}


def static_font(key):
    """The variable font pinned to one weight, kept as bytes (re-loaded for each subset)."""
    if key not in _static:
        name, wght = FONT_SRC[key]
        f = instancer.instantiateVariableFont(TTFont(os.path.join(TOOLS, "fonts", name)), {"wght": wght})
        buf = io.BytesIO()
        f.save(buf)
        _static[key] = buf.getvalue()
    return _static[key]


_metrics = {}


def width(text, key, size):
    if key not in _metrics:
        f = TTFont(io.BytesIO(static_font(key)))
        _metrics[key] = (f.getBestCmap(), f["hmtx"].metrics, f["head"].unitsPerEm)
    cmap, hmtx, upm = _metrics[key]
    return sum(hmtx[cmap.get(ord(c), ".notdef")][0] for c in text) * size / upm


def font_face(key, chars):
    f = TTFont(io.BytesIO(static_font(key)))
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = ["kern", "liga", "calt"]
    s = subset.Subsetter(opts)
    s.populate(text="".join(sorted(set(chars))) + " ")
    s.subset(f)
    f.flavor = "woff2"
    buf = io.BytesIO()
    f.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face{{font-family:{key};src:url(data:font/woff2;base64,{b64}) format('woff2');}}"


def esc(s):
    return html.escape(s, quote=False)


# On a 390 px phone (iPhone 12 to 16) the live profile page gives the README a 308 px column (measured 11-30:
# viewport minus 82 px; 293 px on a 375 px phone, 348 px on a 430 px one). A 100%-wide image of width W is drawn at 308/W.
# Images made with readable=True refuse to save if any text would land under 12 px there.
PHONE = 308
PHONE_MIN_PX = 12.0
SIZE_LOG = []


def phone_px(size, w):
    return size * PHONE / w


def need(w):
    """Smallest font size (in SVG units) that still shows as 12 px on a phone."""
    return math.ceil(PHONE_MIN_PX * w / PHONE * 10) / 10


def cmap_of(key):
    if key not in _metrics:
        width("a", key, 10)
    return _metrics[key][0]


class Svg:
    """Collects text per font so each image embeds only the glyphs it uses."""

    def __init__(self, w, h, title, readable=False):
        self.w, self.h, self.title = w, h, title
        self.readable = readable
        self.body = []
        self.defs = []
        self.css = []
        self.chars = {}
        self.sizes = []
        self.n = 0

    def uid(self, p="i"):
        self.n += 1
        return f"{p}{self.n}"

    def add(self, s):
        self.body.append(s)

    def _use(self, key, s, size):
        miss = sorted({c for c in s if c != " " and ord(c) not in cmap_of(key)})
        if miss:  # a missing glyph would silently fall back to a system font or a box
            raise ValueError(f"{key} has no glyph for {miss!r} in {s!r}")
        self.chars.setdefault(key, set()).update(s)
        if s.strip():
            self.sizes.append(size)

    def _fits(self, x, w, anchor, s):
        """On a readable image no line may run past the edge (an <img> on GitHub just cuts it off)."""
        if not self.readable:
            return
        left = {"start": x, "end": x - w, "middle": x - w / 2}[anchor]
        if left < 20 - 1e-6 or left + w > self.w - 20 + 1e-6:
            raise ValueError(f"text runs off the {self.w} px image ({left:.0f} to {left + w:.0f}): {s!r}")

    def text(self, x, y, s, key, size, fill=TEXT, extra="", anchor="start"):
        self._use(key, s, size)
        m = re.search(r'letter-spacing="([\d.]+)"', extra)
        self._fits(x, width(s, key, size) + (float(m.group(1)) * (len(s) - 1) if m else 0), anchor, s)
        a = f' text-anchor="{anchor}"' if anchor != "start" else ""
        return f'<text x="{x:.1f}" y="{y:.1f}" font-family="{key}" font-size="{size}" fill="{fill}"{a} {extra}>{esc(s)}</text>'

    def tspans(self, x, y, parts, key, size, extra=""):
        """One line made of differently coloured pieces: [(text, colour), ...]."""
        out = []
        m = re.search(r'text-anchor="(\w+)"', extra)
        self._fits(x, width("".join(p for p, _ in parts), key, size), m.group(1) if m else "start", "".join(p for p, _ in parts))
        for s, col in parts:
            self._use(key, s, size)
            out.append(f'<tspan fill="{col}">{esc(s)}</tspan>')
        return f'<text x="{x:.1f}" y="{y:.1f}" font-family="{key}" font-size="{size}" xml:space="preserve" {extra}>{"".join(out)}</text>'

    def save(self, name):
        low = min(self.sizes) if self.sizes else 0
        px = phone_px(low, self.w)
        if self.readable and px < PHONE_MIN_PX - 1e-6:
            raise ValueError(f"{name}: smallest text {low} would show at {px:.2f} px on a phone (need {need(self.w)})")
        SIZE_LOG.append((name, self.w, low, px, self.readable))
        faces = "".join(font_face(k, v) for k, v in self.chars.items())
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}" '
               f'role="img" aria-label="{html.escape(self.title)}"><title>{esc(self.title)}</title>'
               f'<style>{faces}{"".join(self.css)}</style><defs>{"".join(self.defs)}</defs>{"".join(self.body)}</svg>')
        open(os.path.join(ASSETS, name), "w", encoding="utf-8").write(svg)
        print(f"  {name:<28} {len(svg) / 1024:6.1f} KB   smallest text {low:g} -> {px:5.2f} px on a {PHONE} px phone column")


def frame(svg, r=22, glow=VIOLET):
    """Dark rounded panel with a slowly turning gradient rim."""
    g = svg.uid("rim")
    svg.defs.append(
        f'<linearGradient id="{g}" x1="0" y1="0" x2="1" y2="1" gradientUnits="objectBoundingBox">'
        f'<stop offset="0" stop-color="{glow}" stop-opacity=".75"/><stop offset=".35" stop-color="{LINE}"/>'
        f'<stop offset=".65" stop-color="{LINE}"/><stop offset="1" stop-color="{CYAN}" stop-opacity=".6"/>'
        f'<animateTransform attributeName="gradientTransform" type="rotate" values="0 .5 .5;360 .5 .5" dur="14s" repeatCount="indefinite"/>'
        f"</linearGradient>")
    b = svg.uid("bg")
    svg.defs.append(f'<linearGradient id="{b}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{BG1}"/><stop offset="1" stop-color="{BG0}"/></linearGradient>')
    svg.add(f'<rect x="1" y="1" width="{svg.w - 2}" height="{svg.h - 2}" rx="{r}" fill="url(#{b})" stroke="url(#{g})" stroke-width="1.6"/>')


def dot_grid(svg, opacity=0.12, step=26):
    p, m, mg = svg.uid("dots"), svg.uid("fade"), svg.uid("fg")
    svg.defs.append(f'<pattern id="{p}" width="{step}" height="{step}" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1.2" fill="#9fb0ff"/></pattern>')
    svg.defs.append(f'<radialGradient id="{mg}" cx=".5" cy=".45" r=".7"><stop offset="0" stop-color="#fff" stop-opacity="1"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>'
                    f'<mask id="{m}"><rect width="{svg.w}" height="{svg.h}" fill="url(#{mg})"/></mask>')
    svg.add(f'<rect width="{svg.w}" height="{svg.h}" fill="url(#{p})" opacity="{opacity}" mask="url(#{m})"/>')


def discrete(attr, times, values, T):
    """SMIL step animation over one T-second loop: values[i] from times[i] on."""
    kt = ";".join(f"{min(1, t / T):.5f}" for t in times)
    vs = ";".join(f"{v:.2f}" if isinstance(v, float) else str(v) for v in values)
    return f'<animate attributeName="{attr}" values="{vs}" keyTimes="{kt}" dur="{T}s" calcMode="discrete" repeatCount="indefinite"/>'


def check(x, y, s=14, col=LIME):
    return f'<path d="M{x} {y - s * .45} l{s * .35} {s * .38} l{s * .62} {-s * .72}" fill="none" stroke="{col}" stroke-width="{s * .17:.1f}" stroke-linecap="round" stroke-linejoin="round"/>'


# ================================================================== HERO
def hero():
    W, H = 1280, 440
    s = Svg(W, H, "Allen Wu: open-source tools for AI coding agents. CS + Movement Science at the University of Michigan.")
    frame(s, 26)
    # aurora
    for i, (cx, cy, r, col, dx, dy, dur) in enumerate([(300, 120, 340, VIOLET, 160, 60, 17), (980, 330, 320, CYAN, -150, -50, 21), (720, 40, 260, PINK, 90, 70, 19)]):
        g = s.uid("au")
        s.defs.append(f'<radialGradient id="{g}"><stop offset="0" stop-color="{col}" stop-opacity=".30"/><stop offset="1" stop-color="{col}" stop-opacity="0"/></radialGradient>')
        s.css.append(f"@keyframes drift{i}{{50%{{transform:translate({dx}px,{dy}px) scale(1.15)}}}}.au{i}{{animation:drift{i} {dur}s ease-in-out infinite;transform-box:fill-box;transform-origin:center}}")
        s.add(f'<circle class="au{i}" cx="{cx}" cy="{cy}" r="{r}" fill="url(#{g})"/>')
    dot_grid(s, 0.10)
    # scan line
    sg = s.uid("scan")
    s.defs.append(f'<linearGradient id="{sg}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{CYAN}" stop-opacity="0"/><stop offset=".5" stop-color="{CYAN}" stop-opacity=".10"/><stop offset="1" stop-color="{CYAN}" stop-opacity="0"/></linearGradient>')
    s.add(f'<rect x="2" y="-60" width="{W - 4}" height="60" fill="url(#{sg})"><animate attributeName="y" values="-60;{H}" dur="7s" repeatCount="indefinite"/></rect>')

    # ---- right: orbit system
    cx, cy = 1040, 220
    s.css.append("@keyframes pulse{0%{r:34;opacity:.55}100%{r:96;opacity:0}}.pulse{animation:pulse 3s ease-out infinite}"
                 ".pulse2{animation-delay:1.5s}@keyframes spin{to{transform:rotate(360deg)}}"
                 f".spin{{animation:spin 18s linear infinite;transform-origin:{cx}px {cy}px}}.spinr{{animation:spin 26s linear infinite reverse;transform-origin:{cx}px {cy}px}}")
    core = s.uid("core")
    s.defs.append(f'<radialGradient id="{core}"><stop offset="0" stop-color="#fff"/><stop offset=".35" stop-color="{CYAN}"/><stop offset="1" stop-color="{VIOLET}" stop-opacity="0"/></radialGradient>')
    for k in ("pulse", "pulse pulse2"):
        s.add(f'<circle class="{k}" cx="{cx}" cy="{cy}" r="34" fill="none" stroke="{CYAN}" stroke-width="1.5"/>')
    orbits = [(170, 64, -18, VIOLET, 7.5), (150, 52, 40, CYAN, 5.5), (182, 40, 95, PINK, 9.5)]
    for i, (rx, ry, rot, col, dur) in enumerate(orbits):
        pid = s.uid("orb")
        d = f"M{cx - rx},{cy} a{rx},{ry} 0 1,0 {2 * rx},0 a{rx},{ry} 0 1,0 {-2 * rx},0"
        s.defs.append(f'<path id="{pid}" d="{d}"/>')
        s.add(f'<g transform="rotate({rot} {cx} {cy})">'
              f'<use href="#{pid}" fill="none" stroke="{col}" stroke-opacity=".22" stroke-width="1.3"/>'
              f'<use href="#{pid}" fill="none" stroke="{col}" stroke-width="2.4" stroke-linecap="round" stroke-dasharray="60 {int(2 * math.pi * rx)}" opacity=".9">'
              f'<animate attributeName="stroke-dashoffset" values="0;-{int(2 * math.pi * (rx + ry) / 2 * 1.02)}" dur="{dur}s" repeatCount="indefinite"/></use>'
              f'<circle r="6.5" fill="{col}"><animateMotion dur="{dur}s" repeatCount="indefinite" rotate="auto"><mpath href="#{pid}"/></animateMotion></circle>'
              f'<circle r="15" fill="{col}" opacity=".18"><animateMotion dur="{dur}s" repeatCount="indefinite"><mpath href="#{pid}"/></animateMotion></circle>'
              f"</g>")
    s.add(f'<circle cx="{cx}" cy="{cy}" r="58" fill="url(#{core})" opacity=".55"/>')
    s.add(f'<circle cx="{cx}" cy="{cy}" r="31" fill="{BG0}" stroke="{CYAN}" stroke-width="2"/>')
    s.add(f'<g class="spin"><circle cx="{cx}" cy="{cy}" r="42" fill="none" stroke="{VIOLET}" stroke-width="2" stroke-dasharray="6 10"/></g>')
    s.add(s.text(cx, cy + 9, "AW", "display", 26, TEXT, anchor="middle"))
    # tiny labels riding an outer ring (they stay upright)
    labels = [("agents", VIOLET), ("mcp", CYAN), ("skills", LIME), ("cli", PINK)]
    ring = s.uid("ring")
    s.defs.append(f'<path id="{ring}" d="M{cx + 200},{cy} a200,158 0 1,1 -400,0 a200,158 0 1,1 400,0"/>')
    for i, (lab, col) in enumerate(labels):
        wv = width(lab, "mono", 14) + 18
        s.add(f'<g><rect x="{-wv / 2:.1f}" y="-13" width="{wv:.1f}" height="26" rx="13" fill="{BG0}" stroke="{col}" stroke-opacity=".7"/>'
              + s.text(0, 5, lab, "mono", 14, col, anchor="middle")
              + f'<animateMotion dur="32s" begin="{-i * 8}s" repeatCount="indefinite"><mpath href="#{ring}"/></animateMotion></g>')

    # ---- left: text
    X = 72
    s.css.append("@keyframes blink{50%{opacity:0}}.blink{animation:blink 1.1s steps(1) infinite}"
                 "@keyframes live{0%,100%{opacity:1}50%{opacity:.35}}.live{animation:live 2s ease-in-out infinite}")
    s.add(f'<circle class="live" cx="{X + 6}" cy="96" r="6" fill="{LIME}"/><circle cx="{X + 6}" cy="96" r="11" fill="{LIME}" opacity=".18" class="live"/>')
    s.add(s.tspans(X + 22, 101, [("~/", DIM), ("allen-wu", MUTED), ("  //  ", DIM), ("shipping from Ann Arbor, MI", MUTED)], "mono", 17))
    ng = s.uid("name")
    s.defs.append(f'<linearGradient id="{ng}" x1="0" y1="0" x2="600" y2="0" gradientUnits="userSpaceOnUse" spreadMethod="reflect">'
                  f'<stop offset="0" stop-color="#ffffff"/><stop offset=".35" stop-color="#c4b5fd"/><stop offset=".7" stop-color="{CYAN}"/><stop offset="1" stop-color="#f9a8d4"/>'
                  f'<animateTransform attributeName="gradientTransform" type="translate" values="0 0;600 0" dur="6s" repeatCount="indefinite"/></linearGradient>')
    glow = s.uid("glow")
    s.defs.append(f'<filter id="{glow}" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="14"/></filter>')
    s.add(f'<g opacity=".55" filter="url(#{glow})">' + s.text(X - 4, 205, "Allen Wu", "display", 104, VIOLET) + "</g>")
    s.add(s.text(X - 4, 205, "Allen Wu", "display", 104, f"url(#{ng})"))

    # typed, rotating focus lines
    phrases = ["open-source tools for AI coding agents", "vidsum: summarize any video, locally",
               "mcpaudit: X-ray an MCP server first", "slopguard: catch AI slop before it ships"]
    size, y = 25, 262
    px = X + width("> ", "mono", size)
    s.add(s.text(X, y, ">", "monob", size, CYAN))
    cps, hold, ecps, gap = 26, 2.6, 70, 0.35
    slots, t = [], 0.4
    for p in phrases:
        n = len(p)
        slots.append((t, n))
        t += n / cps + hold + n / ecps + gap
    T = round(t, 2)
    cur_t, cur_x = [0.0], [px]
    cw = width("a", "mono", size)
    for (start, n), p in zip(slots, phrases):
        cid = s.uid("clip")
        times, vals = [0.0], [0.0]
        for k in range(1, n + 1):
            times.append(start + k / cps)
            vals.append(k * cw)
        e0 = start + n / cps + hold
        for k in range(1, n + 1):
            times.append(e0 + k / ecps)
            vals.append((n - k) * cw)
        for tt, vv in zip(times[1:], vals[1:]):
            cur_t.append(tt)
            cur_x.append(px + vv)
        s.defs.append(f'<clipPath id="{cid}"><rect x="{px:.1f}" y="{y - size}" width="0" height="{size * 1.5}">{discrete("width", times, vals, T)}</rect></clipPath>')
        s.add(f'<g clip-path="url(#{cid})">' + s.text(px, y, p, "mono", size, TEXT) + "</g>")
    s.add(f'<rect class="blink" x="{px:.1f}" y="{y - size + 3}" width="{cw * .55:.1f}" height="{size + 2}" fill="{CYAN}">{discrete("x", cur_t, cur_x, T)}</rect>')

    # chips
    chips = [("CS + Movement Science", TEXT), ("University of Michigan", AMBER), ("MCP servers", VIOLET), ("Claude Code plugins", CYAN), ("Agent Skills", LIME), ("open source", PINK)]
    cx0, cy0, size = X, 318, 16
    for i, (c, col) in enumerate(chips):
        w = width(c, "mono", size) + 30
        if cx0 + w > 820:
            cx0, cy0 = X, cy0 + 46
        s.add(f'<g opacity="0"><animate attributeName="opacity" from="0" to="1" begin="{0.3 + i * 0.12:.2f}s" dur=".6s" fill="freeze"/>'
              f'<rect x="{cx0}" y="{cy0}" width="{w:.1f}" height="34" rx="17" fill="{col}" fill-opacity=".08" stroke="{col}" stroke-opacity=".45"/>'
              + s.text(cx0 + 15, cy0 + 22.5, c, "mono", size, col) + "</g>")
        cx0 += w + 10
    s.save("hero.svg")


# ================================================================== TERMINAL
def terminal():
    W, H = 1280, 430
    s = Svg(W, H, "Terminal: whoami, what I am building now, my open-source tools")
    frame(s, 18, CYAN)
    s.add(f'<rect x="1" y="1" width="{W - 2}" height="48" rx="18" fill="#0e1528"/><rect x="1" y="30" width="{W - 2}" height="20" fill="#0e1528"/>'
          f'<line x1="1" y1="49" x2="{W - 1}" y2="49" stroke="{LINE}"/>')
    for i, col in enumerate(["#ff5f57", "#febc2e", "#28c840"]):
        s.add(f'<circle cx="{30 + i * 24}" cy="25" r="7" fill="{col}"/>')
    s.add(s.text(W / 2, 31, "allen@umich: ~ (zsh)", "mono", 16, DIM, anchor="middle"))
    size, lh, X, Y0 = 22, 40, 40, 100
    cw = width("a", "mono", size)
    prompt = [("allen", LIME), ("@umich ", MUTED), ("~ ", CYAN), ("❯ ", VIOLET)]
    pw = width("".join(p for p, _ in prompt), "mono", size)
    script = [
        ("whoami", [[("Allen Wu", TEXT), ("   CS + Movement Science @ University of Michigan", MUTED)]]),
        ("cat now.md", [[("open-source tools for AI coding agents, starting with ", MUTED), ("vidsum", CYAN), (" and ", MUTED), ("mcpaudit", VIOLET)]]),
        ("ls ~/oss", [[("vidsum/   ", CYAN), ("mcpaudit/   ", VIOLET), ("slopguard/   ", PINK), ("tokenstack/   ", AMBER), ("embodied-data/", LIME)]]),
        ("open https://github.com/allenwu-blip/vidsum", []),
    ]
    T, t, line = 0.0, 0.8, 0
    cps = 17
    events = []  # (time, x, y) for the cursor
    content = []
    for cmd, outs in script:
        y = Y0 + line * lh
        content.append(("prompt", y, 0.0 if line == 0 else t - 0.05))
        events.append((t - 0.4 if line else 0.0, X + pw, y))
        start = t + 0.5
        cid = s.uid("tc")
        times, vals = [0.0], [0.0]
        for k in range(1, len(cmd) + 1):
            times.append(start + k / cps)
            vals.append(k * cw)
            events.append((start + k / cps, X + pw + k * cw, y))
        content.append(("cmd", y, cmd, cid, times, vals))
        t = start + len(cmd) / cps + 0.35
        line += 1
        for o in outs:
            content.append(("out", Y0 + line * lh, o, t))
            line += 1
        t += 0.55
    yl = Y0 + line * lh
    content.append(("prompt", yl, t - 0.05))
    events.append((t, X + pw, yl))
    T = round(t + 6.0, 2)
    end = T - 0.7
    for item in content:
        if item[0] == "prompt":
            _, y, at = item
            g = s.tspans(X, y, prompt, "mono", size)
            s.add(f'<g opacity="{1 if at <= 0 else 0}">{discrete("opacity", [0.0, max(0.0, at), end], [1 if at <= 0 else 0, 1, 0], T)}{g}</g>')
        elif item[0] == "cmd":
            _, y, cmd, cid, times, vals = item
            times, vals = times + [end], vals + [0.0]
            s.defs.append(f'<clipPath id="{cid}"><rect x="{X + pw:.1f}" y="{y - size}" width="0" height="{size * 1.6}">{discrete("width", times, vals, T)}</rect></clipPath>')
            s.add(f'<g clip-path="url(#{cid})">' + s.text(X + pw, y, cmd, "mono", size, TEXT) + "</g>")
        else:
            _, y, parts, at = item
            inner = s.tspans(X, y, parts, "mono", size)
            s.add(f'<g opacity="0">{discrete("opacity", [0.0, at, end], [0, 1, 0], T)}{inner}</g>')
    ts = [e[0] for e in events] + [end]
    xs = [e[1] for e in events] + [X + pw]
    ys = [e[2] - size + 4 for e in events] + [Y0 - size + 4]
    s.css.append("@keyframes blink{50%{opacity:0}}.blink{animation:blink 1s steps(1) infinite}")
    s.add(f'<rect class="blink" x="{X + pw:.1f}" y="{Y0 - size + 4}" width="{cw * .6:.1f}" height="{size + 3}" fill="{CYAN}">'
          f'{discrete("x", ts, xs, T)}{discrete("y", ts, ys, T)}</rect>')
    s.save("terminal.svg")


# ================================================================== SECTION HEADERS
def header(name, num, title, sub, col):
    """Section divider. Every word on it is >= 12 px on a phone (the old 18 px subtitle showed at 5 px)."""
    W, H = 1280, 140
    s = Svg(W, H, title, readable=True)
    f = need(W)
    b = s.uid("hb")  # its own dark panel, so it reads on GitHub's light theme too
    s.defs.append(f'<linearGradient id="{b}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{BG1}"/><stop offset="1" stop-color="{BG0}"/></linearGradient>')
    s.add(f'<rect x="0" y="6" width="{W}" height="{H - 12}" rx="18" fill="url(#{b})"/>')
    g = s.uid("hg")
    s.defs.append(f'<linearGradient id="{g}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{col}"/><stop offset=".5" stop-color="{col}" stop-opacity=".25"/><stop offset="1" stop-color="{col}" stop-opacity="0"/></linearGradient>')
    sh = s.uid("sh")
    s.defs.append(f'<linearGradient id="{sh}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".9"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>')
    s.add(s.text(30, 82, num, "monob", f, col))
    tx = 30 + width(num, "monob", f) + 22
    s.add(s.text(tx, 84, title, "display", 68, TEXT))
    tw = width(title, "display", 68)
    if sub and tx + tw + 28 + width(sub, "mono", f) <= W - 30:
        s.add(s.text(W - 30, 82, sub, "mono", f, MUTED, anchor="end"))
    s.add(f'<rect x="30" y="110" width="{W - 60}" height="2.5" rx="1.2" fill="url(#{g})"/>')
    s.add(f'<rect x="-200" y="109" width="200" height="4.5" rx="2" fill="url(#{sh})" opacity=".8"><animate attributeName="x" values="-200;{W}" dur="3.6s" repeatCount="indefinite"/></rect>')
    s.save(name)


# ================================================================== SPARKLE STRIP
def sparkle_strip():
    W, H = 1280, 300
    s = Svg(W, H, "Sparkle: a 3D toothbrushing buddy for kids. Try the live demo.")
    frame(s, 22, PINK)
    s.add(s.text(48, 64, "FEATURED", "monob", 16, AMBER, 'letter-spacing="2"'))
    fx = 48 + width("FEATURED", "monob", 16) + 8 * 2 + 14
    s.add(f'<path transform="translate({fx:.1f} 58) scale(.62)" d="M0 -10 C1.2 -3 3 -1.2 10 0 C3 1.2 1.2 3 0 10 C-1.2 3 -3 1.2 -10 0 C-3 -1.2 -1.2 -3 0 -10Z" fill="{AMBER}"/>')
    s.add(s.text(fx + 14, 64, "TECH JAM 2026", "monob", 16, AMBER, 'letter-spacing="2"'))
    pg = s.uid("pg")
    s.defs.append(f'<linearGradient id="{pg}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#f9a8d4"/><stop offset="1" stop-color="#c4b5fd"/></linearGradient>')
    s.add(s.text(46, 128, "Sparkle", "display", 64, f"url(#{pg})"))
    sw = width("Sparkle", "display", 64)
    star = "M0 -10 C1.2 -3 3 -1.2 10 0 C3 1.2 1.2 3 0 10 C-1.2 3 -3 1.2 -10 0 C-3 -1.2 -1.2 -3 0 -10Z"
    s.css.append("@keyframes tw{0%,100%{opacity:.2;transform:scale(.6)}50%{opacity:1;transform:scale(1)}}.tw{animation:tw 2.4s ease-in-out infinite;transform-box:fill-box;transform-origin:center}")
    for i, (dx, dy, k, col) in enumerate([(14, -46, 1.1, AMBER), (38, -20, .7, "#f9a8d4"), (24, 2, .5, "#c4b5fd")]):
        s.add(f'<g transform="translate({46 + sw + dx:.0f} {128 + dy}) scale({k})"><path class="tw" style="animation-delay:{-i * .8:.1f}s" d="{star}" fill="{col}"/></g>')
    s.add(s.text(48, 172, "A fairy who brushes along with kids: five zones on live 3D teeth, sugar bugs that pop,", "body", 22, TEXT))
    s.add(s.text(48, 204, "a letter from Sparkle after every brush, and a parent view behind a PIN.", "body", 22, TEXT))
    tags = [("React + TypeScript PWA", CYAN), ("three.js 3D teeth", VIOLET), ("ElevenLabs voice + lip-sync", PINK), ("Suno theme song", AMBER), ("tsc → vitest → Playwright → Pages", LIME)]
    x, y = 48, 236
    for t, col in tags:
        w = width(t, "mono", 15) + 26
        s.add(f'<rect x="{x}" y="{y}" width="{w:.1f}" height="30" rx="15" fill="{col}" fill-opacity=".08" stroke="{col}" stroke-opacity=".45"/>' + s.text(x + 13, y + 20, t, "mono", 15, col))
        x += w + 10
    # play button
    bx, by, bw, bh = 1000, 100, 232, 64
    bg = s.uid("btn")
    s.defs.append(f'<linearGradient id="{bg}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{PINK}"/><stop offset="1" stop-color="{VIOLET}"/></linearGradient>')
    s.css.append("@keyframes ring{0%{opacity:.6;transform:scale(1)}100%{opacity:0;transform:scale(1.25)}}.ring{animation:ring 2.2s ease-out infinite;transform-box:fill-box;transform-origin:center}")
    s.add(f'<rect class="ring" x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="32" fill="none" stroke="{PINK}" stroke-width="2"/>')
    s.add(f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="32" fill="url(#{bg})"/>')
    s.add(f'<path d="M{bx + 34} {by + 20} l18 12 l-18 12z" fill="#fff"/>')
    s.add(s.text(bx + 64, by + 40, "Try the live demo", "display", 21, "#fff"))
    s.add(s.text(bx + bw / 2, by + bh + 32, "parent PIN 1234", "mono", 15, MUTED, anchor="middle"))
    s.save("sparkle.svg")


# ================================================================== FLAGSHIPS
# Both demos replay real output, never typed from memory:
#   vidsum   - the run shown in its README ("What you get") and recorded in its docs/demo.gif.
#   mcpaudit - `npx "$MCPAUDIT" ./vulnerable-server`, the fixture in its own repo, at the commit its README pins.
# Lines left out are marked with "…", the way vidsum's README marks them. When a tool changes, re-run it and
# paste the new lines; tools/check_fresh.py says when a source has moved on since the image was committed.
# Every word here is >= 12 px on a 390 px phone (Svg(readable=True) refuses to save otherwise), and no line runs off the image.
FW = 1280
F = need(FW)                      # 43.0
FBODY, FNAME = 56, 124
CW = width("a", "mono", F)         # one terminal column, 25.8
LH, CUT = 64, 40                   # terminal row, row for a "…" cut
COLS = int((FW - 2 * 40) / CW)     # 40 columns fit at 12 px on the phone
RED, ORANGE = "#ff5c7a", "#fb923c"
MCPAUDIT_PIN = "0040ed63d9bae5b0fbe0323928178455253034e9"
SNAP = 10.4                        # the preview screenshots are taken this many seconds in


def anim(attr, times, values, T, calc="linear"):
    kt = ";".join(f"{min(1, t / T):.5f}" for t in times)
    vs = ";".join(f"{v:.2f}" if isinstance(v, float) else str(v) for v in values)
    return f'<animate attributeName="{attr}" values="{vs}" keyTimes="{kt}" dur="{T}s" calcMode="{calc}" repeatCount="indefinite"/>'


def name_scrub(s, x, y, name, col, T):
    """vidsum's name plays like a clip: a playhead scrubs across, the played part fills in."""
    w = width(name, "display", FNAME)
    g, c = s.uid("ng"), s.uid("nc")
    s.defs.append(f'<linearGradient id="{g}" x1="{x}" y1="0" x2="{x + w}" y2="0" gradientUnits="userSpaceOnUse">'
                  f'<stop offset="0" stop-color="#ffffff"/><stop offset=".55" stop-color="#a5f3fc"/><stop offset="1" stop-color="{CYAN}"/></linearGradient>')
    t0, t1, end = 0.5, 2.6, T - 0.5
    s.defs.append(f'<clipPath id="{c}"><rect x="{x - 6}" y="{y - FNAME}" width="0" height="{FNAME * 1.3:.0f}">'
                  + anim("width", [0, t0, t1, end, T], [0.0, 0.0, w + 12, w + 12, 0.0], T) + "</rect></clipPath>")
    s.add(s.text(x, y, name, "display", FNAME, "none", f'stroke="{col}" stroke-opacity=".5" stroke-width="2"'))
    s.add(f'<g clip-path="url(#{c})">' + s.text(x, y, name, "display", FNAME, f"url(#{g})") + "</g>")
    # the playhead and its little time flag
    ph = (f'<g>{anim("opacity", [0, t0, t1, t1 + .5, T], [0, 1, 1, 0, 0], T)}'
          f'<g><animateTransform attributeName="transform" type="translate" values="0 0;0 0;{w + 6:.1f} 0;{w + 6:.1f} 0" '
          f'keyTimes="0;{t0 / T:.4f};{t1 / T:.4f};1" dur="{T}s" repeatCount="indefinite"/>'
          f'<rect x="{x - 3}" y="{y - FNAME + 6}" width="5" height="{FNAME + 10}" rx="2.5" fill="{CYAN}"/>'
          f'<path d="M{x - 13} {y - FNAME + 2} h26 l-13 15z" fill="{CYAN}"/></g></g>')
    s.add(ph)
    return w


def name_xray(s, x, y, name, col, P):
    """mcpaudit's name goes under an X-ray: a scanning window shows each letter's skeleton."""
    w = width(name, "display", FNAME)
    band, hatch = s.uid("xb"), s.uid("xh")
    bw = 150
    s.defs.append(f'<pattern id="{hatch}" width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="3" fill="{CYAN}" fill-opacity=".55"/></pattern>')
    top, hh = y - FNAME * .9, FNAME * 1.18
    s.defs.append(f'<clipPath id="{band}"><rect x="0" y="{top:.1f}" width="{bw}" height="{hh:.1f}">'
                  f'<animate attributeName="x" values="{x - bw - 40};{x + w + 40}" dur="{P}s" repeatCount="indefinite"/></rect></clipPath>')
    s.add(s.text(x, y, name, "display", FNAME, TEXT))
    s.add(f'<g clip-path="url(#{band})"><rect x="{x - bw - 60}" y="{top:.1f}" width="{w + 2 * bw + 120}" height="{hh:.1f}" fill="#04131c"/>'
          f'<rect x="{x - bw - 60}" y="{top:.1f}" width="{w + 2 * bw + 120}" height="{hh:.1f}" fill="{CYAN}" fill-opacity=".07"/>'
          + s.text(x, y, name, "display", FNAME, f"url(#{hatch})", f'stroke="{CYAN}" stroke-width="2.2"') + "</g>")
    for dx in (0, bw):  # the two bright edges of the window
        s.add(f'<rect x="0" y="{top:.1f}" width="3" height="{hh:.1f}" fill="{CYAN}" opacity=".9">'
              f'<animate attributeName="x" values="{x - bw - 40 + dx};{x + w + 40 + dx}" dur="{P}s" repeatCount="indefinite"/></rect>')
    return w


def flag_frame_head(s, lines, meta, col, draw_name):
    """Label row, the lettered name, two lines of what it does. No number here: the section header carries it."""
    frame(s, 26, col)
    X = 64
    s.add(s.text(X, 96, "FLAGSHIP", "monob", F, col, 'letter-spacing="6"'))
    s.add(s.tspans(FW - X, 96, [(meta, MUTED)], "mono", F, 'text-anchor="end"'))
    draw_name(s, X - 6, 236)
    y = 318
    for ln in lines:
        assert width(ln, "body", FBODY) <= FW - 2 * X, ln
        s.add(s.text(X, y, ln, "body", FBODY, "#c9d3ea"))
        y += 68
    return y + 4  # top of the terminal band


def term_rows(script):
    h = 0
    for it in script:
        h += CUT if it[0] == "cut" else LH
    return h


def term_band(s, top, script, T, start=0.6, cps=24):
    """Edge-to-edge terminal band. Rows print in order on a T-second loop; returns (row ys, time all printed, bottom)."""
    bar = 54
    rows_h = term_rows(script)
    bottom = top + bar + 30 + rows_h + 10
    s.add(f'<rect x="2" y="{top}" width="{FW - 4}" height="{bottom - top}" fill="#060a14"/>'
          f'<line x1="2" y1="{top}" x2="{FW - 2}" y2="{top}" stroke="{LINE}" stroke-width="1.5"/>'
          f'<line x1="2" y1="{bottom}" x2="{FW - 2}" y2="{bottom}" stroke="{LINE}" stroke-width="1.5"/>'
          f'<line x1="2" y1="{top + bar}" x2="{FW - 2}" y2="{top + bar}" stroke="{LINE}" stroke-opacity=".6"/>')
    for i, c in enumerate(["#ff5f57", "#febc2e", "#28c840"]):
        s.add(f'<circle cx="{40 + i * 30}" cy="{top + bar / 2}" r="9" fill="{c}"/>')
    X = 40
    end = T - 0.6
    y = top + bar + 30
    t = start
    cur = []            # cursor keyframes (time, x, y)
    ys = []
    for it in script:
        kind = it[0]
        rh = CUT if kind == "cut" else LH
        base = y + (rh - LH) + 44 if kind != "cut" else y + 26
        ys.append(base)
        if kind == "cmd":
            text = it[1]
            sign = it[2] if len(it) > 2 else "$"
            assert 2 + len(text) <= COLS, text
            s.add(f'<g opacity="0">{discrete("opacity", [0.0, t, end], [0, 1, 0], T)}' + s.text(X, base, sign, "monob", F, LIME if sign == "$" else MUTED) + "</g>")
            cid = s.uid("tc")
            t1 = t + 0.35
            times, vals = [0.0], [0.0]
            cur.append((t, X + 2 * CW, base))  # cursor waits at the start of the line, then follows the typing
            for k in range(1, len(text) + 1):
                times.append(t1 + k / cps)
                vals.append(k * CW)
                cur.append((t1 + k / cps, X + (2 + k) * CW, base))
            times, vals = times + [end], vals + [0.0]
            s.defs.append(f'<clipPath id="{cid}"><rect x="{X + 2 * CW:.1f}" y="{base - F}" width="0" height="{F * 1.6:.0f}">{discrete("width", times, vals, T)}</rect></clipPath>')
            s.add(f'<g clip-path="url(#{cid})">' + s.text(X + 2 * CW, base, text, "mono", F, TEXT) + "</g>")
            t = t1 + len(text) / cps + 0.45
        elif kind == "prompt":
            s.add(f'<g opacity="0">{discrete("opacity", [0.0, t, end], [0, 1, 0], T)}' + s.text(X, base, it[1] if len(it) > 1 else "$", "monob", F, LIME) + "</g>")
            cur.append((t, X + 2 * CW, base))
            t += 0.2
        else:
            if kind == "cut":
                inner = s.text(X, base, "…", "mono", F, MUTED)
            else:
                parts = it[1]
                n = sum(len(p) for p, _ in parts)
                assert n <= COLS, parts
                inner = s.tspans(X, base, parts, "mono", F)
                if kind == "x":  # mcpaudit's ✖ (not in JetBrains Mono, so drawn)
                    cx, cy, r = X + CW * .45, base - F * .33, F * .2
                    inner += (f'<path d="M{cx - r:.1f} {cy - r:.1f} L{cx + r:.1f} {cy + r:.1f} M{cx + r:.1f} {cy - r:.1f} L{cx - r:.1f} {cy + r:.1f}" '
                              f'stroke="{it[2]}" stroke-width="5" stroke-linecap="round"/>')
            s.add(f'<g opacity="0">{discrete("opacity", [0.0, t, end], [0, 1, 0], T)}{inner}</g>')
            t += 0.22
        y += rh
    done = t
    # cursor: follows the typing, then waits on the last prompt
    last = cur[-1]
    ts = [0.0] + [c[0] for c in cur] + [end]
    xs = [cur[0][1]] + [c[1] for c in cur] + [cur[0][1]]
    yy = [cur[0][2]] + [c[2] for c in cur] + [cur[0][2]]
    s.css.append("@keyframes tblink{50%{opacity:0}}.tblink{animation:tblink 1s steps(1) infinite}")
    s.add(f'<rect class="tblink" x="{xs[0]:.1f}" y="{yy[0] - F + 6:.1f}" width="{CW * .62:.1f}" height="{F + 4}" fill="{CYAN}">'
          f'{discrete("x", ts, xs, T)}{discrete("y", ts, [v - F + 6 for v in yy], T)}</rect>')
    return ys, done, bottom


VID_SCRIPT = [
    # the same command as the recording, split with a shell line continuation to fit 40 columns
    ("cmd", "uvx vidsum-local \\"),
    ("cmd", "zero-gravity-coffee-cup.webm", ">"),
    ("out", [("01_1b1d0c2cf1: ", MUTED), ("key frames and OCR", TEXT)]),
    ("out", [("01_1b1d0c2cf1: ", MUTED), ("transcribing", TEXT)]),
    # left out: the eight "frame 1/8 ..." lines and the summary path, all wider than 40 columns;
    # the summary itself is drawn below as a timeline
    ("cut",),
    ("out", [("1/1 done. Index: ", TEXT), ("vidsum-output/index.md", CYAN)]),
    ("prompt",),
]
# From the summary in vidsum's README, "What you get": every point cites where it came from.
# [audio ...] tags and the timed key quotes, which come from the transcript
VID_AUDIO = [(3.66, 5.68), (13.30, 25.40), (19.44, 21.76), (39.32, 44.98), (39.32, 44.02)]
VID_SCREEN = [0.0, 5.99, 23.97]     # [screen 00:00], [screen 00:05.99], [screen 00:23.97]
VID_OCR = [23.97, 41.94]            # [OCR 00:23.97], [OCR 00:41.94]
VID_CITES = [  # (lane, seconds, tag, quote) shown one at a time as the playhead reaches them
    ("screen", 5.99, "[screen 00:05.99]", 'Title card text reading "SCIENCE@NASA" and "The Zero Gravity Coffee Cup".'),
    ("audio", 19.44, "[00:19.44–00:21.76]", "“There is no up and no down.”", "Key quote, word for word from the audio."),
    ("audio", 39.32, "[00:39.32–00:44.02]", "“Physics professor Mark Weislegel of Portland State University has given a lot of thought”"),
    ("ocr", 41.94, "[OCR 00:41.94]", "“Mark Weislogel”", "Audio heard “Weislegel”. Both are kept."),
]
LANE_COL = {"audio": CYAN, "screen": VIOLET, "ocr": AMBER}


def flagship_vidsum():
    T = 20
    QL, LANE = 62, 60
    lines = ["Summarize any video locally.", "No API cost, no upload."]
    intro = ("summary.md", MUTED, [("Every point says when and where it came from:", TEXT), ("the audio, the picture, or text on screen.", MUTED)])

    def panel(tag, col, rows):
        out = []
        for txt, c in rows:
            out += [(ln, c) for ln in wrap(txt, "body", F, FW - 128)]
        return tag, col, out

    panels = [panel(*intro[:2], intro[2])]
    for lane, v, tag, quote, *note in VID_CITES:
        panels.append(panel(tag, LANE_COL[lane], [(quote, TEXT)] + [(n, MUTED) for n in note]))
    cap_lines = max(len(p[2]) for p in panels)
    assert cap_lines == 2 and all(len(p[2]) == cap_lines for p in panels), [len(p[2]) for p in panels]
    tl_h = 40 + 48 + 64 + (cap_lines - 1) * QL + 74 + 2 * LANE + 72 + 36
    head_end = 318 + len(lines) * 68 + 4
    H = int(head_end + 54 + 30 + term_rows(VID_SCRIPT) + 10 + tl_h)
    s = Svg(FW, H, "vidsum: summarize any video locally, no API cost, no upload. A terminal run on a NASA clip, "
            "then a timeline of where each point of the summary comes from: audio, screen and on-screen text.", readable=True)
    top = flag_frame_head(s, lines, "Python   MIT", CYAN, lambda s_, x, y: name_scrub(s_, x, y, "vidsum", CYAN, T))
    ys, done, bottom = term_band(s, top, VID_SCRIPT, T)

    # ---- the evidence timeline: every mark is a tag in the README's sample summary of this run
    X0, X1 = 300, FW - 64
    sec = lambda v: X0 + (X1 - X0) * v / 45.0
    cap_y = bottom + 40 + 48       # tag row baseline
    q_y = cap_y + 64               # first text line baseline
    lane_y0 = q_y + (cap_lines - 1) * QL + 74
    lane_y = {"audio": lane_y0, "screen": lane_y0 + LANE, "ocr": lane_y0 + 2 * LANE}
    for k, lab in (("audio", "audio"), ("screen", "screen"), ("ocr", "OCR")):
        s.add(s.text(64, lane_y[k] + 16, lab, "mono", F, LANE_COL[k]))
        s.add(f'<rect x="{X0}" y="{lane_y[k] - 2}" width="{X1 - X0}" height="4" rx="2" fill="{LINE}"/>')
    ax_y = lane_y0 + 2 * LANE + 72
    s.add(s.text(X0, ax_y, "00:00", "mono", F, MUTED))
    s.add(s.text(X1, ax_y, "00:45", "mono", F, MUTED, anchor="end"))
    for v in (15, 30):
        s.add(f'<rect x="{sec(v) - 1:.1f}" y="{lane_y0 - 24}" width="2" height="{2 * LANE + 48}" fill="{LINE}" opacity=".7"/>')
    for a, b in VID_AUDIO:
        s.add(f'<rect x="{sec(a):.1f}" y="{lane_y0 - 10}" width="{sec(b) - sec(a):.1f}" height="20" rx="10" fill="{CYAN}" fill-opacity=".38"/>')
    for v in VID_SCREEN:
        s.add(f'<circle cx="{sec(v):.1f}" cy="{lane_y["screen"]}" r="11" fill="{VIOLET}"/>')
    for v in VID_OCR:
        oy = lane_y["ocr"]
        s.add(f'<rect x="{sec(v) - 10:.1f}" y="{oy - 10}" width="20" height="20" rx="3" fill="{AMBER}" transform="rotate(45 {sec(v):.1f} {oy})"/>')

    # playhead: starts once the terminal has printed, stops on each cited point while its line is up
    t = done + 0.3
    keys_t, keys_v = [0.0, t], [0.0, 0.0]
    starts = []
    for lane, v, *_ in VID_CITES:
        t += 0.25 + 0.03 * (v - keys_v[-1])
        keys_t.append(t)
        keys_v.append(v)
        starts.append(t)
        t += 2.4
        keys_t.append(t)
        keys_v.append(v)
    t += 0.4
    keys_t.append(t)
    keys_v.append(45.0)
    assert t < T - 0.6, t
    keys_t += [T - 0.6, T]
    keys_v += [45.0, 0.0]
    xs = [sec(v) - sec(0) for v in keys_v]
    ph_top, ph_bot = lane_y0 - 36, lane_y["ocr"] + 26
    s.add(f'<g><animateTransform attributeName="transform" type="translate" values="{";".join(f"{x:.1f} 0" for x in xs)}" '
          f'keyTimes="{";".join(f"{k / T:.5f}" for k in keys_t)}" dur="{T}s" repeatCount="indefinite"/>'
          f'<rect x="{X0 - 2.5}" y="{ph_top}" width="5" height="{ph_bot - ph_top}" rx="2.5" fill="#ffffff"/>'
          f'<path d="M{X0 - 12} {ph_top - 4} h24 l-12 14z" fill="#ffffff"/></g>')

    # one panel at a time: the intro until the playhead starts, then each cited line until the next one arrives
    spans = [(0.0, starts[0])] + [(a, starts[k + 1] if k + 1 < len(starts) else T - 0.6) for k, a in enumerate(starts)]
    marks = [None] + [(LANE_COL[c[0]], sec(c[1]), lane_y[c[0]]) for c in VID_CITES]
    for (tag, col, rows), (a, b), mk in zip(panels, spans, marks):
        g = s.text(64, cap_y, tag, "mono", F, col)
        for k, (ln, c) in enumerate(rows):
            g += s.text(64, q_y + k * QL, ln, "body", F, c)
        if mk:
            g += f'<circle cx="{mk[1]:.1f}" cy="{mk[2]}" r="22" fill="none" stroke="{mk[0]}" stroke-width="3"/>'
        anim_ = discrete("opacity", [0.0, b], [1, 0], T) if a == 0.0 else discrete("opacity", [0.0, a, b], [0, 1, 0], T)
        s.add(f'<g opacity="{1 if a == 0.0 else 0}">{anim_}{g}</g>')
    s.save("flag-vidsum.svg")


GATE = 'mcpaudit: gate FAILED — found finding(s) at or above "high". (exit 1)'
assert GATE[:COLS].endswith("finding(s)"), GATE[:COLS]
MCP_SCRIPT = [
    ("cmd", 'npx "$MCPAUDIT" ./vulnerable-server'),
    ("cut",),  # "mcpaudit — static MCP server security scan" is 42 columns
    ("out", [("target: ./vulnerable-server", MUTED)]),
    ("out", [("scanned 3 file(s); ", MUTED), ("17 finding(s)", TEXT)]),
    ("cut",),
    ("x", [("  ", TEXT), ("[CRITICAL]", RED), (" MCP001  ", TEXT), ("src/index.js:21:11", MUTED)], RED),
    ("cut",),
    ("x", [("  ", TEXT), ("[HIGH]", ORANGE), (" MCP002  ", TEXT), ("src/index.js:30:52", MUTED)], ORANGE),
    ("cut",),
    ("x", [("  ", TEXT), ("[HIGH]", ORANGE), (" MCP005  ", TEXT), ("src/index.js:40:20", MUTED)], ORANGE),
    ("cut",),
    # stderr (bin/mcpaudit.js:268), 69 characters: a 40-column terminal wraps it after column 40
    ("out", [(GATE[:COLS], RED)]),
    ("out", [(GATE[COLS:], RED)]),
    ("prompt",),
]
MCP_TALLY = [(5, "critical", RED), (8, "high", ORANGE), (3, "medium", AMBER), (1, "low", MUTED)]


def flagship_mcpaudit():
    T, P = 18, 3
    lines = ["A security X-ray for MCP servers.", "Reads the code, never runs it."]
    tally_h = 40 + 24 + 34 + 34 + 44
    head_end = 318 + len(lines) * 68 + 4
    H = int(head_end + 54 + 30 + term_rows(MCP_SCRIPT) + 10 + tally_h)
    s = Svg(FW, H, "mcpaudit: a security X-ray for MCP servers that reads the code and never runs it. "
            "A real scan of the vulnerable-server test fixture: 17 findings, 5 critical, 8 high, 3 medium, 1 low.", readable=True)
    top = flag_frame_head(s, lines, "JavaScript   MIT", VIOLET, lambda s_, x, y: name_xray(s_, x, y, "mcpaudit", VIOLET, P))
    ys, done, bottom = term_band(s, top, MCP_SCRIPT, T)
    # the X-ray beam sweeps the output once it is printed; each finding glows as the beam crosses it
    y_a, y_b = ys[1] - LH + 8, ys[-1] + 18
    span = y_b - y_a
    beam = s.uid("beam")
    s.defs.append(f'<linearGradient id="{beam}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{CYAN}" stop-opacity="0"/>'
                  f'<stop offset=".85" stop-color="{CYAN}" stop-opacity=".16"/><stop offset="1" stop-color="{CYAN}" stop-opacity=".9"/></linearGradient>')
    show = discrete("opacity", [0.0, done, T - 0.6], [0, 1, 0], T)
    s.add(f'<g opacity="0">{show}<rect x="2" y="{y_a - 90}" width="{FW - 4}" height="90" fill="url(#{beam})">'
          f'<animate attributeName="y" values="{y_a - 90};{y_b - 90}" dur="{P}s" repeatCount="indefinite"/></rect></g>')
    for it, yb in zip(MCP_SCRIPT, ys):
        if it[0] != "x":
            continue
        f = (yb - 10 - y_a) / span
        a, b = max(0.0, f - .02), min(1.0, f + .22)
        s.add(f'<g opacity="0">{show}<rect x="2" y="{yb - F + 2}" width="{FW - 4}" height="{F + 12}" fill="{it[2]}" opacity="0">'
              f'<animate attributeName="opacity" values="0;0;.22;0;0" keyTimes="0;{a:.3f};{min(1, a + .03):.3f};{b:.3f};1" dur="{P}s" repeatCount="indefinite"/></rect></g>')
    # severity tally, from the summary line of the same run
    y = bottom + 40
    X0, X1 = 64, FW - 64
    total = sum(n for n, _, _ in MCP_TALLY)
    x = X0
    clip = s.uid("tal")
    s.defs.append(f'<clipPath id="{clip}"><rect x="{X0}" y="{y}" width="0" height="24">'
                  + anim("width", [0, done, done + 1.0, T - 0.6, T], [0.0, 0.0, float(X1 - X0), float(X1 - X0), 0.0], T) + "</rect></clipPath>")
    segs = ""
    for n, lab, col in MCP_TALLY:
        w = (X1 - X0) * n / total
        segs += f'<rect x="{x + 2:.1f}" y="{y}" width="{w - 4:.1f}" height="24" rx="6" fill="{col}"/>'
        x += w
    s.add(f'<g clip-path="url(#{clip})">{segs}</g>')
    # the counts sit under the bar, spread edge to edge; each number in its severity colour
    ly = y + 24 + 34 + 34
    words = [(f"{n} ", col, lab) for n, lab, col in MCP_TALLY]
    ws = [width(a + b, "mono", F) for a, _, b in words]
    gap = (X1 - X0 - sum(ws)) / (len(ws) - 1)
    assert gap >= 40, gap
    x = X0
    for (num, col, lab), w in zip(words, ws):
        s.add(s.tspans(x, ly, [(num, col), (lab, MUTED)], "mono", F))
        x += w + gap
    s.save("flag-mcpaudit.svg")


# ================================================================== PROJECT CARDS
CATS = {"tool": ("AGENT TOOLING", VIOLET), "research": ("RESEARCH", CYAN), "data": ("ML DATA INFRA", LIME), "app": ("APPS", PINK)}
LANG = {"JavaScript": "#f1e05a", "Python": "#3572A5", "Swift": "#F05138", "TypeScript": "#3178c6"}
# One card per row, full width, so the smallest word is still 12 px on a phone.
CARDS = [
    ("slopguard", "tool", "Python", "web, CLI, skill", "Catch AI slop before it ships: a free, in-browser AI-slop detector and de-slopper."),
    ("tokenstack", "tool", "JavaScript", "Claude Code", "Per-layer token attribution for Claude Code: by MCP server, subagent, skill and tool family."),
    ("embodied-data", "data", "Python", "on PyPI", "Converter and validator for embodied-AI datasets: AgiBot World, LeRobot v3 and more."),
    ("agenttoolbench-code", "research", "Python", "benchmark", "Benchmarking silent security failures in AI coding agents: file reads, shell commands, dependency installs, tool results."),
]
# Everything else: one line of Markdown each (text, not images, so it reads on a phone).
MORE = [
    ("agentguard", "AST linter that flags unguarded shell, filesystem, network and eval sinks in AI-agent tool calls."),
    ("aclaim", "Re-runs an AI coding agent's claims (tests pass, build green, files touched) and emits a pass/fail receipt."),
    ("spendguard", "Hard-caps an AI coding agent's token spend per project. Never logs keys or prompt bodies."),
    ("llm-inference-lab", "Reproducible LLM inference benchmarking: quantization sweeps with honest per-process measurement."),
    ("agentic-serving-lab", "Research harness: does agentic tool-pausing waste KV cache in LLM serving?"),
    ("agibridge", "Multi-tenant ML data-infra SaaS on embodied-data: FastAPI, React, Postgres, R2, Stripe, Clerk."),
    ("matchday-passport", "A pocket passport for football fans: stamp every match you attend."),
    ("huidu", "Brings back the lines you highlighted in WeChat Read, a few each day. Data stays in your browser."),
]


def wrap(text, key, size, maxw):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if width(t, key, size) > maxw and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    return lines + [cur]


def card(i, name, cat, lang, tag, desc):
    W = 1280
    label, col = CATS[cat]
    f = need(W)
    X = 64
    dl = wrap(desc, "body", f, W - 2 * X)
    assert len(dl) <= 3 and len(dl[-1].split()) >= 2, (name, dl)  # no one-word last line
    y_name, y_desc = 182, 254
    y_foot = y_desc + (len(dl) - 1) * 60 + 82
    H = y_foot + 46
    s = Svg(W, H, f"{name}: {desc}", readable=True)
    frame(s, 22, col)
    gl = s.uid("gl")
    s.defs.append(f'<linearGradient id="{gl}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{col}" stop-opacity="0"/><stop offset=".5" stop-color="{col}" stop-opacity=".9"/><stop offset="1" stop-color="{col}" stop-opacity="0"/></linearGradient>')
    s.add(f'<rect x="-220" y="1" width="220" height="2.5" fill="url(#{gl})"><animate attributeName="x" values="-220;{W}" dur="5s" begin="{-i * 1.1:.1f}s" repeatCount="indefinite"/></rect>')
    s.add(f'<rect x="1" y="40" width="5" height="{H - 80}" rx="2.5" fill="{col}" opacity=".85"/>')
    # category as an overline, the repo name under it, then what it does, then language and where it runs
    s.add(s.text(X, 92, label, "monob", f, col, 'letter-spacing="3"'))
    s.add(s.text(X - 4, y_name, name, "display", 84, TEXT))
    nw = width(name, "display", 84)
    s.add(s.text(X - 4 + nw + 18, y_name - 6, "↗", "display", 60, col))
    for k, ln in enumerate(dl):
        s.add(s.text(X, y_desc + k * 60, ln, "body", f, "#c3cde4"))
    s.add(f'<circle cx="{X + 12}" cy="{y_foot - 15}" r="12" fill="{LANG.get(lang, MUTED)}"/>'
          + s.tspans(X + 38, y_foot, [(lang, MUTED), ("   " + tag, MUTED)], "mono", f))
    s.save(f"card-{name}.svg")


# ================================================================== STACK MARQUEE
STACK = [
    [("python", "Python"), ("typescript", "TypeScript"), ("javascript", "JavaScript"), ("swift", "Swift"), ("cplusplus", "C++"), ("react", "React"),
     ("threedotjs", "three.js"), ("nodedotjs", "Node.js"), ("vite", "Vite"), ("vitest", "Vitest"), ("fastapi", "FastAPI"), ("postgresql", "Postgres"), ("apple", "iOS")],
    [("pytorch", "PyTorch"), ("huggingface", "Hugging Face"), ("nvidia", "CUDA"), ("anthropic", "Anthropic"), ("claude", "Claude Code"), ("docker", "Docker"),
     ("githubactions", "GitHub Actions"), ("cloudflare", "Cloudflare R2"), ("stripe", "Stripe"), ("clerk", "Clerk"), ("linux", "Linux / Slurm"), ("blender", "Blender"),
     ("unity", "Unity"), ("godotengine", "Godot"), ("ffmpeg", "FFmpeg")],
]


def brand():
    p = os.path.join(TOOLS, "icons", "colors.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def lum(hexc):
    r, g, b = (int(hexc[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def stack():
    W, H = 1280, 236
    s = Svg(W, H, "Toolbox: " + ", ".join(n for row in STACK for _, n in row))
    frame(s, 22, VIOLET)
    colors = brand()
    fm, fg = s.uid("edge"), s.uid("eg")
    s.defs.append(f'<linearGradient id="{fg}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".08" stop-color="#fff"/><stop offset=".92" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
                  f'<mask id="{fm}"><rect width="{W}" height="{H}" fill="url(#{fg})"/></mask>')
    s.add(f'<g mask="url(#{fm})">')
    for r, row in enumerate(STACK):
        y = 40 + r * 92
        chips, x = [], 0
        for slug, label in row:
            svg = open(os.path.join(TOOLS, "icons", slug + ".svg"), encoding="utf-8").read()
            path = re.search(r'<path d="([^"]+)"', svg).group(1)
            c = "#" + colors.get(slug, "ffffff")
            if lum(c[1:]) < 0.2:
                c = "#e8edf8"
            elif lum(c[1:]) < 0.5:  # lift dark brand colours so they read on the dark chip
                rgb = [int(c[k:k + 2], 16) for k in (1, 3, 5)]
                c = "#" + "".join(f"{int(v + (255 - v) * .38):02x}" for v in rgb)
            w = width(label, "body", 19) + 76
            chips.append(f'<g transform="translate({x:.1f} 0)"><rect width="{w:.1f}" height="60" rx="16" fill="#0e1629" stroke="{LINE}"/>'
                         f'<g transform="translate(18 18) scale(1)"><path d="{path}" fill="{c}"/></g>' + s.text(54, 37, label, "body", 19, TEXT) + "</g>")
            x += w + 14
        total = x
        dur = total / 38
        name = f"mq{r}"
        dirn = "" if r == 0 else " reverse"
        s.css.append(f"@keyframes {name}{{to{{transform:translateX(-{total:.1f}px)}}}}.{name}{{animation:{name} {dur:.1f}s linear infinite{dirn}}}")
        s.add(f'<g transform="translate(0 {y})"><g class="{name}">{"".join(chips)}<g transform="translate({total:.1f} 0)">{"".join(chips)}</g></g></g>')
    s.add("</g>")
    s.save("stack.svg")


# ================================================================== FOOTER
def footer():
    W, H = 1280, 150
    s = Svg(W, H, "Thanks for stopping by")
    clip = s.uid("fc")
    s.defs.append(f'<clipPath id="{clip}"><rect width="{W}" height="{H}" rx="22"/></clipPath>')
    s.add(f'<g clip-path="url(#{clip})"><rect width="{W}" height="{H}" fill="{BG0}"/>')
    for i, (col, op, dur, amp, y0) in enumerate([(VIOLET, .30, 9, 16, 62), (CYAN, .20, 12, 12, 78), (PINK, .16, 15, 10, 92)]):
        pts = []
        for k in range(0, 2 * W + 41, 40):
            pts.append(f"{k},{y0 + amp * math.sin(k / W * 4 * math.pi + i):.1f}")
        d = f"M0,{H} L" + " L".join(pts) + f" L{2 * W + 40},{H} Z"
        s.css.append(f"@keyframes wv{i}{{to{{transform:translateX(-{W}px)}}}}.wv{i}{{animation:wv{i} {dur}s linear infinite}}")
        s.add(f'<path class="wv{i}" d="{d}" fill="{col}" fill-opacity="{op}"/>')
    s.add("</g>")
    s.add(s.text(W / 2, 40, "thanks for stopping by  //  github.com/allenwu-blip", "mono", 18, TEXT, anchor="middle"))
    s.save("footer.svg")


# ================================================================== README
def readme():
    def img(src, alt, href=None):
        tag = f'<img src="{src}" width="100%" alt="{alt}">'
        return f'<a href="{href}">{tag}</a>' if href else tag

    cards = "\n\n".join(img(f"assets/card-{n}.svg", f"{n}: {d}", f"https://github.com/{USER}/{n}") for n, _, _, _, d in CARDS)
    more = "<br>\n".join(
        f'<a href="https://github.com/{USER}/{n}"><b>{n}</b></a> &nbsp;{d}' for n, d in MORE)
    md = f"""<div align="center">

{img("assets/hero.svg", "Allen Wu: open-source tools for AI coding agents. CS + Movement Science at the University of Michigan")}

{img("assets/terminal.svg", "Terminal: whoami, what I am building now, my open-source tools")}

{img("assets/h-tools.svg", "01 For AI coding agents, open source")}

{img("assets/flag-vidsum.svg", "vidsum: summarize any video locally, no API cost, no upload. Demo: a terminal run on a NASA clip and a timeline of where each point of the summary comes from", f"https://github.com/{USER}/vidsum")}

</div>

```bash
uvx vidsum-local setup
uvx vidsum-local "https://www.youtube.com/watch?v=jNQXAC9IVRw"
```

<div align="center">

{img("assets/flag-mcpaudit.svg", "mcpaudit: a security X-ray for MCP servers that reads the code and never runs it. Demo: a real scan with 17 findings", f"https://github.com/{USER}/mcpaudit")}

</div>

```bash
npx allenwu-blip/mcpaudit#{MCPAUDIT_PIN} ./path-to-an-mcp-server
```

<div align="center">

{img("assets/h-now.svg", "02 Now shipping: Sparkle")}

{img("assets/sparkle-story.gif", "Sparkle's 3D opening film", DEMO)}

{img("assets/sparkle.svg", "Sparkle: try the live demo (parent PIN 1234)", DEMO)}

{img("assets/h-build.svg", "03 More tools")}

{cards}

</div>

<p>
{more}
</p>

<div align="center">

{img("assets/h-stack.svg", "04 Toolbox")}

{img("assets/stack.svg", "Languages and tools")}

{img("assets/h-activity.svg", "05 Activity")}

{img("profile-3d-contrib/profile-night-rainbow.svg", "3D contribution graph")}

{img("profile-3d-contrib/snake.svg", "Contribution snake")}

{img("assets/footer.svg", "Thanks for stopping by")}

<sub>The animated SVGs here are drawn by <a href="tools/build.py">tools/build.py</a>; the activity graphs refresh daily via GitHub Actions.</sub>

</div>
"""
    open(os.path.join(ROOT, "README.md"), "w", encoding="utf-8").write(md)
    print("  README.md")


if __name__ == "__main__":
    print("building:")
    hero()
    terminal()
    header("h-tools.svg", "01", "For AI coding agents", "// open source", CYAN)
    header("h-now.svg", "02", "Now shipping", "// Tech Jam 2026", PINK)
    header("h-build.svg", "03", "More tools", "// agents, research, data", VIOLET)
    header("h-stack.svg", "04", "Toolbox", "// what they are made of", CYAN)
    header("h-activity.svg", "05", "Activity", "// refreshed daily", LIME)
    flagship_vidsum()
    flagship_mcpaudit()
    sparkle_strip()
    for i, p in enumerate(CARDS):
        card(i, *p)
    stack()
    footer()
    readme()
    keep = {f"card-{c[0]}.svg" for c in CARDS}
    for fn in sorted(os.listdir(ASSETS)):  # cards that left the page
        if fn.startswith("card-") and fn not in keep:
            os.remove(os.path.join(ASSETS, fn))
            print(f"  removed {fn}")
    print(f"\nsmallest text per image on a {PHONE} px phone column (390 px phone):")
    for name, w, low, px, rd in SIZE_LOG:
        print(f"  {name:<24} {low:>5g} x {PHONE} / {w} = {px:5.2f} px  {'(new, checked >= 12)' if rd else '(kept as it was)'}")
