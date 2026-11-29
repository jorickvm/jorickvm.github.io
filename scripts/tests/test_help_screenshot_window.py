import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import sync_help_screenshots as sync

ROOT = Path(__file__).resolve().parents[2]
HELP_IMAGES = ROOT / "assets" / "article-images" / "help"


class WindowCaptureTest(unittest.TestCase):
    def test_transparent_capture_is_a_window(self):
        self.assertTrue(sync.webp_has_alpha(HELP_IMAGES / "use-atlasdays-on-mac" / "mac-dashboard.webp"))

    def test_opaque_capture_is_not_a_window(self):
        self.assertFalse(sync.webp_has_alpha(HELP_IMAGES / "country-checklist" / "country-checklist.webp"))

    def test_window_class_on_mac_figure(self):
        slot = {"key": "mac-dashboard", "crop": "screen"}
        markup = sync.figure_markup("use-atlasdays-on-mac", slot, "")
        self.assertIn('class="help-shot help-shot-screen help-shot-landscape help-shot-window"', markup)

    def test_no_window_class_on_phone_figure(self):
        slot = {"key": "country-checklist", "crop": "screen"}
        markup = sync.figure_markup("country-checklist", slot, "")
        self.assertNotIn("help-shot-window", markup)


if __name__ == "__main__":
    unittest.main()
