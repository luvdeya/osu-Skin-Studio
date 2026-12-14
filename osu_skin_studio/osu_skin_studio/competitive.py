"""Competitive-skin helpers (no GUI): hidden elements, playfield border config, lazer HUD layout model."""
from __future__ import annotations

import struct
import zlib

# (key, label, description, files that get a transparent image, hidden by default)
HIDEABLE = [
    ("sliderend", "Slider end circles", "Never draw the circle at the end of sliders (sliderendcircle + overlay).",
     ["sliderendcircle.png", "sliderendcircleoverlay.png"], True),
    ("cursorparticles", "Cursor particles (stars)",
     "Stops the stars that drop from the cursor during breaks and kiai (star2).", ["star2.png"], True),
    ("hitparticles", "Hit particles", "Hides the particles that burst from 50/100/miss hits (particle50/100/300).",
     ["particle50.png", "particle100.png", "particle300.png"], False),
    ("hitlighting", "Hit lighting glow", "Hides the glow behind hit circles (lighting).", ["lighting.png"], False),
    ("comboburst", "Combo bursts", "Hides the combo burst images.", ["comboburst.png"], False),
    ("cursorsmoke", "Cursor smoke", "Hides the smoke trail drawn while the smoke key is held.", ["cursor-smoke.png"], False),
    ("healthfill", "Health bar fill", "Hides the health bar fill and its flashing states.",
     ["scorebar-colour.png", "scorebar-colour-0.png", "scorebar-ki.png", "scorebar-kidanger.png",
      "scorebar-kidanger2.png"], False),
    ("countdown", "Countdown graphics", "Hides the 3-2-1 / ready / go graphics.",
     ["count1.png", "count2.png", "count3.png", "ready.png", "go.png"], False),
]
HIDE_FILES = {k: files for k, _l, _d, files, _o in HIDEABLE}
DEFAULT_HIDDEN = {k for k, _l, _d, _f, _on in HIDEABLE if k not in ("cursorsmoke", "healthfill")}


def transparent_png(w: int = 1, h: int = 1) -> bytes:
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\x00\x00\x00\x00" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def default_border() -> dict:
    """Standard playfield border (the geometry the popular vv_idke_trail skin uses on a 1366x786 overlay)."""
    return {"enabled": False, "w": 1366, "h": 786, "x": 218, "y": 34, "rw": 930, "rh": 727,
            "style": "full", "thickness": 2, "color": [64, 64, 72], "opacity": 1.0, "corner": 60,
            "outside": "solid", "outside_color": [0, 0, 0], "outside_opacity": 0.2, "stripe": 10}


# ---- osu!lazer HUD layout (MainHUDComponents.json)
STAGE = (1366.0, 768.0)       # reference screen used by the HUD layout editor
TYPE_SUFFIX = ", osu.Game, Version=2026.1204.0.0, Culture=neutral, PublicKeyToken=null"

# short class name -> (label, section, anchor, origin, position, scale, default box size at scale 1)
HUD_TYPES = {
    "LegacyScoreCounter": ("Score counter", "global", 33, 33, (0, 0), 0.96, (260, 46)),
    "LegacyAccuracyCounter": ("Accuracy counter", "global", 33, 33, (0, 33.6), 0.576, (190, 46)),
    "LegacySongProgress": ("Song progress (legacy)", "global", 33, 34, (-117.6, 48.9), 1.0, (90, 28)),
    "LegacyHealthDisplay": ("Health bar", "global", 9, 9, (0, 0), 1.0, (330, 40)),
    "ArgonSongProgress": ("Song progress (bar)", "global", 9, 9, (0, 0), 0.5, (1366, 60)),
    "LegacyPerformancePointsCounter": ("PP counter", "global", 9, 9, (19, 21), 0.96, (140, 40)),
    "FlowKeyCounterDisplay": ("Key counter (flow)", "global", 36, 36, (0, -34), 0.6, (120, 200)),
    "LegacyDefaultComboCounter": ("Combo counter", "osu", 12, 12, (0, 0), 1.28, (170, 60)),
    "LegacyKeyCounterDisplay": ("Key counter (legacy)", "osu", 34, 33, (0, -64), 1.0, (96, 90)),
    "SpectatorList": ("Spectator list", "osu", 12, 12, (10, -95), 1.0, (75, 100)),
    "DrawableGameplayLeaderboard": ("Leaderboard", "osu", 12, 12, (10, -280), 1.0, (277, 300)),
    "LegacyBarHitErrorMeter": ("Hit error bar", "osu", 20, 20, (0, 0), 1.0, (250, 19.2)),
}
HUD_FULL = {
    "LegacyScoreCounter": "osu.Game.Skinning.LegacyScoreCounter",
    "LegacyAccuracyCounter": "osu.Game.Skinning.LegacyAccuracyCounter",
    "LegacySongProgress": "osu.Game.Skinning.LegacySongProgress",
    "LegacyHealthDisplay": "osu.Game.Skinning.LegacyHealthDisplay",
    "ArgonSongProgress": "osu.Game.Screens.Play.HUD.ArgonSongProgress",
    "LegacyPerformancePointsCounter": "osu.Game.Skinning.LegacyPerformancePointsCounter",
    "FlowKeyCounterDisplay": "osu.Game.Screens.Play.HUD.FlowKeyCounterDisplay",
    "LegacyDefaultComboCounter": "osu.Game.Skinning.LegacyDefaultComboCounter",
    "LegacyKeyCounterDisplay": "osu.Game.Skinning.LegacyKeyCounterDisplay",
    "SpectatorList": "osu.Game.Screens.Play.HUD.SpectatorList",
    "DrawableGameplayLeaderboard": "osu.Game.Screens.Play.HUD.DrawableGameplayLeaderboard",
    "LegacyBarHitErrorMeter": "osu.Game.Screens.Play.HUD.HitErrorMeters.LegacyBarHitErrorMeter",
}
DEFAULT_HUD = ["LegacyScoreCounter", "LegacyAccuracyCounter", "LegacyHealthDisplay", "LegacyDefaultComboCounter",
               "LegacyKeyCounterDisplay", "LegacyBarHitErrorMeter"]


