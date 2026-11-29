from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import check_untranslated as check  # noqa: E402


class CheckUntranslatedTests(unittest.TestCase):
    def test_shared_german_month_label_does_not_exempt_english_prose(self):
        self.assertTrue(check.is_allowed("November 2026", "de"))
        self.assertFalse(check.is_allowed("November 2026", "fr"))
        self.assertFalse(check.is_allowed("October 2026", "de"))
        self.assertFalse(check.is_allowed("Last verified: November 2026", "de"))
        self.assertFalse(check.is_allowed("November 2026 deadline applies", "de"))

    def test_csv_example_checks_notes_but_not_machine_country_values(self):
        markup = '<p>United States</p><div class="data-table data-table-code"><table><tr><td>Japan</td><td></td><td>2019</td><td></td><td>Personal</td><td>Osaka, month unknown</td></tr></table></div>'
        runs = check.visible_runs(markup)
        self.assertIn('United States', runs)
        self.assertIn('Osaka, month unknown', runs)
        self.assertNotIn('Japan', runs)
        self.assertNotIn('Personal', runs)


    def test_declared_english_hub_name_does_not_hide_untranslated_cells(self):
        path = "learn/puerto-rico-183-day-bona-fide-residence.html"
        name = "Puerto Rico (US territory)"
        markup = ('<p>' + name + '</p><tr class="hub-row"><td><a href="/' +
                  path.removesuffix(".html") + '">' + name +
                  '</a></td><td>Calendar year</td></tr>')
        records = {path: {"residency": {"name": name}}}
        result = check.without_declared_english_hub_names(
            markup, {"untranslated": [path]}, records)
        self.assertEqual(result.count(name), 1)  # Prose outside the row is still checked.
        self.assertIn("Calendar year", check.visible_runs(result))
        self.assertIn('<a href="/' + path.removesuffix(".html") + '"></a>', result)
        self.assertEqual(check.without_declared_english_hub_names(markup, {}, records), markup)
        self.assertEqual(check.without_declared_english_hub_names(
            markup, {"untranslated": [path]}, {}), markup)

    def test_compact_statute_citations_do_not_exempt_surrounding_english(self) -> None:
        self.assertTrue(check.is_allowed("HRS §235-1; HAR §18-235-1.07"))
        self.assertTrue(check.is_allowed("HRS §235-1"))
        self.assertFalse(check.is_allowed("HRS §235-1 makes you a resident after 200 days."))
        self.assertFalse(check.is_allowed("Read HRS §235-1 for the full rule."))

    def test_brand_name_does_not_exempt_an_english_sentence(self) -> None:
        self.assertFalse(
            check.is_allowed("Get AtlasDays on the App Store")
        )

    def test_brand_product_name_can_remain_unchanged(self) -> None:
        self.assertTrue(check.is_allowed("AtlasDays Pro"))

    def test_official_name_allowance_stays_scoped_to_its_locale(self) -> None:
        name = "New Zealand Superannuation and Retirement Income Act"
        english = {"Read " + name + " for details."}
        translated = {"Consulta il " + name + " per i dettagli."}
        self.assertEqual(check.partial_english(english, translated, "it"), set())
        self.assertEqual(check.partial_english(english, translated, "de"), {name})
        untranslated = {"Consulta: Read " + name + " for details."}
        self.assertTrue(check.partial_english(english, untranslated, "it"))

    def test_partial_english_run_inside_translated_text_is_found(self) -> None:
        english = {
            "Presumption is a rebuttable presumption based on days alone."
        }
        translated = {
            "Presunción: Presumption is a rebuttable presumption based on days alone."
        }
        self.assertEqual(
            check.partial_english(english, translated),
            {"Presumption is a rebuttable presumption based on days alone."},
        )


if __name__ == "__main__":
    unittest.main()
