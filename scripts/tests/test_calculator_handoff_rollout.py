import html
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site


class CalculatorHandoffRolloutTests(unittest.TestCase):
    def test_uae_embed_does_not_inherit_schengen_location_copy(self):
        sources = json.loads((ROOT / "_site-src/data/articles.json").read_text())["articles"]
        article = next(row for row in sources if row["path"] == "learn/uae-visa-waiver-90-180.html")
        locales = json.loads((ROOT / "_site-src/data/locales.json").read_text())["locales"]
        for locale in locales:
            code = locale["code"]
            folder = "content" if code == "en" else "content/" + code
            fragment = (ROOT / "_site-src" / folder / article["path"]).read_text()
            authored = json.loads(re.search(r"data-cal-strings>(.*?)</script>", fragment, re.S)[1])
            self.assertIn("checkOnCaption", authored, code)
            rendered = build_site.render_embedded_calculator(fragment, article, code)
            labels = json.loads(re.search(r"data-cal-strings>(.*?)</script>", rendered, re.S)[1])
            self.assertEqual(labels["checkOnCaption"], authored["checkOnCaption"])
            self.assertNotRegex(labels["checkOnCaption"], r"(?i)schengen|シェンゲン|솅겐|쉥겐|申根")

    def test_new_catalogue_presets_export_trips_until_their_release(self):
        config_path = ROOT / "_site-src/data/calculator-handoffs.json"
        held = json.loads(config_path.read_text())["held_presets"]
        records = json.loads((ROOT / "_site-src/data/articles.json").read_text())["articles"]
        articles = [article for article in records if article.get("app_preset") in held]
        self.assertEqual({article["app_preset"] for article in articles}, set(held))
        for article in articles:
            if "calculator" not in article:
                # A held guide may link to a calculator instead of embedding it.
                fragment = (ROOT / "_site-src" / article["content"]).read_text()
                self.assertNotIn("data-calculator", fragment)
                continue
            rule = build_site.calculator_rule(article)
            markup = f'<div data-day-calendar="{rule}"></div>'
            result = build_site.render_calculator_handoff(markup, article)
            self.assertIn('data-cal-handoff="trips-only"', result)
        # Removing a released id enables its normal handoff without changing
        # unrelated live calculators or the older release switch.
        with tempfile.TemporaryDirectory() as directory, patch.object(build_site, "SOURCE_ROOT", Path(directory)):
            config = Path(directory) / "data/calculator-handoffs.json"
            config.parent.mkdir()
            config.write_text(json.dumps({"enable_3_0_3_trackers": True, "held_presets": []}))
            markup = '<div data-day-calendar="schengen"></div>'
            self.assertEqual(build_site.render_calculator_handoff(markup,
                {"app_preset": "visa-uae-90-180"}), markup)

    def test_standalone_country_offers_respect_held_presets(self):
        held = json.loads((ROOT / "_site-src/data/calculator-handoffs.json").read_text())["held_presets"]
        markup = build_site.render_calculator_offers(
            '<div data-day-calendar="days183"></div>', build_site.CALCULATOR_PAGE
        )
        offers = json.loads(html.unescape(re.search(r'data-cal-offers="([^"]+)"', markup)[1]))
        self.assertEqual(offers["CA"], "residence-canada")
        self.assertFalse(set(offers.values()).intersection(held))

    def test_release_switch_only_affects_trackers_requiring_3_0_3(self):
        cases = [
            ("dayCount", None, True),
            *(("dayCount", "day-count-" + code, True) for code in ("nl", "de", "mx", "be", "jp")),
            *(("days183", preset, True) for preset in ("residence-cambodia", "residence-barbados",
                                                       "residence-united-arab-emirates-90-days")),
            ("days183", "residence-united-arab-emirates", False),
            ("schengen", "visa-turkiye-short-stay", False),
            ("presence", "citizenship-new-zealand-presence", False),
            ("ukIlr", "citizenship-uk-naturalisation-combined", False),
        ]
        with tempfile.TemporaryDirectory() as directory, patch.object(build_site, "SOURCE_ROOT", Path(directory)):
            config = Path(directory) / "data/calculator-handoffs.json"
            config.parent.mkdir()
            for enabled in (False, True):
                config.write_text(json.dumps({"enable_3_0_3_trackers": enabled}))
                for rule, preset, affected in cases:
                    with self.subTest(enabled=enabled, rule=rule, preset=preset):
                        html = (f'<div data-day-calendar="{rule}"><div class="cal-dialog-foot"></div></div>'
                                '<script src="/assets/js/day-calendar.js?v=old"></script>')
                        result = build_site.render_calculator_handoff(html, {"app_preset": preset})
                        self.assertEqual('data-cal-handoff="trips-only"' in result, affected and not enabled)
                        self.assertEqual("data-cal-tracker-version" in result, affected and enabled)
                        if affected:
                            self.assertNotIn("?v=old", result)
                        else:
                            self.assertEqual(result, html)
