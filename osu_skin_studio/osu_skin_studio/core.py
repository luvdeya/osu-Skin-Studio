"""Core (non-GUI) logic for osu! Skin Studio.

Slots, the local library database, .osk import, skin.ini handling,
work-in-progress projects and export. Nothing here touches the network.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import struct
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from competitive import DEFAULT_HIDDEN, HIDE_FILES, default_border, transparent_png

APP_NAME = "osu! Skin Studio"
VERSION = "0.2.0"
IMG_EXT = {".png", ".jpg", ".jpeg"}
SND_EXT = {".wav", ".mp3", ".ogg"}
DEFAULT_COMBOS = [(255, 192, 0), (0, 202, 0), (18, 124, 255), (242, 24, 57)]


def default_stable_skins_dir(local_app_data=None, home=None) -> Path:
    """Return osu! stable's usual per-user skins directory."""
    base = Path(local_app_data) if local_app_data else Path(
        os.environ.get("LOCALAPPDATA", str((Path(home) if home else Path.home()) / "AppData" / "Local")))
    return base / "osu!" / "Skins"


def data_dir() -> Path:
    """Where the app keeps its database, assets and WIP skins (local only)."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA", str(Path.home())))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    d = base / "osu-skin-studio"
    legacy = base / "osu-skin-library"
    if not d.exists() and legacy.is_dir():
        try:
            legacy.rename(d)
        except OSError:
            # Keep using existing data if the legacy directory cannot be moved.
            d = legacy
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------
# Slots: every swappable part of a skin
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Slot:
    key: str
    label: str
    kind: str            # "image" or "sound"
    group: str
    pattern: str         # regex matched against the file stem (without @2x)
    preview: str         # stem used for the thumbnail / preview sound
    primary: str | None  # canonical stem used when importing a custom file


SLOTS = [
    Slot("hitcircle", "Hit Circle", "image", "Hit Objects", r"hitcircle(-\d+)?", "hitcircle", "hitcircle"),
    Slot("hitcircleoverlay", "Hit Circle Overlay", "image", "Hit Objects", r"hitcircleoverlay(-\d+)?", "hitcircleoverlay", "hitcircleoverlay"),
    Slot("approachcircle", "Approach Circle", "image", "Hit Objects", r"approachcircle", "approachcircle", "approachcircle"),
    Slot("followpoint", "Follow Points", "image", "Hit Objects", r"followpoint(-\d+)?", "followpoint-0", None),
    Slot("spinner", "Spinner", "image", "Hit Objects", r"spinner-.+", "spinner-circle", None),
    Slot("cursor", "Cursor", "image", "Cursor", r"cursor(middle)?", "cursor", "cursor"),
    Slot("cursortrail", "Cursor Trail", "image", "Cursor", r"cursortrail", "cursortrail", "cursortrail"),
    Slot("sliderb", "Slider Ball", "image", "Sliders", r"sliderb(\d+|-nd|-spec)?", "sliderb0", "sliderb0"),
    Slot("sliderfollow", "Slider Follow Circle", "image", "Sliders", r"sliderfollowcircle(-\d+)?", "sliderfollowcircle", "sliderfollowcircle"),
    Slot("slidertick", "Slider Ticks", "image", "Sliders", r"sliderscorepoint|sliderpoint(10|30)", "sliderscorepoint", None),
    Slot("reversearrow", "Slider Reverse Arrow", "image", "Sliders", r"reversearrow", "reversearrow", "reversearrow"),
    Slot("results", "Results Screen", "image", "Screens", r"ranking-.+", "ranking-panel", None),
    Slot("hitsounds", "Hitsounds", "sound", "Sounds",
         r"(normal|soft|drum)-(hitnormal|hitwhistle|hitfinish|hitclap|slidertick|sliderslide|sliderwhistle)\d*",
         "normal-hitnormal", None),
    Slot("nightcore", "Nightcore Sounds", "sound", "Sounds", r"nightcore-.+", "nightcore-kick", None),
    Slot("spinnersounds", "Spinner Sounds", "sound", "Sounds", r"spinner(spin|bonus)", "spinnerspin", None),
    Slot("combobreak", "Combo Break", "sound", "Sounds", r"combobreak", "combobreak", "combobreak"),
    Slot("applause", "Applause", "sound", "Sounds", r"applause", "applause", "applause"),
    Slot("welcome", "Welcome", "sound", "Sounds", r"welcome", "welcome", "welcome"),
    Slot("fail", "Fail", "sound", "Sounds", r"failsound", "failsound", "failsound"),
    Slot("pauseretry", "Pause Retry Click", "sound", "Sounds", r"pause-retry-click", "pause-retry-click", "pause-retry-click"),
    Slot("hitnumbers", "Hit Circle Numbers", "image", "HUD", r"default-\d", "default-1", None),
    Slot("scorenumbers", "Score & Combo Numbers", "image", "HUD", r"score-(\d|comma|dot|percent|x)", "score-1", None),
    Slot("combonumbers", "Combo Numbers (if separate)", "image", "HUD", r"combo-(\d|x)", "combo-1", None),
    Slot("hitresults", "Hit Results (300/100/50/miss)", "image", "HUD", r"hit(0|50|100|300)(k|g)?(-\d+)?", "hit300-0", None),
    Slot("healthbar", "Health Bar", "image", "HUD", r"scorebar-(bg|colour(-\d+)?|marker|ki|kidanger|kidanger2)", "scorebar-bg", None),
]
SLOT_BY_KEY = {s.key: s for s in SLOTS}
SOUND_KEYS = [s.key for s in SLOTS if s.kind == "sound"]
HITSOUND_PREVIEW = ("hitnormal",)      # later: ("hitnormal", "hitclap", "hitfinish", "hitwhistle")
CURSOR_KEYS = ("cursor", "cursortrail")


def slot_for(filename: str) -> Slot | None:
    p = Path(filename)
    ext, stem = p.suffix.lower(), p.stem.lower()
    if ext in IMG_EXT:
        kind, base = "image", (stem[:-3] if stem.endswith("@2x") else stem)
    elif ext in SND_EXT:
        kind, base = "sound", stem
    else:
        return None
    for s in SLOTS:
        if s.kind == kind and re.fullmatch(s.pattern, base):
            return s
    return None


def group_files(folder: Path) -> dict[str, dict[str, Path]]:
    groups: dict[str, dict[str, Path]] = {}
    for f in sorted(Path(folder).iterdir()):
        if f.is_file():
            s = slot_for(f.name)
            if s:
                groups.setdefault(s.key, {})[f.name.lower()] = f
    return groups


def files_hash(files: dict) -> str:
    h = hashlib.sha1()
    for name in sorted(files):
        h.update(name.encode("utf-8"))
        with Path(files[name]).open("rb") as source:
            while chunk := source.read(1024 * 1024):
                h.update(chunk)
    return h.hexdigest()


def safe_name(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "").strip(" .")


def untitled_name() -> str:
    return "Untitled " + datetime.now().strftime("%Y-%m-%d %H-%M-%S")


def png_size(path):
    try:
        with open(path, "rb") as f:
            d = f.read(24)
        if d[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", d[16:24])
    except OSError:
        pass
    return None


def _visible(path) -> bool:
    sz = png_size(path)
    return sz is None or (sz[0] > 2 and sz[1] > 2)


@dataclass
class Bundle:
    """One slot's worth of files (e.g. hitcircle.png + hitcircle@2x.png)."""
    slot: str
    name: str
    files: dict            # filename -> Path
    asset_id: int | None = None
    source: str = ""
    meta: dict = field(default_factory=dict)   # e.g. {"overlap": 6} number spacing that belongs to this digit set

    def preview_file(self) -> Path | None:
        """Best file to show: the slot's preview image (HD first), skipping blank 1x1 placeholder images."""
        slot = SLOT_BY_KEY[self.slot]
        cands = []
        for n in sorted(self.files):
            stem = Path(n).stem.lower()
            hd = stem.endswith("@2x")
            base = stem[:-3] if hd else stem
            cands.append((0 if base == slot.preview else 1, 0 if hd else 1, n))
        cands.sort()
        for _a, _b, n in cands:
            if _visible(self.files[n]):
                return Path(self.files[n])
        return Path(self.files[cands[0][2]]) if cands else None

    def preview_sequence(self) -> list:
        """Files to play for a preview. For hitsound sets that is HITSOUND_PREVIEW (for now just the normal hit)."""
        if self.slot == "hitsounds":
            for sample in ("normal", "soft", "drum"):
                seq = []
                for kind in HITSOUND_PREVIEW:
                    n = next((n for n in sorted(self.files) if Path(n).stem.lower() == f"{sample}-{kind}"), None)
                    if n:
                        seq.append(Path(self.files[n]))
                if seq:
                    return seq
        f = self.preview_file()
        return [f] if f else []


