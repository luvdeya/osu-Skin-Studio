import unittest
from types import SimpleNamespace

from ui import _bounded_thumb_scale
from ui_widgets import _bounded_sprite_scale


class PreviewScalingTests(unittest.TestCase):
    def test_thumbnail_sprite_scale_is_capped_without_upscaling_small_assets(self):
        oversized = (object(), 1200, 400)
        ordinary = (object(), 24, 16)

        self.assertAlmostEqual(_bounded_thumb_scale(oversized, 0.8, 72), 0.06)
        self.assertEqual(_bounded_thumb_scale(ordinary, 0.8, 72), 0.8)

    def test_playfield_sprite_scale_respects_both_bounds(self):
        oversized = SimpleNamespace(w=1024, h=512)

        self.assertAlmostEqual(
            _bounded_sprite_scale(oversized, 1.0, max_width=128, max_height=96),
            0.125,
        )

    def test_hud_sprite_scale_respects_width_and_height(self):
        tall_bar = SimpleNamespace(w=240, h=640)

        self.assertAlmostEqual(
            _bounded_sprite_scale(tall_bar, 1.0, max_width=210, max_height=32),
            0.05,
        )


if __name__ == "__main__":
    unittest.main()