def short_type(comp: dict) -> str:
    return str(comp.get("Type", "")).split(",")[0].rsplit(".", 1)[-1]


def anchor_fracs(a: int):
    """lazer Anchor flags: x = 8 left / 16 centre / 32 right, y = 1 top / 2 centre / 4 bottom."""
    fx = 0.0 if a & 8 else (0.5 if a & 16 else (1.0 if a & 32 else 0.0))
    fy = 0.0 if a & 1 else (0.5 if a & 2 else (1.0 if a & 4 else 0.0))
    return fx, fy


def make_anchor(fx: float, fy: float) -> int:
    return {0.0: 8, 0.5: 16, 1.0: 32}[fx] + {0.0: 1, 0.5: 2, 1.0: 4}[fy]


def new_component(short: str, suffix: str = TYPE_SUFFIX) -> dict:
    _label, _sec, anchor, origin, pos, scale, _size = HUD_TYPES[short]
    return {"Type": HUD_FULL[short] + suffix, "Position": {"x": float(pos[0]), "y": float(pos[1])}, "Rotation": 0.0,
            "Scale": {"x": scale, "y": scale}, "Width": None, "Height": None, "Anchor": anchor, "Origin": origin,
            "UsesFixedAnchor": True, "Settings": {}, "Children": []}


def type_suffix(layout) -> str:
    for comps in ((layout or {}).get("DrawableInfo") or {}).values():
        for c in comps:
            t = str(c.get("Type", ""))
            if "," in t:
                return t[t.index(","):]
    return TYPE_SUFFIX


def default_hud_layout(suffix: str = TYPE_SUFFIX) -> dict:
    info = {"global": [], "osu": []}
    for short in DEFAULT_HUD:
        info[HUD_TYPES[short][1]].append(new_component(short, suffix))
    return {"Version": 1, "DrawableInfo": info}


def comp_size(comp: dict, base) -> tuple:
    """Box size at scale 1 (uses Width/Height from the layout when set; values <= 1 are relative to the screen)."""
    w, h = base
    if comp.get("Width") is not None:
        v = float(comp["Width"])
        w = v * STAGE[0] if v <= 1.0 else v
    if comp.get("Height") is not None:
        v = float(comp["Height"])
        h = v * STAGE[1] if v <= 1.0 else v
    return w, h


def comp_box(comp: dict, size) -> tuple:
    """(left, top, width, height) of a component on the 1366x768 stage, scale applied."""
    w, h = size[0] * comp["Scale"]["x"], size[1] * comp["Scale"]["y"]
    fx, fy = anchor_fracs(int(comp["Anchor"]))
    ox, oy = anchor_fracs(int(comp["Origin"]))
    ax, ay = fx * STAGE[0] + comp["Position"]["x"], fy * STAGE[1] + comp["Position"]["y"]
    return ax - ox * w, ay - oy * h, w, h


def set_anchor_keep(comp: dict, new_anchor: int, size):
    """Change the anchor without moving the component on screen."""
    left, top, w, h = comp_box(comp, size)
    ox, oy = anchor_fracs(int(comp["Origin"]))
    fx, fy = anchor_fracs(new_anchor)
    comp["Anchor"] = new_anchor
    comp["Position"]["x"] = left + ox * w - fx * STAGE[0]
    comp["Position"]["y"] = top + oy * h - fy * STAGE[1]


def set_origin_keep(comp: dict, new_origin: int, size):
    left, top, w, h = comp_box(comp, size)
    fx, fy = anchor_fracs(int(comp["Anchor"]))
    ox, oy = anchor_fracs(new_origin)
    comp["Origin"] = new_origin
    comp["Position"]["x"] = left + ox * w - fx * STAGE[0]
    comp["Position"]["y"] = top + oy * h - fy * STAGE[1]
