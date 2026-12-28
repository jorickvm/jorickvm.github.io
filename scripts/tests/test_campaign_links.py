import html
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_site


class CampaignLinkTests(unittest.TestCase):
    def test_each_part_of_the_site_has_its_campaign(self):
        cases = {
            'learn/spain-183-day-tax-residency.html': 'web-article',
            'learn/index.html': 'web-article',
            'learn/schengen-calculator.html': 'web-calc',
            'help/index.html': 'web-help',
            'help/add-a-trip.html': 'web-help',
            'about.html': 'web-other',
            '404.html': 'web-other',
        }
        for path, campaign in cases.items():
            with self.subTest(path=path):
                self.assertEqual(build_site.campaign_for(path, {}), campaign)

    def test_every_calculator_page_is_a_calculator(self):
        for path in build_site.CALCULATOR_PAGES:
            with self.subTest(path=path):
                self.assertEqual(build_site.campaign_for(path, {}), 'web-calc')

    def test_a_record_can_set_its_own_campaign(self):
        self.assertEqual(build_site.campaign_for('press/index.html', {'campaign': 'press'}), 'press')
        self.assertEqual(build_site.campaign_for('learn/calculators.html', {'campaign': 'web-calc'}), 'web-calc')

    def test_registered_pages_carry_the_campaigns_the_site_reports(self):
        pages = json.loads(build_site.PAGE_DATA_PATH.read_text(encoding='utf-8'))['pages']
        campaigns = {page['path']: build_site.campaign_for(page['path'], page) for page in pages}
        self.assertEqual(campaigns['index.html'], 'web-home')
        self.assertEqual(campaigns['visa-limits.html'], 'web-home')
        self.assertEqual(campaigns['app/import/index.html'], 'web-calc')
        self.assertEqual(campaigns['press/index.html'], 'press')
        self.assertEqual(campaigns['privacy.html'], 'web-other')

    def test_links_carry_the_campaign_and_the_product_page(self):
        plain = f'<a href="{build_site.APP_STORE_URL}">Get</a>'
        tagged = build_site.with_campaign_links(plain, 'web-help')
        self.assertIn('ct=web-help&amp;mt=8"', tagged)
        self.assertNotIn(build_site.APP_STORE_URL, tagged)
        with_page = build_site.with_campaign_links(plain, 'web-calc', 'abc')
        self.assertIn('ct=web-calc&amp;mt=8&amp;ppid=abc"', with_page)

    def test_state_hub_links_and_qr_follow_the_locale(self):
        config = json.loads(build_site.PRODUCT_PAGES_PATH.read_text(encoding="utf-8"))
        pages = config["pages"]
        for locale, key in [("en", "us-states"), ("fr", "tax-residence"), ("it", None)]:
            with self.subTest(locale=locale):
                prefix = "" if locale == "en" else locale + "/"
                page = build_site.SITE_ROOT / (prefix + "learn/us-state-tax-residency.html")
                rendered = page.read_text(encoding="utf-8")
                if key is None:
                    self.assertNotIn("ppid=", rendered)
                    self.assertIn("assets/qrcode-appstore.png", rendered)
                else:
                    ppid = pages[key]["ppid"]
                    self.assertIn(f"ppid={ppid}", rendered)
                    qr = f"assets/qr/{ppid}.png"
                    self.assertIn(qr, rendered)
                    self.assertTrue((build_site.SITE_ROOT / qr).is_file())

    def test_recap_banner_has_its_own_campaign_in_every_locale(self):
        config = json.loads(build_site.PRODUCT_PAGES_PATH.read_text(encoding="utf-8"))
        ppid = config['pages']['travel-history']['ppid']
        banner = build_site.APP_STORE_CAMPAIGN_URL.format(campaign='web-recap') + '&amp;ppid=' + ppid
        for code, locale in build_site.load_locales().items():
            if locale['status'] != 'published':
                continue
            with self.subTest(locale=code):
                home = build_site.SITE_ROOT / locale['route_prefix'].strip('/') / 'index.html'
                rendered = home.read_text(encoding='utf-8')
                self.assertEqual(re.findall(r'<a class="hx-recap" href="([^"]+)"', rendered), [banner])
                self.assertEqual(rendered.count('ct=web-recap&amp;'), 1)
                self.assertIn('ct=web-home&amp;', rendered)
                self.assertIn('/assets/qr/recap.png', rendered)

    def test_recap_banner_forwards_only_a_fixed_paid_campaign(self):
        home = (build_site.SITE_ROOT / 'index.html').read_text(encoding='utf-8')
        href = html.unescape(re.search(r'<a class="hx-recap" href="([^"]+)"', home)[1])
        script = build_site.SITE_ROOT / 'assets/js/home.js'
        subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync(process.argv[1], 'utf8');
const href = process.argv[2];
function run(search, banner = { href }) {
  vm.runInNewContext(source, {
    URL, URLSearchParams, location: { search },
    window: { matchMedia: () => ({ matches: true }) },
    document: {
      querySelector: selector => selector === 'a.hx-recap' ? banner : null,
      querySelectorAll: () => [],
    },
  });
  return banner?.href;
}
const paid = '?utm_source=instagram&utm_medium=paid_social&utm_campaign=ig-howto26-paid';
const expected = href.replace('ct=web-recap', 'ct=ig-howto26-paid');
assert.equal(run(paid), expected);
assert.equal(run(paid + '&fbclid=extra&ct=unknown'), expected);
assert.equal(run(paid, null), undefined);
for (const query of ['', '?utm_source=instagram', paid.replace('instagram','other'),
                     paid.replace('paid_social','organic'), paid.replace('ig-howto26-paid','other'),
                     paid + '&utm_campaign=untrusted']) {
  assert.equal(run(query), href);
}
""", str(script), href], check=True)

    def test_a_named_campaign_fits_the_app_store_limit(self):
        records = json.loads(build_site.PAGE_DATA_PATH.read_text(encoding='utf-8'))['pages']
        records += json.loads(build_site.HUB_DATA_PATH.read_text(encoding='utf-8'))['hubs']
        named = {str(record['campaign']) for record in records if record.get('campaign')}
        self.assertIn('web-home', named)
        for campaign in named:
            with self.subTest(campaign=campaign):
                self.assertLessEqual(len(campaign), 30)
                self.assertRegex(campaign, r'^[a-z0-9-]+$')


if __name__ == '__main__':
    unittest.main()