def make_custom_bundle(slot_key: str, paths, tmp_dir: Path) -> Bundle | None:
    """Turn user-chosen files into a bundle, renaming to the skin file names."""
    slot = SLOT_BY_KEY[slot_key]
    exts = IMG_EXT if slot.kind == "image" else SND_EXT
    dest = Path(tempfile.mkdtemp(dir=tmp_dir))
    files, first = {}, None
    for p in map(Path, paths):
        ext, stem = p.suffix.lower(), p.stem.lower()
        if ext not in exts:
            continue
        hd = stem.endswith("@2x")
        base = stem[:-3] if hd else stem
        if slot.primary:
            n = slot.primary + ("@2x" if hd and slot.kind == "image" else "") + ext
        else:
            if not re.fullmatch(slot.pattern, base):
                continue
            n = p.name.lower()
        shutil.copy2(p, dest / n)
        files[n] = dest / n
        first = first or p.stem.replace("@2x", "")
    if not files:
        return None
    return Bundle(slot_key, first or "Custom", files, None, "Custom")


# --------------------------------------------------------------------------
# skin.ini helpers
# --------------------------------------------------------------------------
def read_text(path) -> str:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1", "replace")


def parse_ini(text: str) -> dict:
    data, sec = {}, None
    for raw in text.splitlines():
        line = re.sub(r"(?<!:)//.*$", "", raw).strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1].strip().lower()
            data.setdefault(sec, {})
            continue
        if sec is None or ":" not in line:
            continue
        k, v = line.split(":", 1)
        data[sec][k.strip().lower()] = v.strip()
    return data


