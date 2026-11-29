import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_site

APP = build_site.APP_STORE_URL
BOX = (
    '<div class="tldr"><p>Summary.</p></div>\n'
    '<p>Body.</p>\n'
    '<div class="cta-box">\n'
    '  <span class="cta-logo">'
    '<img class="logo-dark" src="a.png" alt="AtlasDays logo" width="52" height="52" />'
    '<img class="logo-light" src="b.png" alt="AtlasDays logo" width="52" height="52" /></span>\n'
    '  <h2>Keep counting with AtlasDays</h2>\n'
    f'  <a class="cta-btn" href="{APP}">\n    <svg></svg>\n    {{{{t:cta.get_app}}}}\n  </a>\n'
    '</div>'
)


def render(article, source_path="learn/example.html"):
    content = build_site.render_app_line(BOX, article, source_path)
    return build_site.render_tracker_cta(content, article, source_path)


class TrackerCtaTests(unittest.TestCase):
    def test_held_presets_keep_app_store_buttons_until_release(self):
        config = json.loads((build_site.SOURCE_ROOT / "data/calculator-handoffs.json").read_text())
        for preset in config["held_presets"]:
            with self.subTest(preset=preset):
                out = render({"section": "learn", "app_preset": preset})
                self.assertIn(f'<a class="cta-btn" href="{APP}">', out)
                self.assertIn(build_site.APP_LINE_APP_STORE, out)
                self.assertNotIn("data-tracker-preset", out)
                self.assertNotIn("go.atlasdays.app", out)

    def test_preset_guide_gets_one_tracker_button_and_app_line(self):
        out = render({"section": "learn", "app_preset": "visa-kaza-univisa"})
        link = "https://go.atlasdays.app/import/#v=2&amp;c=learn&amp;p=visa-kaza-univisa"
        self.assertEqual(out.count('class="cta-btn"'), 1)
        self.assertIn(f'href="{link}">{{{{t:cta.track_this}}}}</a>', out)
        self.assertNotIn(f' href="{APP}"', out)
        self.assertNotIn("{{t:cta.get_app}}", out)
        self.assertEqual(out.count(f'data-desktop-href="{APP}"'), 2)
        self.assertEqual(out.count('data-tracker-preset="visa-kaza-univisa"'), 2)
        self.assertIn('<span class="app-line-cta">{{t:cta.track_this}}</span>', out)
        self.assertEqual(out.count('data-qr-caption="{{t:cta.scan_to_track}}"'), 2)

    def test_desktop_fallback_gets_the_page_campaign(self):
        out = build_site.with_campaign_links(render({"section": "learn", "app_preset": "visa-ca4-tourist"}), "web-article")
        self.assertIn('data-desktop-href="https://apps.apple.com/app/apple-store/id6760133544?pt=128618782&amp;ct=web-article&amp;mt=8"', out)
        self.assertIn('href="https://go.atlasdays.app/import/#v=2&amp;c=learn&amp;p=visa-ca4-tourist"', out)

    def test_guide_without_preset_keeps_the_app_store_button(self):
        out = render({"section": "learn"})
        self.assertIn(f'<a class="cta-btn" href="{APP}">', out)
        self.assertNotIn("go.atlasdays.app", out)

    def test_help_pages_are_left_alone(self):
        out = render({"section": "help", "app_preset": "visa-kaza-univisa"}, "help/example.html")
        self.assertNotIn("go.atlasdays.app", out)

    def test_a_preset_guide_without_the_box_fails_the_build(self):
        with self.assertRaises(SystemExit):
            build_site.render_tracker_cta("<p>No box.</p>", {"section": "learn", "app_preset": "visa-ca4-tourist"}, "learn/x.html")


if __name__ == "__main__":
    unittest.main()
