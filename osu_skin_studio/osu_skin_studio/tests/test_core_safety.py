"""Regression tests for archive safety and core import/export behavior."""
from __future__ import annotations

import hashlib
import io
import os
import json
import stat
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path

from core import (
    Bundle,
    Library,
    Project,
    data_dir,
    default_stable_skins_dir,
    files_hash,
    find_skin_folders,
    safe_extract_zip,
)


def zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return stream.getvalue()


class SafeExtractTests(unittest.TestCase):
    def test_extracts_valid_nested_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            destination = root / "extract"
            destination.mkdir()
            with zipfile.ZipFile(io.BytesIO(zip_bytes([("skin/skin.ini", b"[General]\n")]))) as archive:
                safe_extract_zip(archive, destination)
            self.assertEqual((destination / "skin" / "skin.ini").read_bytes(), b"[General]\n")

    def test_rejects_traversal_and_absolute_paths(self):
        for name in ("../escape.txt", r"..\escape.txt", "/absolute.txt", "C:/drive.txt"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                destination = root / "extract"
                destination.mkdir()
                with zipfile.ZipFile(io.BytesIO(zip_bytes([(name, b"escape")]))) as archive:
                    with self.assertRaises(ValueError):
                        safe_extract_zip(archive, destination)
                self.assertFalse((root / "escape.txt").exists())
                self.assertEqual(list(destination.iterdir()), [])

    def test_rejects_symbolic_links(self):
        with tempfile.TemporaryDirectory() as td:
            destination = Path(td) / "extract"
            destination.mkdir()
            stream = io.BytesIO()
            info = zipfile.ZipInfo("link")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr(info, "target")
            with zipfile.ZipFile(io.BytesIO(stream.getvalue())) as archive:
                with self.assertRaises(ValueError):
                    safe_extract_zip(archive, destination)
            self.assertEqual(list(destination.iterdir()), [])

    def test_enforces_unpacked_size_limit(self):
        with tempfile.TemporaryDirectory() as td:
            destination = Path(td) / "extract"
            destination.mkdir()
            with zipfile.ZipFile(io.BytesIO(zip_bytes([("large.bin", b"12345")]))) as archive:
                with self.assertRaises(ValueError):
                    safe_extract_zip(archive, destination, max_bytes=4)
            self.assertFalse((destination / "large.bin").exists())


class CoreImportTests(unittest.TestCase):
    def test_default_stable_skins_path_uses_local_app_data(self):
        local = Path(r"C:\\Users\\Example\\AppData\\Local")
        self.assertEqual(default_stable_skins_dir(local), local / "osu!" / "Skins")

    def test_data_dir_migrates_legacy_studio_data(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "osu-skin-library"
            legacy.mkdir()
            marker = legacy / "library.db"
            marker.write_bytes(b"existing user data")
            with patch.dict(os.environ, {"APPDATA": td}), patch("core.sys.platform", "win32"):
                current = data_dir()
            self.assertEqual(current, root / "osu-skin-studio")
            self.assertEqual((current / "library.db").read_bytes(), b"existing user data")
            self.assertFalse(legacy.exists())

    def test_clear_library_keeps_wips_and_settings(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source"
            source.mkdir()
            (source / "skin.ini").write_text("[General]\nName: Skin\n", encoding="utf-8")
            (source / "cursor.png").write_bytes(b"skin cursor")
            standalone = root / "custom-cursor.png"
            standalone.write_bytes(b"custom cursor")
            library = Library(root / "library")
            try:
                library.import_folder(source, "Skin")
                library.add_bundle("cursor", "Custom", {"cursor.png": standalone}, "Custom")
                wip = library.wip_dir / "Saved WIP"
                wip.mkdir()
                (wip / "project.json").write_text("{}", encoding="utf-8")
                settings = library.root / "settings.json"
                settings.write_text("{}", encoding="utf-8")

                library.clear_library()

                self.assertEqual(library.skins(), [])
                self.assertEqual(library.standalone_cursors(), [])
                self.assertTrue((wip / "project.json").is_file())
                self.assertTrue(settings.is_file())
                self.assertEqual(list((library.root / "skins").iterdir()), [])
                self.assertEqual(list(library.assets_dir.iterdir()), [])
            finally:
                library.db.close()

    def test_folder_discovery_and_selected_skin_import(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sources = root / "sources"
            first, second = sources / "First", sources / "Nested" / "Second"
            first.mkdir(parents=True)
            second.mkdir(parents=True)
            (first / "skin.ini").write_text("[General]\nName: First Skin\n", encoding="utf-8")
            (second / "skin.ini").write_text("[General]\nName: Second Skin\n", encoding="utf-8")
            (sources / "Not a skin").mkdir()
            found = find_skin_folders(sources)
            self.assertEqual(set(found), {first, second})
            self.assertEqual(find_skin_folders(first), [first])

            library = Library(root / "library")
            try:
                skin_id = library.import_folder(found[0], found[0].name)
                self.assertEqual([skin["name"] for skin in library.skins()], ["First Skin"])
                self.assertIsNotNone(library.skin(skin_id))
            finally:
                library.db.close()

    def test_new_project_defaults_to_slider_track_override(self):
        project = Project()
        self.assertEqual(project.slider_track, (33, 33, 33))
        self.assertIn("SliderTrackOverride: 33,33,33", project.ini_text())

    def test_new_project_disables_cursor_rotation_and_expansion(self):
        text = Project().ini_text()
        self.assertIn("CursorRotate: 0", text)
        self.assertIn("CursorExpand: 0", text)

    def test_chunked_hash_matches_legacy_digest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            files = {
                "z.bin": root / "z.bin",
                "a.bin": root / "a.bin",
            }
            files["z.bin"].write_bytes(b"z" * (1024 * 1024 + 37))
            files["a.bin"].write_bytes(b"first")
            expected = hashlib.sha1()
            for name in sorted(files):
                expected.update(name.encode("utf-8"))
                expected.update(files[name].read_bytes())
            self.assertEqual(files_hash(files), expected.hexdigest())

    def test_osk_import_indexes_assets_and_cleans_temporary_extract(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            osk = root / "sample.osk"
            osk.write_bytes(zip_bytes([
                ("skin.ini", b"[General]\nName: Regression Skin\nAuthor: Test\nAnimationFramerate: nan\n"
                             b"[Fonts]\nHitCircleOverlap: inf\n"),
                ("cursor.png", b"cursor-bytes"),
                ("cursortrail.png", b"trail-bytes"),
            ]))
            library = Library(root / "library")
            try:
                skin_id = library.import_osk(osk)
                skin = library.skin(skin_id)
                self.assertEqual(skin["name"], "Regression Skin")
                self.assertIsNone(library.skin_fps(skin))
                self.assertEqual(library.skin_fonts(skin), {
                    "hitcircle_overlap": 0, "score_overlap": 0, "combo_overlap": 0,
                })
                cursor = library.skin_bundle(skin_id, "cursor")
                self.assertIsNotNone(cursor)
                self.assertEqual(cursor.files["cursor.png"].read_bytes(), b"cursor-bytes")
                self.assertEqual(list(library.tmp_dir.iterdir()), [])
            finally:
                library.db.close()

    def test_failed_osk_import_cleans_staging_and_does_not_add_skin(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            osk = root / "unsafe.osk"
            osk.write_bytes(zip_bytes([
                ("skin.ini", b"[General]\nName: Must not import\n"),
                ("../escape.txt", b"nope"),
            ]))
            library = Library(root / "library")
            try:
                with self.assertRaises(ValueError):
                    library.import_osk(osk)
                self.assertEqual(library.skins(), [])
                self.assertEqual(list(library.tmp_dir.iterdir()), [])
                self.assertFalse((root / "escape.txt").exists())
            finally:
                library.db.close()

    def test_wip_zip_round_trip_preserves_project_and_cursor(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source"
            source.mkdir()
            cursor_path = source / "cursor.png"
            cursor_path.write_bytes(b"wip-cursor")
            tmp_root = root / "tmp"
            tmp_root.mkdir()
            wip_root = root / "wips"
            wip_root.mkdir()

            project = Project()
            project.name = "Regression WIP"
            project.author = "Test"
            project.hidden = set()
            project.slots["cursor"] = Bundle("cursor", "Cursor", {"cursor.png": cursor_path})
            archive_path = project.save_wip(wip_root, "Regression WIP", True, tmp_root)
            loaded = Project.load_wip(archive_path, tmp_root, allowed_base_root=root / "allowed-skins")

            self.assertEqual(loaded.name, "Regression WIP")
            self.assertEqual(loaded.author, "Test")
            self.assertEqual(loaded.slots["cursor"].files["cursor.png"].read_bytes(), b"wip-cursor")

    def test_wip_loader_ignores_base_paths_outside_allowed_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tmp_root = root / "tmp"
            tmp_root.mkdir()
            allowed = root / "allowed-skins"
            allowed.mkdir()
            allowed_child = allowed / "base-skin"
            allowed_child.mkdir()
            outside = root / "outside-skin"
            outside.mkdir()
            external_archive = root / "external-base.zip"
            external_archive.write_bytes(zip_bytes([
                ("project.json", json.dumps({"name": "Safe", "base_dir": str(outside)}).encode("utf-8")),
            ]))
            valid_archive = root / "valid-base.zip"
            valid_archive.write_bytes(zip_bytes([
                ("project.json", json.dumps({"name": "Safe", "base_dir": str(allowed_child)}).encode("utf-8")),
            ]))

            external = Project.load_wip(external_archive, tmp_root, allowed_base_root=allowed)
            valid = Project.load_wip(valid_archive, tmp_root, allowed_base_root=allowed)
            self.assertIsNone(external.base_dir)
            self.assertEqual(valid.base_dir, allowed_child.resolve())

    def test_wip_slot_manifest_ignores_paths_outside_extracted_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tmp_root = root / "tmp"
            tmp_root.mkdir()
            archive_path = root / "manifest-paths.zip"
            metadata = {
                "name": "Safe WIP",
                "hidden": [],
                "slots": {"cursor": {"files": ["../escape.png", "cursor.png"]}},
            }
            archive_path.write_bytes(zip_bytes([
                ("project.json", json.dumps(metadata).encode("utf-8")),
                ("cursor.png", b"cursor"),
            ]))

            loaded = Project.load_wip(archive_path, tmp_root)
            self.assertEqual(set(loaded.slots["cursor"].files), {"cursor.png"})
            cursor_path = loaded.slots["cursor"].files["cursor.png"].resolve()
            self.assertIn(tmp_root.resolve(), cursor_path.parents)
            self.assertEqual(cursor_path.read_bytes(), b"cursor")

    def test_failed_wip_import_removes_partial_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tmp_root = root / "tmp"
            tmp_root.mkdir()
            archive_path = root / "unsafe.zip"
            archive_path.write_bytes(zip_bytes([
                ("project.json", b"{}"),
                ("../escape.txt", b"nope"),
            ]))
            with self.assertRaises(ValueError):
                Project.load_wip(archive_path, tmp_root)
            self.assertEqual(list(tmp_root.iterdir()), [])
            self.assertFalse((root / "escape.txt").exists())


if __name__ == "__main__":
    unittest.main()