def parse_rgb(s):
    try:
        p = [int(float(x)) for x in str(s).split(",")[:3]]
    except (ValueError, OverflowError):
        return None
    return tuple(max(0, min(255, v)) for v in p) if len(p) == 3 else None


NUM_SUFFIXES = [str(d) for d in range(10)] + ["comma", "dot", "percent", "x"]


def ci_path(folder: Path, rel: str):
    """Case-insensitive lookup of a relative path (handles 'num\\berlin' style prefixes)."""
    cur = Path(folder)
    for part in [p for p in rel.replace("\\", "/").split("/") if p]:
        if not cur.is_dir():
            return None
        nxt = next((c for c in cur.iterdir() if c.name.lower() == part.lower()), None)
        if nxt is None:
            return None
        cur = nxt
    return cur if cur.is_file() else None


def prefixed_set(folder: Path, prefix: str, norm: str, suffixes) -> dict:
    """Find <prefix>-<suffix>[@2x].png (prefix may include a sub folder) and rename to <norm>-... names."""
    pre = (prefix or "").replace("\\", "/").strip().strip("/")
    out = {}
    for suf in suffixes:
        for hd in ("", "@2x"):
            f = ci_path(folder, f"{pre}-{suf}{hd}.png")
            if f:
                out[f"{norm}-{suf}{hd}.png"] = f
    return out


def find_skin_root(ex: Path) -> Path:
    def has_ini(d):
        return any(f.is_file() and f.name.lower() == "skin.ini" for f in d.iterdir())
    if has_ini(ex):
        return ex
    subs = [d for d in ex.iterdir() if d.is_dir()]
    for d in subs:
        if has_ini(d):
            return d
    if len(subs) == 1 and not any(f.is_file() for f in ex.iterdir()):
        return subs[0]
    return ex


def find_skin_folders(folder: Path) -> list[Path]:
    """Find skin roots under a selected folder, including the folder itself when it has a skin.ini."""
    root = Path(folder)
    if not root.is_dir():
        return []
    found = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not (Path(current) / d).is_symlink())
        if any(name.casefold() == "skin.ini" for name in files):
            found.append(Path(current))
    return sorted(found, key=lambda path: (path.name.casefold(), str(path).casefold()))


MAX_ARCHIVE_UNPACKED_BYTES = 1024 * 1024 * 1024


def safe_extract_zip(archive: zipfile.ZipFile, destination: Path,
                     max_bytes: int = MAX_ARCHIVE_UNPACKED_BYTES) -> None:
    """Extract an archive beneath destination, rejecting traversal, links, and oversized payloads."""
    root = Path(destination).resolve()
    total = 0
    for info in archive.infolist():
        name = getattr(info, "orig_filename", info.filename)
        normalized = name.replace("\\", "/")
        parts = normalized.split("/")
        if (not normalized or "\x00" in normalized or normalized.startswith("/")
                or any(part == ".." or ":" in part for part in parts)):
            raise ValueError(f"Unsafe path in archive: {name!r}")
        parts = [part for part in parts if part not in ("", ".")]
        if not parts:
            continue
        target = root.joinpath(*parts)
        resolved = target.resolve()
        if resolved != root and root not in resolved.parents:
            raise ValueError(f"Unsafe path in archive: {name!r}")
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise ValueError(f"Symbolic links are not allowed in archives: {name!r}")
        if info.file_size > max_bytes - total:
            raise ValueError(f"Archive exceeds the {max_bytes}-byte extraction limit")
        if info.is_dir() or normalized.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as source, target.open("wb") as output:
            while chunk := source.read(1024 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    target.unlink(missing_ok=True)
                    raise ValueError(f"Archive exceeds the {max_bytes}-byte extraction limit")
                output.write(chunk)


# --------------------------------------------------------------------------
# Library (SQLite index + asset files, all inside the app's data folder)
# --------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS skins(id INTEGER PRIMARY KEY, name TEXT, author TEXT, combos TEXT, slider TEXT, imported TEXT);
CREATE TABLE IF NOT EXISTS assets(id INTEGER PRIMARY KEY, slot TEXT, name TEXT, source TEXT, hash TEXT,
                                  folder TEXT, files TEXT, partner_id INTEGER, created TEXT);
CREATE TABLE IF NOT EXISTS skin_assets(skin_id INTEGER, asset_id INTEGER, PRIMARY KEY(skin_id, asset_id));
"""


def groups_for(folder: Path, ini: dict) -> dict:
    """The swappable parts found in a skin folder (follows HitCirclePrefix / ScorePrefix / ComboPrefix)."""
    groups = group_files(folder)
    fonts = ini.get("fonts", {})
    hc_pre, sc_pre = fonts.get("hitcircleprefix", "default"), fonts.get("scoreprefix", "score")
    cb_pre = fonts.get("comboprefix", "score")
    groups.pop("combonumbers", None)           # only used when ComboPrefix points to its own set
    for key, pre, norm, sufs in (("hitnumbers", hc_pre, "default", NUM_SUFFIXES[:10]),
                                 ("scorenumbers", sc_pre, "score", NUM_SUFFIXES)):
        found = prefixed_set(folder, pre, norm, sufs)
        if found:
            groups[key] = found
    if cb_pre.replace("\\", "/").lower() != sc_pre.replace("\\", "/").lower():
        found = prefixed_set(folder, cb_pre, "combo", NUM_SUFFIXES[:10] + ["x"])
        if found:
            groups["combonumbers"] = found
    return groups


def part_meta(ini: dict) -> dict:
    """Extra info stored with some parts: number spacing, and the follow point animation framerate."""
    gen, fonts = ini.get("general", {}), ini.get("fonts", {})

    def _i(d, k):
        try:
            return int(float(d.get(k, 0)))
        except (TypeError, ValueError, OverflowError):
            return 0
    fps = _i(gen, "animationframerate")
    return {"followpoint": ({"fps": fps} if fps > 0 else {}),
            "hitnumbers": {"overlap": _i(fonts, "hitcircleoverlap")},
            "scorenumbers": {"overlap": _i(fonts, "scoreoverlap"), "combo_overlap": _i(fonts, "combooverlap")},
            "combonumbers": {"overlap": _i(fonts, "combooverlap")}}


class Library:
    def __init__(self, root: Path | None = None, *, clear_tmp=True, rescan=True):
        self.root = Path(root) if root else data_dir()
        self.assets_dir = self.root / "assets"
        self.wip_dir = self.root / "WIP"
        self.tmp_dir = self.root / "tmp"
        if clear_tmp:
            shutil.rmtree(self.tmp_dir, ignore_errors=True)
        for d in (self.assets_dir, self.wip_dir, self.tmp_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.root / "library.db"))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if "meta" not in [r[1] for r in self.db.execute("PRAGMA table_info(assets)")]:
            self.db.execute("ALTER TABLE assets ADD COLUMN meta TEXT")
        self.db.commit()
        if rescan:
            self.rescan()

    def rescan(self):
        """Picks up parts that newer versions know about (e.g. spinners) from the full copy stored for each skin."""
        for s in self.skins():
            folder = self.skin_folder(s["id"])
            if not folder:
                continue
            have = set(self.skin_slots(s["id"]))
            ini_file = next((f for f in folder.iterdir() if f.is_file() and f.name.lower() == "skin.ini"), None)
            ini = parse_ini(read_text(ini_file)) if ini_file else {}
            meta = part_meta(ini)
            for key, files in groups_for(folder, ini).items():
                if key not in have:
                    self.add_bundle(key, s["name"], files, source=s["name"], skin_id=s["id"], meta=meta.get(key))

    def mkdtemp(self) -> Path:
        return Path(tempfile.mkdtemp(dir=self.tmp_dir))

    # ---- skins
    def skins(self):
        return self.db.execute("SELECT * FROM skins ORDER BY lower(name), id").fetchall()

    def skin(self, sid):
        return self.db.execute("SELECT * FROM skins WHERE id=?", (sid,)).fetchone()

    @staticmethod
    def skin_combos(row):
        return [tuple(c) for c in json.loads(row["combos"] or "[]")]

    @staticmethod
    def skin_slider(row):
        d = json.loads(row["slider"] or "{}")
        return {k: (tuple(d[k]) if d.get(k) else None) for k in ("border", "track", "ball")}

    @staticmethod
    def skin_ini(row):
        return json.loads(row["slider"] or "{}").get("ini") or ""

    @staticmethod
    def skin_fps(row):
        return json.loads(row["slider"] or "{}").get("fps")

    @staticmethod
    def skin_hud(row):
        return json.loads(row["slider"] or "{}").get("hud")

    @staticmethod
    def skin_fonts(row):
        d = json.loads(row["slider"] or "{}").get("fonts", {})
        return {k: int(d.get(k, 0)) for k in ("hitcircle_overlap", "score_overlap", "combo_overlap")}

    def skin_slots(self, sid):
        rows = self.db.execute("SELECT DISTINCT a.slot FROM assets a JOIN skin_assets s ON s.asset_id=a.id "
                               "WHERE s.skin_id=?", (sid,)).fetchall()
        return [r["slot"] for r in rows]

    def skin_bundle(self, sid, slot):
        r = self.db.execute("SELECT a.id FROM assets a JOIN skin_assets s ON s.asset_id=a.id "
                            "WHERE s.skin_id=? AND a.slot=? LIMIT 1", (sid, slot)).fetchone()
        return self.bundle(r["id"]) if r else None

    def skin_folder(self, sid):
        p = self.root / "skins" / str(sid)
        return p if p.is_dir() else None

    def remove_skin(self, sid):
        shutil.rmtree(self.root / "skins" / str(sid), ignore_errors=True)
        ids = [r[0] for r in self.db.execute("SELECT asset_id FROM skin_assets WHERE skin_id=?", (sid,))]
        self.db.execute("DELETE FROM skin_assets WHERE skin_id=?", (sid,))
        self.db.execute("DELETE FROM skins WHERE id=?", (sid,))
        for a in ids:
            if not self.db.execute("SELECT 1 FROM skin_assets WHERE asset_id=?", (a,)).fetchone():
                self.delete_asset(a, commit=False)
        self.db.commit()

    def clear_library(self):
        """Delete imported skins and library assets while preserving saved WIP projects and settings."""
        self.db.execute("DELETE FROM skin_assets")
        self.db.execute("DELETE FROM skins")
        self.db.execute("DELETE FROM assets")
        self.db.commit()
        shutil.rmtree(self.root / "skins", ignore_errors=True)
        shutil.rmtree(self.assets_dir, ignore_errors=True)
        (self.root / "skins").mkdir(parents=True, exist_ok=True)
        self.assets_dir.mkdir(parents=True, exist_ok=True)

    # ---- assets
    def standalone_cursors(self):
        """Cursors that don't belong to an imported skin (custom, recolored or hand-added)."""
        return self.db.execute("SELECT * FROM assets WHERE slot='cursor' AND id NOT IN "
                               "(SELECT asset_id FROM skin_assets) ORDER BY lower(name), id").fetchall()

    def assets(self, slot):
        return self.db.execute("SELECT * FROM assets WHERE slot=? ORDER BY lower(name), id", (slot,)).fetchall()

    def bundle(self, aid) -> Bundle | None:
        r = self.db.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()
        if not r:
            return None
        folder = self.root / r["folder"]
        files = {n: folder / n for n in json.loads(r["files"])}
        return Bundle(r["slot"], r["name"], files, r["id"], r["source"] or "", json.loads(r["meta"] or "{}"))

    def partner_bundle(self, aid) -> Bundle | None:
        r = self.db.execute("SELECT partner_id FROM assets WHERE id=?", (aid,)).fetchone()
        return self.bundle(r[0]) if r and r[0] else None

    def find_by_hash(self, slot, h):
        return self.db.execute("SELECT * FROM assets WHERE slot=? AND hash=?", (slot, h)).fetchone()

    def add_bundle(self, slot, name, files, source="", skin_id=None, meta=None) -> int:
        h = files_hash(files)
        row = self.find_by_hash(slot, h)
        if row:
            aid = row["id"]
            if meta and not (row["meta"] or "").strip("{}"):
                self.db.execute("UPDATE assets SET meta=? WHERE id=?", (json.dumps(meta), aid))
        else:
            now = datetime.now().isoformat(timespec="seconds")
            rel = None
            cur = self.db.execute(
                "INSERT INTO assets(slot,name,source,hash,folder,files,created,meta) VALUES (?,?,?,?,?,?,?,?)",
                (slot, name, source, h, "", json.dumps(sorted(files)), now, json.dumps(meta or {})))
            aid = cur.lastrowid
            rel = f"assets/{slot}/{aid}"
            folder = self.root / rel
            folder.mkdir(parents=True, exist_ok=True)
            for n, p in files.items():
                shutil.copy2(p, folder / n)
            self.db.execute("UPDATE assets SET folder=? WHERE id=?", (rel, aid))
        if skin_id:
            self.db.execute("INSERT OR IGNORE INTO skin_assets VALUES (?,?)", (skin_id, aid))
        self.db.commit()
        return aid

    def set_partner(self, a, b, only_if_empty=False):
        for x, y in ((a, b), (b, a)):
            q = "UPDATE assets SET partner_id=? WHERE id=?"
            if only_if_empty:
                q += " AND partner_id IS NULL"
            self.db.execute(q, (y, x))
        self.db.commit()

    def delete_asset(self, aid, commit=True):
        r = self.db.execute("SELECT folder FROM assets WHERE id=?", (aid,)).fetchone()
        if r and r["folder"]:
            shutil.rmtree(self.root / r["folder"], ignore_errors=True)
        self.db.execute("DELETE FROM assets WHERE id=?", (aid,))
        self.db.execute("UPDATE assets SET partner_id=NULL WHERE partner_id=?", (aid,))
        self.db.execute("DELETE FROM skin_assets WHERE asset_id=?", (aid,))
        if commit:
            self.db.commit()

    # ---- import
    def import_osk(self, path) -> int:
        path = Path(path)
        ex = self.mkdtemp()
        try:
            with zipfile.ZipFile(path) as z:
                safe_extract_zip(z, ex)
            return self.import_folder(find_skin_root(ex), path.stem)
        finally:
            shutil.rmtree(ex, ignore_errors=True)

    def import_folder(self, folder: Path, fallback_name: str) -> int:
        ini_file = next((f for f in folder.iterdir() if f.is_file() and f.name.lower() == "skin.ini"), None)
        raw_ini = read_text(ini_file) if ini_file else ""
        ini = parse_ini(raw_ini) if ini_file else {}
        gen, col = ini.get("general", {}), ini.get("colours", ini.get("colors", {}))
        name = gen.get("name") or fallback_name
        author = gen.get("author", "")
        combos = [parse_rgb(col[f"combo{i}"]) for i in range(1, 9) if parse_rgb(col.get(f"combo{i}"))]
        fsec = ini.get("fonts", {})

        def _int(k):
            try:
                return int(float(fsec.get(k, 0)))
            except (TypeError, ValueError, OverflowError):
                return 0
        hud = None
        hud_file = next((f for f in folder.iterdir() if f.is_file() and f.name.lower() == "mainhudcomponents.json"), None)
        if hud_file:
            try:
                hud = json.loads(read_text(hud_file))
            except ValueError:
                hud = None
        try:
            fps0 = int(float(gen.get("animationframerate", 0)))
        except (TypeError, ValueError, OverflowError):
            fps0 = 0
        slider = {"hud": hud, "ini": raw_ini, "fps": fps0 if fps0 > 0 else None, "fonts": {"hitcircle_overlap": _int("hitcircleoverlap"), "score_overlap": _int("scoreoverlap"),
                            "combo_overlap": _int("combooverlap")},
                  "border": parse_rgb(col.get("sliderborder")),
                  "track": parse_rgb(col.get("slidertrackoverride")),
                  "ball": parse_rgb(col.get("sliderball"))}
        cur = self.db.execute("INSERT INTO skins(name,author,combos,slider,imported) VALUES (?,?,?,?,?)",
                              (name, author, json.dumps(combos), json.dumps(slider),
                               datetime.now().isoformat(timespec="seconds")))
        sid = cur.lastrowid
        self.db.commit()
        shutil.copytree(folder, self.root / "skins" / str(sid), dirs_exist_ok=True)   # complete copy (base skin use)
        groups = groups_for(folder, ini)
        ids = {}
        meta_for = part_meta(ini)
        for key, files in groups.items():
            ids[key] = self.add_bundle(key, name, files, source=name, skin_id=sid, meta=meta_for.get(key))
        if "cursor" in ids and "cursortrail" in ids:
            self.set_partner(ids["cursor"], ids["cursortrail"], only_if_empty=True)
        return sid


# --------------------------------------------------------------------------
# Project = the skin being built
# --------------------------------------------------------------------------
def _fmt_val(v) -> str:
    return ",".join(str(int(x)) for x in v) if isinstance(v, (tuple, list)) else str(v)


def _section_range(lines, sec):
    start = None
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            if start is not None:
                return start, i
            if s[1:-1].strip().lower() == sec:
                start = i
    return (start, len(lines)) if start is not None else None


def patch_ini(text: str, updates: dict) -> str:
    """Sets / replaces / removes `Key: value` lines (value None = remove) and keeps everything else as written."""
    lines = text.replace("\r\n", "\n").split("\n")
    for (sec, key), val in updates.items():
        rng = _section_range(lines, sec.lower())
        if rng is None:
            if val is None:
                continue
            while lines and lines[-1].strip() == "":
                lines.pop()
            lines += ["", f"[{sec}]", f"{key}: {_fmt_val(val)}"]
            continue
        s, e = rng
        pat = re.compile(r"\s*" + re.escape(key) + r"\s*:", re.I)
        idx = next((i for i in range(s + 1, e) if pat.match(lines[i])), None)
        if idx is not None:
            if val is None:
                del lines[idx]
            else:
                lines[idx] = f"{key}: {_fmt_val(val)}"
        elif val is not None:
            ins = e
            while ins > s + 1 and lines[ins - 1].strip() == "":
                ins -= 1
            lines.insert(ins, f"{key}: {_fmt_val(val)}")
    return "\n".join(lines)


def _to_int(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return default


def fields_from_ini(text: str) -> dict:
    """The values the app understands, read from a (possibly hand edited) skin.ini."""
    ini = parse_ini(text)
    gen, col, fonts = ini.get("general", {}), ini.get("colours", ini.get("colors", {})), ini.get("fonts", {})
    fps = _to_int(gen.get("animationframerate"), 0)
    return {"name": gen.get("name", ""), "author": gen.get("author", ""),
            "combos": [parse_rgb(col[f"combo{i}"]) for i in range(1, 9) if parse_rgb(col.get(f"combo{i}"))],
            "slider_border": parse_rgb(col.get("sliderborder")), "slider_track": parse_rgb(col.get("slidertrackoverride")),
            "slider_ball": parse_rgb(col.get("sliderball")),
            "hitcircle_overlap": _to_int(fonts.get("hitcircleoverlap")), "score_overlap": _to_int(fonts.get("scoreoverlap")),
            "combo_overlap": _to_int(fonts.get("combooverlap")), "animation_fps": fps if fps > 0 else None}


def apply_fields(text: str, pr) -> str:
    """Pushes the app's current values into hand-edited skin.ini text without touching other lines."""
    u = {("General", "Name"): pr.name or "Untitled", ("General", "Author"): pr.author,
         ("General", "AnimationFramerate"): pr.animation_fps or None}
    for i in range(1, 9):
        u[("Colours", f"Combo{i}")] = tuple(pr.combos[i - 1]) if i <= len(pr.combos) else None
    u[("Colours", "SliderBorder")] = pr.slider_border
    u[("Colours", "SliderTrackOverride")] = pr.slider_track
    u[("Colours", "SliderBall")] = pr.slider_ball
    u[("Fonts", "HitCircleOverlap")] = pr.hitcircle_overlap or None
    u[("Fonts", "ScoreOverlap")] = pr.score_overlap or None
    u[("Fonts", "ComboOverlap")] = pr.combo_overlap or None
    if "combonumbers" in pr.slots:
        u[("Fonts", "ComboPrefix")] = "combo"
    return patch_ini(text, u)


class Project:
    def __init__(self):
        self.name = ""
        self.author = ""
        self.combos: list = []
        self.slider_border = None
        self.slider_track = (33, 33, 33)
        self.slider_ball = None
        self.hitcircle_overlap = 0
        self.score_overlap = 0
        self.combo_overlap = 0
        self.hidden: set = set(DEFAULT_HIDDEN)
        self.border: dict = default_border()
        self.hud_layout: dict | None = None
        self.animation_fps: int | None = None      # AnimationFramerate written to skin.ini when set
        self.ini_override: str | None = None       # hand-edited skin.ini text (None = generated from the fields)
        self.base_dir = None                       # library copy of the skin this build started from (all its other files)
        self.base_slots: set = set()               # which swappable parts that base skin supplied
        self.slots: dict[str, Bundle] = {}

    def ini_text(self) -> str:
        L = ["[General]", f"Name: {self.name or 'Untitled'}", f"Author: {self.author}", "Version: latest",
             "CursorRotate: 0", "CursorExpand: 0"]
        if self.animation_fps:
            L.append(f"AnimationFramerate: {int(self.animation_fps)}")
        L += ["", "[Colours]"]
        for i, c in enumerate(self.combos[:8], 1):
            L.append(f"Combo{i}: {c[0]},{c[1]},{c[2]}")
        for key, val in (("SliderBorder", self.slider_border), ("SliderTrackOverride", self.slider_track),
                         ("SliderBall", self.slider_ball)):
            if val:
                L.append(f"{key}: {val[0]},{val[1]},{val[2]}")
        fonts = [(k, v) for k, v in (("HitCircleOverlap", self.hitcircle_overlap), ("ScoreOverlap", self.score_overlap),
                                     ("ComboOverlap", self.combo_overlap)) if v]
        if "combonumbers" in self.slots:
            fonts.append(("ComboPrefix", "combo"))
        if fonts:
            L += ["", "[Fonts]"] + [f"{k}: {v}" for k, v in fonts]
        return "\r\n".join(L) + "\r\n"

    def ini_final(self) -> str:
        text = self.ini_text() if self.ini_override is None else apply_fields(self.ini_override, self)
        return text.replace("\r\n", "\n").replace("\n", "\r\n")

    def _copy_base(self, dest: Path):
        """Everything from the base skin that isn't one of the swappable parts (spinner, menu, ranking-extras,
        lazer json files, ...). The parts themselves come from self.slots so swaps and cleared slots are respected."""
        base = Path(self.base_dir)
        managed = self.base_slots | set(self.slots)       # parts we write ourselves (so swaps / cleared slots are respected)
        skip = {"skin.ini", "mainhudcomponents.json", "project.json"}
        for f in base.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(base)
            sl = slot_for(f.name) if len(rel.parts) == 1 else None
            if len(rel.parts) == 1 and (f.name.lower() in skip or (sl and sl.key in managed)):
                continue
            target = Path(dest) / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)

    def write_skin(self, dest: Path):
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        if self.base_dir and Path(self.base_dir).is_dir():
            self._copy_base(dest)
        for b in self.slots.values():
            for n, p in b.files.items():
                if Path(p).exists():
                    shutil.copy2(p, dest / n)
        for key in self.hidden:                      # transparent images hide unwanted elements
            for name in HIDE_FILES.get(key, []):
                for old in (name, name.replace(".png", "@2x.png")):
                    (dest / old).unlink(missing_ok=True)
                (dest / name).write_bytes(transparent_png())
        if self.border.get("enabled"):               # playfield border = full-screen scorebar-bg overlay
            from border import render_border
            for old in ("scorebar-bg.png", "scorebar-bg@2x.png"):
                (dest / old).unlink(missing_ok=True)
            render_border(self.border).save(str(dest / "scorebar-bg.png"), "PNG")
        if self.hud_layout:
            (dest / "MainHUDComponents.json").write_text(json.dumps(self.hud_layout, indent=2), encoding="utf-8")
        (dest / "skin.ini").write_bytes(self.ini_final().encode("utf-8"))

    def export_osk(self, out: Path):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "skin"
            self.write_skin(d)
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(d.rglob("*")):                       # include sub folders (e.g. hitsound/)
                    if f.is_file():
                        z.write(f, f.relative_to(d).as_posix())

    # ---- WIP
    def meta(self) -> dict:
        return {"name": self.name, "author": self.author, "combos": [list(c) for c in self.combos],
                "slider_border": self.slider_border, "slider_track": self.slider_track,
                "slider_ball": self.slider_ball, "hitcircle_overlap": self.hitcircle_overlap,
                "score_overlap": self.score_overlap, "combo_overlap": self.combo_overlap,
                "hidden": sorted(self.hidden), "border": self.border, "hud_layout": self.hud_layout,
                "animation_fps": self.animation_fps, "ini_override": self.ini_override,
                "base_dir": str(self.base_dir) if self.base_dir else None, "base_slots": sorted(self.base_slots),
                "slots": {k: {"name": b.name, "source": b.source, "files": sorted(b.files)}
                          for k, b in self.slots.items()}}

    def _repoint(self, folder: Path):
        for b in self.slots.values():
            b.files = {n: Path(folder) / n for n in b.files}

    def save_wip(self, wip_root: Path, name: str | None, zipped: bool, tmp_root: Path) -> Path:
        name = safe_name(name or "") or untitled_name()
        stage = Path(tempfile.mkdtemp(dir=tmp_root)) / name
        self.write_skin(stage)
        (stage / "project.json").write_text(json.dumps(self.meta(), indent=1), encoding="utf-8")
        if zipped:
            out = Path(wip_root) / f"{name}.zip"
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(stage.rglob("*")):
                    if f.is_file():
                        z.write(f, f.relative_to(stage).as_posix())
            self._repoint(stage)
        else:
            out = Path(wip_root) / name
            if out.exists():
                shutil.rmtree(out)
            shutil.copytree(stage, out)
            self._repoint(out)
        return out

    @classmethod
    def load_wip(cls, path, tmp_root: Path, allowed_base_root: Path | None = None) -> "Project":
        path = Path(path)
        extracted = path.suffix.lower() == ".zip"
        if extracted:
            folder = Path(tempfile.mkdtemp(dir=tmp_root))
            try:
                with zipfile.ZipFile(path) as z:
                    safe_extract_zip(z, folder)
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise
        else:
            folder = path
        try:
            return cls._load_wip_folder(folder, allowed_base_root)
        except Exception:
            if extracted:
                shutil.rmtree(folder, ignore_errors=True)
            raise

    @classmethod
    def _load_wip_folder(cls, folder: Path, allowed_base_root: Path | None) -> "Project":
        meta_path = Path(folder) / "project.json"
        if meta_path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("WIP project metadata is unexpectedly large")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("Invalid WIP project metadata")
        p = cls()
        p.name, p.author = meta.get("name", ""), meta.get("author", "")
        p.combos = [tuple(c) for c in meta.get("combos", [])]
        for attr in ("slider_border", "slider_track", "slider_ball"):
            v = meta.get(attr)
            setattr(p, attr, tuple(v) if v else None)
        for attr in ("hitcircle_overlap", "score_overlap", "combo_overlap"):
            setattr(p, attr, int(meta.get(attr, 0) or 0))
        if "hidden" in meta:
            p.hidden = set(meta["hidden"])
        p.border = {**default_border(), **(meta.get("border") or {})}
        p.hud_layout = meta.get("hud_layout")
        p.animation_fps = meta.get("animation_fps")
        p.ini_override = meta.get("ini_override")
        base_root = Path(allowed_base_root).resolve() if allowed_base_root else None
        bd = meta.get("base_dir")
        if base_root and isinstance(bd, str):
            base_dir = Path(bd).resolve()
            if base_dir != base_root and base_root in base_dir.parents and base_dir.is_dir():
                p.base_dir = base_dir
        p.base_slots = {key for key in meta.get("base_slots", []) if key in SLOT_BY_KEY}
        root = Path(folder).resolve()
        slots = meta.get("slots", {})
        if isinstance(slots, dict):
            for key, info in slots.items():
                if key not in SLOT_BY_KEY or not isinstance(info, dict):
                    continue
                files = {}
                names = info.get("files", [])
                if not isinstance(names, list):
                    continue
                for name in names:
                    if (not isinstance(name, str) or not name or name in (".", "..")
                            or any(char in name for char in ("/", "\\", ":"))):
                        continue
                    slot = slot_for(name)
                    candidate = root / name
                    if not slot or slot.key != key or not candidate.is_file():
                        continue
                    resolved = candidate.resolve()
                    if resolved.parent == root:
                        files[name] = candidate
                if files:
                    p.slots[key] = Bundle(key, info.get("name", ""), files, None, info.get("source", ""))
        return p


def list_wips(root: Path):
    items = [p for p in Path(root).iterdir()
             if (p.is_dir() and (p / "project.json").exists()) or (p.is_file() and p.suffix.lower() == ".zip")]
    return sorted(items, key=lambda p: p.stat().st_mtime, reverse=True)


class Settings:
    def __init__(self, path: Path):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        try:
            self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        except OSError:
            pass
