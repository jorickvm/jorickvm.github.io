#!/usr/bin/env python3
"""Build generated AtlasDays article pages into their public paths."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from datetime import date
from functools import lru_cache
from pathlib import Path

from build_responsive_images import MANIFEST as RESPONSIVE_IMAGES_PATH, variant_path
from build_route_outputs import ROUTES, expanded_routes, llms_files, recrawl_sitemap, sitemap_files
from locales import (
    default_locale_code,
    description_of,
    load_locales,
    load_ui_strings,
    localize,
    localized_route,
    is_noindex,
    meta_hash,
    noindex_locales,
    noindex_paths,
    render_date,
    route_for,
    source_hash,
)


SITE_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = SITE_ROOT / "_site-src"
DATA_PATH = SOURCE_ROOT / "data" / "articles.json"
HUB_DATA_PATH = SOURCE_ROOT / "data" / "hubs.json"
PAGE_DATA_PATH = SOURCE_ROOT / "data" / "pages.json"
SOCIAL_DATA_PATH = SOURCE_ROOT / "data" / "social-cards.json"
ARTICLE_TEMPLATE = SOURCE_ROOT / "templates" / "article.html"
HUB_TEMPLATE = SOURCE_ROOT / "templates" / "hub.html"
STANDALONE_TEMPLATE = SOURCE_ROOT / "templates" / "standalone.html"
HEADER_TEMPLATE = SOURCE_ROOT / "templates" / "partials" / "site-header.html"
FOOTER_TEMPLATE = SOURCE_ROOT / "templates" / "partials" / "site-footer.html"
REDIRECT_TEMPLATE = SOURCE_ROOT / "templates" / "redirect.html"
CLUSTER_DATA_PATH = SOURCE_ROOT / "data" / "content-clusters.json"
TITLE_EXCEPTIONS_PATH = SOURCE_ROOT / "data" / "title-exceptions.json"
BUILD_VERSION = "20260928f"
VARIANT_VERSIONS = {("article", "help20260802"): "20261129a", ("hub", "92c3adc0daf3"): "20260928f", ("article", "49dd6e3e3ea5"): "20261005a", ("article", "88b8694b8f2d"): "20261005a", ("page", "press"): "20261212a"}
SITE_HEADER_VERSION = "20261210b"
SITE_FOOTER_VERSION = "20261027h"
ARTICLE_COMPONENTS_VERSION = "20261129a"
RULE_CARDS_VERSION = "20261130b"
NAVIGATION_VERSION = "20261210a"

# Root class that drops the background wash from the app's `.medium` step to
# `.subtle`, for pages carrying long-form text. See assets/css/tokens.css.
WASH_SUBTLE = ' class="wash-subtle"'


def redirect_outputs(locales, translations, sources, strings):
    """Merged Learn routes remain generated and covered by --check in each locale."""
    registry = json.loads((SOURCE_ROOT / "data/redirects.json").read_text(encoding="utf-8"))
    template = REDIRECT_TEMPLATE.read_text(encoding="utf-8")
    for code, locale in locales.items():
        for old, target in registry.items():
            record = sources[target] if code == default_locale_code() else translations.get(code, {}).get(target)
            if not record:
                if locale.get("status") == "draft":
                    continue
                raise ValueError(f"{code}: redirect target has no translation: {target}")
            prefix = locale.get("route_prefix", "")
            href = prefix + "/" + target.removesuffix(".html")
            headline = record.get("headline") or str(record["title"]).removesuffix(" – AtlasDays")
            title = html.escape(headline)
            description = record.get("description") or description_of(record)
            message = html.escape(strings["help.continue"][code])
            colon = html.escape(locale.get("label_colon", ":"))
            replacements = {
                "{{HTML_LANG}}": html.escape(locale["html_lang"]),
                "{{TITLE}}": title + html.escape(locale["title_separator"]) + "AtlasDays",
                "{{HEADLINE}}": title,
                "{{DESCRIPTION}}": html.escape(description, quote=True),
                "{{TARGET}}": html.escape(href, quote=True),
                "{{CONTINUE}}": message,
                "{{COLON}}": colon,
                "{{FAVICONS}}": render_favicon_links("/"),
            }
            rendered = template
            for marker, value in replacements.items():
                rendered = rendered.replace(marker, value)
            yield SITE_ROOT / (prefix.lstrip("/") + "/" + old).lstrip("/"), rendered


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if generated output differs from committed HTML")
    parser.add_argument("--section", choices=("all", "help", "learn"), default="all")
    parser.add_argument(
        "--allow-delisting",
        action="store_true",
        help="Permit a rebuild to drop links to pages that still exist on disk",
    )
    return parser.parse_args()


SITE_URL = "https://atlasdays.app"


def version_import_script(rendered: str) -> str:
    """Keep the import landing page's script cache key tied to its contents."""
    if "assets/js/app-import.js?v=" not in rendered:
        return rendered
    digest = hashlib.sha256((SITE_ROOT / "assets/js/app-import.js").read_bytes()).hexdigest()[:12]
    return re.sub(r'''(assets/js/app-import\.js\?v=)[^"'&\s<]+''', lambda match: match[1] + digest, rendered)

# Sources carry the plain App Store URL; the build swaps every clickable link to
# it for an App Store Connect campaign link, so downloads from the site show up
# under Sources > Campaigns. Done here rather than in the fragments because the
# URL sits in every English fragment, and editing those would mark every
# translation stale. Only `href` is rewritten: the smart-banner app-argument,
# JSON-LD, and llms.txt keep the canonical URL. Each part of the site has its
# own campaign (`campaign_for`), so the report shows where a download started.
# QR codes use the same destination with `ct=web-qr`; assets/qr/ holds
# the custom product page variants.
APP_STORE_URL = "https://apps.apple.com/app/atlasdays-track-country-days/id6760133544"
APP_STORE_CAMPAIGN_URL = "https://apps.apple.com/app/apple-store/id6760133544?pt=128618782&amp;ct={campaign}&amp;mt=8"
PRODUCT_PAGES_PATH = SOURCE_ROOT / "data" / "product-pages.json"


def campaign_for(source_path: str, record: dict[str, object]) -> str:
    """The App Store Connect campaign for an English source route.

    A translation shares its source's campaign. A record can set its own
    "campaign"; otherwise the calculators, Learn and Help each have one, and
    every other page shares the last.
    """
    if record.get("campaign"):
        return str(record["campaign"])
    if source_path in CALCULATOR_PAGES:
        return "web-calc"
    section = source_path.split("/", 1)[0]
    return {"learn": "web-article", "help": "web-help"}.get(section, "web-other")


def with_campaign_links(rendered: str, campaign: str, ppid: str | None = None) -> str:
    """Tag App Store links for App Store Connect with the page's campaign.

    `ppid` opens a custom product page instead of the default one. It rides
    along with the campaign token, which still opens the custom page.
    """
    url = APP_STORE_CAMPAIGN_URL.format(campaign=campaign) + (f"&amp;ppid={ppid}" if ppid else "")
    if ppid:
        rendered = rendered.replace("assets/qrcode-appstore.png", f"assets/qr/{ppid}.png")
    return rendered.replace(f'href="{APP_STORE_URL}"', 'href="' + url + '"')


def product_page_ppid(source_path: str, app_preset: str | None, locale_code: str, product_pages: dict) -> str | None:
    """The custom product page for an English source route in one locale, if any.

    product-pages.json explains which routes map and why a locale can be left out.
    The first page that maps the route and has the locale wins, so a page
    missing a locale hands the route on to the next page that maps it.
    """
    for page in product_pages.get("pages", {}).values():
        matches = source_path in page.get("routes", []) or bool(
            app_preset and any(app_preset.startswith(prefix) for prefix in page.get("app_preset_prefixes", []))
        )
        if matches and locale_code not in page.get("missing_locales", []):
            return str(page["ppid"])
    return None


PRODUCT_PAGES_MARKER = "{{PRODUCT_PAGES}}"


def product_page_presets(locale_code: str, product_pages: dict) -> str:
    """`prefix=ppid` pairs for a page that picks its custom product page in the browser.

    The import page has no route of its own to map: its script matches the
    tracker in the link against these, the same app preset prefixes
    product_page_ppid uses, in the same order, and takes the first match.
    """
    pairs = [
        f"{prefix}={page['ppid']}"
        for page in product_pages.get("pages", {}).values()
        if locale_code not in page.get("missing_locales", [])
        for prefix in page.get("app_preset_prefixes", [])
    ]
    travel = product_pages.get("pages", {}).get("travel-history")
    if travel and locale_code not in travel.get("missing_locales", []):
        pairs.append(f"countries={travel['ppid']}")
    return ",".join(pairs)


def linked_paths(text: str) -> set[str]:
    """Repo-relative paths for every internal link in a generated file.

    Covers absolute canonicals in sitemap.xml and llms.txt as well as the
    root-relative hrefs used by hub rows.
    """
    paths: set[str] = set()
    for route in re.findall(rf"{re.escape(SITE_URL)}(/[\w\-./]*)", text):
        paths.add(route)
    for route in re.findall(r'(?:href|data-href)="(/[\w\-./]*)"', text):
        paths.add(route)
    normalised = set()
    for route in paths:
        trimmed = route.strip("/")
        if not trimmed:
            trimmed = "index"
        normalised.add(trimmed if trimmed.endswith(".html") else f"{trimmed}.html")
    return normalised


def delisted_live_pages(current: str, rendered: str) -> list[str]:
    """Pages the rebuild would stop linking to that are still published.

    A page vanishing from the sitemap, llms.txt, or a hub while its HTML is
    still committed means the build data lost track of it, not that it was
    retired. That is silent de-indexing, so the caller must refuse to write.
    """
    dropped = linked_paths(current) - linked_paths(rendered)
    return sorted(path for path in dropped if (SITE_ROOT / path).exists())


def asset_prefix(path: str) -> str:
    """Relative hop back to the site root from a page's own directory.

    Derived from the output path rather than passed in by the caller, so a page
    at any depth links its assets correctly without a call-site argument.

    404.html is the exception, because it is the one page not served from where
    it lives: Pages returns it for any missing URL, at any depth, with the
    requested path still in the address bar. A hop computed from the file's own
    location then resolves against the visitor's URL instead, so a miss at
    /learn/typo would look for /learn/assets/css/tokens.css and render the page
    unstyled. Root-absolute links resolve the same from every depth.
    """
    if Path(str(path)).name == "404.html":
        return "/"
    return "../" * (len(Path(str(path)).parts) - 1)


def attrs_html(attrs: dict[str, str]) -> str:
    parts: list[str] = []
    for key, value in attrs.items():
        if value == "":
            parts.append(key)
        else:
            parts.append(f'{key}="{html.escape(value, quote=True)}"')
    return " ".join(parts)


def render_favicon_links(prefix: str = "../") -> str:
    """Rounded app artwork for browsers, with a circular raster candidate."""
    links = [
        {"rel": "icon", "type": "image/x-icon", "sizes": "16x16 32x32 48x48", "href": f"{prefix}favicon.ico"},
        {"rel": "icon", "type": "image/png", "sizes": "192x192", "href": f"{prefix}assets/brand/favicon-round.png"},
        {"rel": "icon", "type": "image/svg+xml", "sizes": "any", "href": f"{prefix}assets/brand/favicon.svg"},
        {"rel": "apple-touch-icon", "sizes": "180x180", "href": f"{prefix}assets/brand/apple-touch-icon.png"},
    ]
    return "\n".join(f"  <link {attrs_html(attrs)} />" for attrs in links)


def render_web_flags(markup: str) -> str:
    """Serve lightweight flags while source fragments retain master paths."""
    return re.sub(r"assets/flags/([a-z]{2}(?:-[a-z]{2})?)\.png", r"assets/flags/web/\1.webp", markup)


# The widest each kind of marketing image is drawn, from marketing.css: the
# screen inside a phone, the phone frame around it, and a use-case card.
PHONE_SCREEN_SIZES = "(min-width: 900px) 300px, 240px"
PHONE_FRAME_SIZES = "(min-width: 900px) 330px, 265px"
CASE_SHOT_SIZES = "340px"
IMG_TAG = re.compile(r"<img\b[^>]*>")
IMG_SOURCE = re.compile(r'\bsrc="([^"]*?)(assets/home/[^"?]+\.webp)(\?[^"]*)?"')


@lru_cache(maxsize=None)
def load_responsive_images() -> dict[str, dict]:
    return json.loads(RESPONSIVE_IMAGES_PATH.read_text(encoding="utf-8"))["images"]


def with_attribute(tag: str, attribute: str) -> str:
    return f"{tag.rstrip('>').rstrip('/').rstrip()} {attribute} />"


def with_srcset(tag: str, sizes: str) -> str:
    """Let the browser pick a resized copy; the fragment keeps naming the full-size file."""
    source = IMG_SOURCE.search(tag)
    record = load_responsive_images().get(source[2]) if source else None
    if not record or "srcset=" in tag:
        return tag
    prefix, path, query = source[1], source[2], source[3] or ""
    candidates = [f"{prefix}{variant_path(path, int(width))}{query} {width}w" for width in sorted(record["variants"], key=int)]
    candidates.append(f"{prefix}{path}{query} {record['width']}w")
    return tag.replace(source[0], f'{source[0]} srcset="{", ".join(candidates)}" sizes="{sizes}"', 1)


def render_responsive_images(markup: str) -> str:
    """Serve the marketing screenshots at the size they are drawn."""

    def screenshot(tag: str, sizes: str) -> str:
        # The light screenshot stays hidden unless the visitor switched themes,
        # so it must not download with the page.
        if re.match(r'<img class="shot-light[" ]', tag) and "loading=" not in tag:
            tag = with_attribute(tag, 'loading="lazy"')
        return with_srcset(tag, sizes)

    def frame(match: re.Match[str]) -> str:
        tag = match[0]
        # A frame that loads with the page is above the fold, and is the
        # largest image there.
        if "loading=" not in tag and "fetchpriority=" not in tag:
            tag = with_attribute(tag, 'fetchpriority="high"')
        return with_srcset(tag, PHONE_FRAME_SIZES)

    for pattern, sizes in (
        (r'(<div class="hx-screen">)(.*?)(</div>)', PHONE_SCREEN_SIZES),
        (r'(<span class="hx-case-shot">)(.*?)(</span>)', CASE_SHOT_SIZES),
    ):
        markup = re.sub(
            pattern,
            lambda block, sizes=sizes: block[1] + IMG_TAG.sub(lambda img: screenshot(img[0], sizes), block[2]) + block[3],
            markup,
            flags=re.S,
        )
    return re.sub(r'<img class="hx-frame"[^>]*>', frame, markup)


def render_calculator_handoff(markup: str, article: dict[str, object]) -> str:
    """Use trips-only export until the app version supporting these presets is available."""
    config = json.loads((SOURCE_ROOT / "data/calculator-handoffs.json").read_text())
    if article.get("app_preset") in config.get("held_presets", []):
        return re.sub(r'(data-day-calendar="[^"]+")', r'\1 data-cal-handoff="trips-only"', markup, count=1)
    if 'data-day-calendar="dayCount"' not in markup and article.get("app_preset") not in {
        "residence-united-arab-emirates-90-days", "residence-barbados", "residence-cambodia",
    }:
        return markup
    enabled = config["enable_3_0_3_trackers"]
    if type(enabled) is not bool:
        raise ValueError("enable_3_0_3_trackers must be true or false")
    # Older copies of the shared runtime do not recognize the trips-only policy.
    markup = re.sub(r'(assets/js/day-calendar\.js\?v=)\w+', r"\g<1>20261120c", markup)
    if enabled:
        return markup.replace('<div class="cal-dialog-foot">',
                              '<p class="cal-dialog-sub" data-cal-tracker-version hidden>{{t:cal.tracker_version}}</p>\n'
                              '        <div class="cal-dialog-foot">', 1)
    return re.sub(r'(data-day-calendar="[^"]+")', r'\1 data-cal-handoff="trips-only"', markup, count=1)


def render_calculator_usage(markup: str, source_path: str, prefix: str) -> str:
    calendar = 'data-day-calendar="' in markup
    countries = ' data-country-checklist ' in markup
    if not calendar and not countries:
        return markup
    config = json.loads((SOURCE_ROOT / "data/calculator-usage.json").read_text())
    endpoint = str(config.get("endpoint", "")) if config.get("enabled") else ""
    if config.get("enabled") and not re.fullmatch(r"https://[a-z0-9.-]+/collect", endpoint):
        raise SystemExit("Invalid calculator usage endpoint")
    script = f'<script defer src="{prefix}assets/js/calculator-usage.js?v=20261124a" data-endpoint="{html.escape(endpoint, quote=True)}"></script>\n  '
    if calendar:
        placement = "standalone" if source_path.endswith("-calculator.html") else "embedded"
        markup = re.sub(r'(data-day-calendar="[^"]+")', lambda m: m[1] + f' data-cal-placement="{placement}"', markup)
        tag = '<script defer src="' + prefix + 'assets/js/day-calendar.js'
        markup = markup.replace(tag, script + tag, 1)
    if countries:
        # The countries map has one page of its own; anywhere else it is an embed.
        placement = "standalone" if source_path.endswith("learn/countries-visited-map.html") else "embedded"
        markup = markup.replace(' data-country-checklist ', f' data-country-checklist data-usage-placement="{placement}" ', 1)
        tag = '<script defer src="' + prefix + 'assets/js/country-checklist.js'
        if "assets/js/calculator-usage.js" not in markup:
            markup = markup.replace(tag, script + tag, 1)
    return markup


def render_metadata(article: dict[str, object], prefix: str = "../") -> str:
    lines = [f"  <title>{html.escape(str(article['title']))}</title>"]
    meta = [dict(attrs) for attrs in article.get("meta", [])]
    if SOCIAL_DATA_PATH.exists():
        social_data = json.loads(SOCIAL_DATA_PATH.read_text(encoding="utf-8"))
        # Translated pages have no card of their own yet: generate_social_cards
        # cannot lay out CJK, so they share the English card for their source.
        social_path = article.get("social_source_path", article.get("path"))
        social = next((page for page in social_data.get("pages", []) if page.get("path") == social_path), None)
        if social:
            replaced_properties = {"og:image", "og:image:type", "og:image:width", "og:image:height", "og:image:alt"}
            replaced_names = {"twitter:image", "twitter:image:alt"}
            meta = [
                attrs for attrs in meta
                if attrs.get("property") not in replaced_properties and attrs.get("name") not in replaced_names
            ]
            image_url = "https://atlasdays.app" + str(social["image"])
            meta.extend(
                [
                    {"property": "og:image", "content": image_url},
                    {"property": "og:image:type", "content": "image/png"},
                    {"property": "og:image:width", "content": str(social["width"])},
                    {"property": "og:image:height", "content": str(social["height"])},
                    {"property": "og:image:alt", "content": str(article.get("social_alt", social["alt"]))},
                    {"name": "twitter:image", "content": image_url},
                    {"name": "twitter:image:alt", "content": str(article.get("social_alt", social["alt"]))},
                ]
            )
    for attrs in meta:
        lines.append(f"  <meta {attrs_html(dict(attrs))} />")
    for attrs in article.get("links", []):
        lines.append(f"  <link {attrs_html(dict(attrs))} />")
    lines.append(render_favicon_links(prefix))
    return "\n".join(lines)


ARTICLE_IMAGE = "https://atlasdays.app/assets/social/site-v1.png"
PUBLISHER_LOGO = "https://atlasdays.app/assets/brand/favicon.png"


def with_article_defaults(raw: str) -> str:
    """Article graphs get the fields Google recommends and the registry does
    not carry: an image, the publisher's logo, and the author's About page.
    The author is the AtlasDays organization."""
    try:
        graph = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    if not isinstance(graph, dict) or graph.get("@type") != "Article":
        return raw
    graph.setdefault("image", ARTICLE_IMAGE)
    for role, extra in (
        ("author", {"url": "https://atlasdays.app/about"}),
        ("publisher", {"logo": {"@type": "ImageObject", "url": PUBLISHER_LOGO}}),
    ):
        if isinstance(graph.get(role), dict):
            for key, value in extra.items():
                graph[role].setdefault(key, value)
    return json.dumps(graph, indent=2, ensure_ascii=False)


def render_structured_data(article: dict[str, object]) -> str:
    lines: list[str] = []
    for raw in article.get("jsonld", []):
        raw = with_article_defaults(str(raw))
        lines.append('  <script type="application/ld+json">')
        for line in str(raw).strip().splitlines():
            lines.append("  " + line)
        lines.append("  </script>")
    return "\n".join(lines)


def render_styles(article: dict[str, object], family: str = "article", prefix: str = "../") -> str:
    asset_version = str(article.get("asset_version", BUILD_VERSION))
    if article.get("stylesheets"):
        return "\n".join(
            f'  <link rel="stylesheet" href="{prefix}{path}" />'
            for path in article["stylesheets"]
        )
    # tokens.css first: it owns the palette, wash, and card surface for every
    # page, and the variant stylesheets that follow carry layout only.
    lines = [f'  <link rel="stylesheet" href="{prefix}assets/css/tokens.css?v={asset_version}" />']
    lines += [
        f'  <link rel="stylesheet" href="{prefix}assets/css/{family}-variants/{style_id}.css?v={VARIANT_VERSIONS.get((family, str(style_id)), asset_version)}" />'
        for style_id in article.get("style_variants", [])
    ]
    lines.append(
        f'  <link rel="stylesheet" href="{prefix}assets/css/site-header.css?v={SITE_HEADER_VERSION}" />'
    )
    # A page with "On this page" (record "toc") needs the component's styles too.
    if family == "article" or article.get("toc"):
        lines.append(
            f'  <link rel="stylesheet" href="{prefix}assets/css/article-components.css?v={ARTICLE_COMPONENTS_VERSION}" />'
        )
        if article.get("section") == "learn":
            lines.append(f'  <link rel="stylesheet" href="{prefix}assets/css/rule-cards.css?v={RULE_CARDS_VERSION}" />')
    lines.append(f'  <link rel="stylesheet" href="{prefix}assets/css/site-footer.css?v={SITE_FOOTER_VERSION}" />')
    return "\n".join(lines)


def render_header(
    article: dict[str, object],
    template: str,
    prefix: str = "../",
    switcher: str = "",
) -> str:
    section = str(article.get("current_navigation", article.get("section", "")))
    return (
        template.replace("{{ASSET_PREFIX}}", prefix)
        .replace("{{LANGUAGE_SWITCHER}}", switcher)
        .replace("{{HELP_CURRENT}}", ' aria-current="page"' if section == "help" else "")
        .replace("{{LEARN_CURRENT}}", ' aria-current="page"' if section in {"learn", "day-limits"} else "")
        .replace("{{DAY_LIMITS_CURRENT}}", ' aria-current="page"' if section == "day-limits" else "")
        .replace("{{CHANGELOG_CURRENT}}", ' aria-current="page"' if section == "changelog" else "")
        # The use-cases entry is a <details>, not an <a>, so it takes a data
        # attribute rather than aria-current: the element that is "current" is
        # the link inside the panel, and marking the disclosure as the current
        # page would announce the wrong thing.
        .replace("{{USE_CASES_CURRENT}}", ' data-current' if section == "use-cases" else "")
    ).rstrip()


def render_nav_script(
    prefix: str, code: str, strings: dict[str, dict[str, str]], *, version: str = NAVIGATION_VERSION
) -> str:
    """navigation.js plus the two labels it cannot read from the DOM.

    The drawer's summary carries a translated aria-label from the header
    partial, and the script rewrites it on open/close so a screen reader is not
    told to "open" a menu that is already open. The script is one file served
    to every locale, so each page passes in its labels, as with the search
    strings.
    """
    copy = json.dumps(
        {
            "menuOpen": strings["nav.menu_open"][code],
            "menuClose": strings["nav.menu_close"][code],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")
    return (
        f"  <script>window.AtlasDaysNavStrings={copy};</script>\n"
        f'  <script src="{prefix}assets/js/navigation.js?v={version}"></script>'
    )


RELATED_LIMIT = 6
REGIONS_PATH = SOURCE_ROOT / "data" / "regions.json"
EDITORIAL_DATA_PATH = SOURCE_ROOT / "data" / "editorial.json"
CALCULATOR_PAGES = (
    "learn/day-count-calculator.html",
    "learn/183-day-rule-calculator.html",
    "learn/schengen-calculator.html",
    "learn/uk-ilr-absence-calculator.html",
    "learn/substantial-presence-test-calculator.html",
    "learn/uk-srt-calculator.html",
    "learn/us-feie-calculator.html",
    "learn/turkiye-90-180-calculator.html",
    "learn/new-zealand-citizenship-calculator.html",
    "learn/uk-citizenship-absence-calculator.html",
)
# The guide that explains how each kind of rule counts.
TOPIC_GUIDES = {
    "tax": "learn/183-day-tax-residency-rule.html",
    "usState": "learn/183-day-tax-residency-rule.html",
    "visa": "learn/what-counts-as-a-day-for-visa-purposes.html",
    "residence": "learn/residence-permit-citizenship-absence-rules.html",
    "citizenship": "learn/residence-permit-citizenship-absence-rules.html",
}
FAMILY_ORDER = ("visa", "tax", "usState", "residence", "citizenship")
US_STATE_HUB = "learn/us-state-tax-residency.html"
USE_CASE_CRUMBS = (
    ("/visa-limits", "nav.visa_limits"),
    ("/residency-thresholds", "nav.residency_thresholds"),
    ("/citizenship", "nav.citizenship"),
    ("/travel-history", "nav.travel_history"),
)
GLOBE_ICON = (
    '<span class="rule-icon"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/>'
    '<path d="M3.5 12h17M12 3.5c2.5 2.6 3.5 5.4 3.5 8.5s-1 5.9-3.5 8.5c-2.5-2.6-3.5-5.4-3.5-8.5s1-5.9 3.5-8.5Z"/></svg></span>'
)
RELATED_ICON = (
    '<span class="rule-icon"><svg viewBox="0 0 24 24" fill="none" aria-hidden="true">'
    '<path d="M6 4.5h9l3 3v12H6z"/><path d="M9 11h6M9 14.5h6"/></svg></span>'
)
_related: dict[str, object] = {}


def _hub_sections(name: str) -> list[list[str]]:
    """The article paths a hub fragment lists, section by section, in page order."""
    text = (SOURCE_ROOT / "content" / "hubs" / name).read_text(encoding="utf-8")
    return [
        [f"learn/{slug}.html" for slug in re.findall(r'href="/learn/([^"#/]+)', section)]
        for section in re.split(r"<section\b", text)[1:]
    ]


def _related_index() -> dict[str, object]:
    """Family, country and region of every Learn article, read once."""
    if _related:
        return _related
    records = json.loads(DATA_PATH.read_text(encoding="utf-8"))["articles"]
    presets = json.loads(APP_CATALOG_PATH.read_text(encoding="utf-8"))["presets"]
    own = json.loads(LEARN_CARDS_PATH.read_text(encoding="utf-8"))["cards"]
    editorial = {e["path"]: e for e in json.loads(EDITORIAL_DATA_PATH.read_text(encoding="utf-8"))["articles"]}
    clusters = {c["path"]: c for c in json.loads(CLUSTER_DATA_PATH.read_text(encoding="utf-8"))["clusters"]}
    regions = json.loads(REGIONS_PATH.read_text(encoding="utf-8"))["regions"]
    region_of = {code: name for name, codes in regions.items() for code in codes}
    # Each region lists its countries roughly in geographic order.
    place_of = {code: place for codes in regions.values() for place, code in enumerate(codes)}
    info: dict[str, dict[str, object]] = {}
    for record in records:
        path = str(record["path"])
        if record.get("section") != "learn":
            continue
        family = flag = rank = None
        if record.get("app_preset"):
            preset = presets[record["app_preset"]]
            family, flag, rank = preset["family"], preset["flag"], preset["rank"]["en"]
        elif path in own:
            family, flag = own[path]["family"], own[path]["flag"]
        info[path] = {
            "family": family,
            "flag": flag,
            "jurisdiction": str(editorial.get(path, {}).get("jurisdiction", "")),
            "embedded": record.get("calculator") is not None,
            "pillar": clusters.get(path, {}).get("pillar"),
            "cluster": clusters.get(path, {}).get("cluster"),
            # The app's catalogue order, which puts the most used rules first.
            "rank": rank,
        }
    # A country is its flag; an article flagged EU for a national rule (Spain's
    # EU long-term residence) and a guide without a flag take the country its
    # jurisdiction names.
    country_of = {"Schengen Area": "EU"}
    for item in info.values():
        if item["flag"] and item["flag"] != "EU" and item["jurisdiction"] != "Multiple jurisdictions":
            country_of.setdefault(item["jurisdiction"], item["flag"])
    for item in info.values():
        item["country"] = country_of.get(item["jurisdiction"]) or item["flag"]
        item["region"] = region_of.get(str(item["country"]))
        item["place"] = place_of.get(str(item["country"]), 0)
    _related.update(info=info, guides=_hub_sections("learn-guides.html"), calculators=_hub_sections("learn-calculators.html"))
    return _related


def related_paths(path: str) -> list[str]:
    """The Learn pages most related to one, best first.

    Rule articles: the same country's other rules (the same kind of rule
    first), the calculator for the rule, the guide that explains how it
    counts, the country's guides and calculators, the topic overview, then the
    same kind of rule in the same region (regions.json, nearest first), and
    elsewhere only to reach four. Guides: the same country's pages, their section of the guides
    page, then their topic cluster when it is small. Calculator pages: their
    section of the calculators page, the country's pages, the topic guide.
    """
    index = _related_index()
    info: dict[str, dict[str, object]] = index["info"]  # type: ignore[assignment]
    me = info.get(path)
    if not me:
        return []
    out: list[str] = []

    def add(candidate: object) -> None:
        if candidate and candidate != path and candidate not in out:
            out.append(str(candidate))

    family, country = me["family"], me["country"]

    def ranked(paths: list[str]) -> list[str]:
        return sorted(paths, key=lambda p: (
            info[p]["family"] != family,
            FAMILY_ORDER.index(info[p]["family"]) if info[p]["family"] in FAMILY_ORDER else len(FAMILY_ORDER),
            p,
        ))

    cluster_size = Counter(i["cluster"] for i in info.values())

    def by_app_order(paths: object) -> list[str]:
        return sorted(paths, key=lambda p: (info[p]["rank"] is None, info[p]["rank"] or 0, p))  # type: ignore[arg-type, union-attr]
    same_country = ranked([p for p, i in info.items() if p != path and country and i["country"] == country and i["family"]])
    # The country's calculator first, then its guides.
    country_pages = sorted(
        (p for p, i in info.items() if p != path and country and i["country"] == country and not i["family"]),
        key=lambda p: (p not in CALCULATOR_PAGES, p),
    )
    if path in CALCULATOR_PAGES:
        for section in index["calculators"]:  # type: ignore[union-attr]
            if path in section:
                for candidate in section:
                    add(candidate)
        for candidate in same_country + country_pages:
            add(candidate)
        if path == "learn/183-day-rule-calculator.html":
            add(TOPIC_GUIDES["tax"])
            add(me["pillar"])
        elif path == "learn/schengen-calculator.html":
            add("learn/schengen-rolling-window-walkthrough.html")
    elif not family:
        for candidate in same_country + country_pages:
            add(candidate)
        for section in index["guides"]:  # type: ignore[union-attr]
            if path in section:
                for candidate in section:
                    add(candidate)
        if cluster_size[me["cluster"]] <= 10:
            add(me["pillar"])
            for candidate in sorted(p for p, i in info.items() if i["cluster"] == me["cluster"]):
                add(candidate)
    else:
        for candidate in same_country[:3]:
            add(candidate)
        if not me["embedded"]:
            if family == "tax" and country == "US":
                add("learn/substantial-presence-test-calculator.html")
            if family in ("tax", "usState"):
                add("learn/183-day-rule-calculator.html")
            elif country == "EU":
                add("learn/schengen-calculator.html")
            elif country == "GB" and family in ("residence", "citizenship"):
                add("learn/uk-ilr-absence-calculator.html")
        add("learn/schengen-rolling-window-walkthrough.html" if country == "EU" else TOPIC_GUIDES.get(str(family)))
        for candidate in country_pages:
            add(candidate)
        # A state's parent is the state directory: the tax pillar lists
        # countries only, and nothing else links the directory.
        add(US_STATE_HUB if family == "usState" else me["pillar"])
        neighbours = [p for p, i in info.items() if i["family"] == family and me["region"] and i["region"] == me["region"]]
        for candidate in sorted(by_app_order(neighbours), key=lambda p: abs(info[p]["place"] - me["place"])):  # type: ignore[operator]
            add(candidate)
        for candidate in by_app_order(p for p, i in info.items() if i["family"] == family):
            if len(out) >= 4:
                break
            add(candidate)
    return out[:RELATED_LIMIT]


def related_card(path: str, locale: dict[str, object], available: set[str], title: str) -> str:
    """A related page as a card with the article's own title and nothing under
    it: a guide or calculator keeps the icon or flag its hub page gives it, a
    rule article shows its flag, anything else a page icon."""
    slug = Path(path).stem
    for hub in ("learn-guides.html", "learn-calculators.html"):
        fragment = SOURCE_ROOT / str(locale.get("content_prefix", "content")) / "hubs" / hub
        if fragment.exists():
            found = re.search(r'<a class="rule-card[^"]*" href="[^"#]*/learn/' + re.escape(slug) + r'">.*?</a>', fragment.read_text(encoding="utf-8"), re.S)
            if found:
                return re.sub(r"<strong>.*?</strong>(<span>.*?</span>)?", lambda _: f"<strong>{html.escape(title)}</strong>", found.group(0), count=1, flags=re.S)
    href = html.escape(localized_route(route_for(path), locale, available), quote=True)
    flag = _related_index()["info"].get(path, {}).get("flag")  # type: ignore[union-attr]
    image = (
        f'<img class="rule-flag" src="/assets/flags/{str(flag).lower()}.png" alt="" width="36" height="25" loading="lazy" />'
        if flag else RELATED_ICON
    )
    return f'<a class="rule-card" href="{href}">{image}<span class="rule-text"><strong>{html.escape(title)}</strong></span></a>'


def english_h1(record: dict[str, object]) -> str:
    """The English page's visible title: the <h1> of its fragment, else its
    <title> without the site suffix."""
    content = record.get("content")
    if content and (SOURCE_ROOT / str(content)).exists():
        found = re.search(r"<h1[^>]*>(.*?)</h1>", (SOURCE_ROOT / str(content)).read_text(encoding="utf-8"), re.S)
        if found:
            return html.unescape(re.sub(r"<[^>]+>", "", found.group(1))).strip()
    return str(record["title"]).replace(" – AtlasDays Help Center", "").replace(" – AtlasDays", "")


# What Google shows of a title before cutting it off, in title_width units.
TITLE_WIDTH = 60
# The wider budget pages listed in title-exceptions.json keep until their entry
# expires, so their published titles do not change in the meantime.
EXCEPTED_TITLE_WIDTH = 65


def title_width(title: str) -> int:
    """Roughly what a title occupies in a search result: a CJK or Hangul
    character takes the room of two Latin ones."""
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in title)


@lru_cache(maxsize=1)
def title_exceptions() -> tuple[dict, ...]:
    if not TITLE_EXCEPTIONS_PATH.exists():
        return ()
    return tuple(json.loads(TITLE_EXCEPTIONS_PATH.read_text(encoding="utf-8")).get("exceptions", []))


def title_exception(path: str, code: str) -> dict | None:
    """The exceptions entry covering `path` in locale `code`, if any. An entry
    without `locales` covers every locale."""
    for entry in title_exceptions():
        if entry.get("path") == path and code in entry.get("locales", [code]):
            return entry
    return None


def title_limit(path: str, code: str) -> int:
    return EXCEPTED_TITLE_WIDTH if title_exception(path, code) else TITLE_WIDTH


def fitted_title(title: str, limit: int = TITLE_WIDTH) -> str:
    """The English <title> as published: the same brand-only-where-it-fits
    rule derive_record applies to translations. The registry keeps the full
    title, so translations stay pinned to it and nothing goes stale."""
    if title_width(title) <= limit:
        return title
    for suffix in (" – AtlasDays Help Center", " – AtlasDays"):
        if title.endswith(suffix):
            shorter = title.removesuffix(" Help Center")
            if suffix != " – AtlasDays" and title_width(shorter) <= limit:
                return shorter
            return title.removesuffix(suffix)
    return title


def title_budget(source: dict[str, object], code: str) -> int:
    """How long a translated title may be, the brand suffix included."""
    path = str(source.get("path", ""))
    if title_exception(path, code):
        return max(EXCEPTED_TITLE_WIDTH, len(fitted_title(str(source.get("title", "")), EXCEPTED_TITLE_WIDTH)))
    return TITLE_WIDTH


def translated_title(overlay: dict) -> str:
    return str(overlay.get("page_title") or overlay["headline"])


def check_title_widths(
    sources: dict[str, dict],
    translations: dict[str, dict[str, dict]],
    today: date,
) -> list[str]:
    """Learn titles wider than what Google shows, with the brand suffix dropped.

    A page under evaluation can be listed in title-exceptions.json with an
    expiry: it keeps its current title, suffix included, until then. Every
    entry fails the build once it expires, so the list cannot outlive the
    evaluations it exists for.
    """
    english = default_locale_code()
    problems: list[str] = []
    for entry in title_exceptions():
        try:
            expired = date.fromisoformat(str(entry.get("expires", ""))) < today
        except ValueError:
            problems.append(f"{entry.get('path')}: title exception has an invalid expires")
            continue
        if expired:
            problems.append(
                f"{entry.get('path')}: title exception expired on {entry['expires']}; "
                "fit its titles and remove it"
            )
    for path, source in sources.items():
        if not path.startswith("learn/"):
            continue
        candidates = [(english, str(source["title"]))]
        for code, overlays in translations.items():
            if code != english and path in overlays:
                candidates.append((code, translated_title(overlays[path])))
        candidates = [(code, re.sub(r"( – |｜)AtlasDays$", "", title)) for code, title in candidates]
        for code, title in candidates:
            width = title_width(title)
            if width > TITLE_WIDTH and not title_exception(path, code):
                problems.append(f"{code}: {path} title is {width} wide, over {TITLE_WIDTH}: {title}")
    return problems


def render_cluster_related(
    article: dict[str, object],
    locale: dict[str, object],
    translations: dict[str, dict[str, dict]],
) -> str:
    if article.get("section") != "learn":
        return ""
    source_path = str(article.get("social_source_path", article["path"]))
    article_data = json.loads(DATA_PATH.read_text(encoding="utf-8"))["articles"]
    hub_data = json.loads(HUB_DATA_PATH.read_text(encoding="utf-8"))["hubs"] if HUB_DATA_PATH.exists() else []
    titles = {item["path"]: english_h1(item) for item in article_data + hub_data}
    ordered = related_paths(source_path)
    code = str(locale["code"])
    available = {route_for(path) for path in translations.get(code, {})}
    if code != "en":
        # A page this locale has not translated yet (published English first,
        # or listed under `untranslated`) is not offered here in English.
        ordered = [path for path in ordered if path in translations.get(code, {})]
    cards = []
    for path in ordered:
        overlay = translations.get(code, {}).get(path)
        title = str(overlay["headline"]) if overlay else titles.get(path, "")
        if title:
            cards.append("        " + related_card(path, locale, available, title))
    if not cards:
        return ""
    identifier = "related-" + Path(source_path).stem
    return "\n".join(
        [
            f'    <nav class="related generated-related" aria-labelledby="{identifier}">',
            f'      <h2 id="{identifier}">{{{{t:related.heading}}}}</h2>',
            '      <div class="rule-cards">',
            *cards,
            "      </div>",
            "    </nav>",
        ]
    )


ENGLISH_HELP_SHOT = re.compile(
    r'^([ \t]*)<figure class="help-shot[^"]*"><img src="/assets/article-images/help/',
    re.MULTILINE,
)


def render_english_screenshot_note(
    content: str,
    article: dict[str, object],
    code: str,
    strings: dict[str, dict[str, str]],
) -> str:
    """Say once, above the first one, that a translated Help page shows
    English screenshots.

    A slot without a capture in the page's language falls back to the English
    file, so the picture names controls differently from the text around it.
    The note follows the image paths: it appears on a page with at least one
    English capture and goes when the last one is replaced.
    """
    if article.get("section") != "help" or code == default_locale_code():
        return content
    note = strings.get("help.screenshots_english", {}).get(code)
    match = ENGLISH_HELP_SHOT.search(content)
    if not note or not match:
        return content
    line = f'{match.group(1)}<p class="help-shot-note">{html.escape(note)}</p>\n'
    return content[: match.start()] + line + content[match.start() :]


def render_help_tail(
    article: dict[str, object],
    locale: dict[str, object],
    strings: dict[str, dict[str, str]],
) -> str:
    if article.get("section") != "help":
        return ""
    items = []
    for step in article.get("next_steps", []):
        items.append(
            "\n".join(
                [
                    f'        <li><a href="{html.escape(str(step["url"]))}">',
                    f'          <strong>{html.escape(str(step["title"]))}</strong>',
                    f'          <span>{html.escape(str(step["description"]))}</span>',
                    "        </a></li>",
                ]
            )
        )
    identifier = "next-" + Path(str(article["path"])).stem
    updated = html.escape(render_date(str(article["last_updated_iso"]), locale))
    # Resolved here rather than left as a marker: the sentence carries the date
    # inline, and every language places it differently.
    updated_line = str(strings["help.updated"][str(locale["code"])]).replace("{date}", updated)
    return "\n".join(
        [
            f'    <nav class="help-next" aria-labelledby="{identifier}">',
            f'      <h2 id="{identifier}">{{{{t:help.continue}}}}</h2>',
            "      <ul>",
            *items,
            "      </ul>",
            "    </nav>",
            '    <aside class="help-contact">',
            "      <h2>{{t:help.still_need}}</h2>",
            "      <p>{{t:help.contact_body}}</p>",
            "    </aside>",
            f'    <p class="help-updated">{updated_line}</p>',
        ]
    )


def validate_help_next_steps(articles: list[dict[str, object]]) -> None:
    help_articles = [article for article in articles if article.get("section") == "help"]
    routes = {"/" + str(article["path"]).removesuffix(".html") for article in help_articles}
    errors = []
    for article in help_articles:
        current = "/" + str(article["path"]).removesuffix(".html")
        steps = article.get("next_steps", [])
        if not 2 <= len(steps) <= 3:
            errors.append(f"{article['path']}: expected 2 or 3 next_steps")
            continue
        urls = [str(step.get("url", "")) for step in steps]
        if len(urls) != len(set(urls)):
            errors.append(f"{article['path']}: duplicate next_steps")
        if current in urls:
            errors.append(f"{article['path']}: next_steps contains a self-link")
        for url in urls:
            if url not in routes:
                errors.append(f"{article['path']}: missing next-step route {url}")
        for step in steps:
            if not step.get("title") or not step.get("description"):
                errors.append(f"{article['path']}: incomplete next-step metadata")
    if errors:
        raise SystemExit("Invalid Help next-step metadata:\n  " + "\n  ".join(errors))


# A translation record supplies prose and nothing else. Every structural field
# is derived from the English source, so a translation cannot introduce a URL,
# a canonical, or a JSON-LD graph, and validate_help_next_steps still guards
# the routes.
OVERLAY_FIELDS = {
    "source",
    "headline",
    "page_title",
    "description",
    "content",
    "next_steps",
    "screenshot_alt",
    "search_synonyms",
    "jsonld_replacements",
    "social_alt",
    "source_hash",
    "source_meta_hash",
    "translated_on",
    "stale_ack",
    "source_note",
}


def load_translations(locales: dict[str, dict]) -> dict[str, dict[str, dict]]:
    """Translation overlays per locale, keyed by the English source path."""
    loaded: dict[str, dict[str, dict]] = {}
    for code, locale in locales.items():
        relative = locale.get("articles")
        if not relative:
            continue
        path = SOURCE_ROOT / str(relative)
        if not path.exists():
            # A draft locale may point at a registry file that does not exist
            # yet (check_translations.py allows it too); a published locale
            # must have one.
            if locale.get("status") != "published":
                continue
            raise SystemExit(f"Locale {code!r} points at a missing registry: {relative}")
        data = json.loads(path.read_text(encoding="utf-8"))
        overlays: dict[str, dict] = {}
        for entry in (
            list(data.get("articles", []))
            + list(data.get("hubs", []))
            + list(data.get("pages", []))
        ):
            unknown = sorted(set(entry) - OVERLAY_FIELDS)
            if unknown:
                raise SystemExit(
                    f"{relative}: {entry.get('source')!r} sets derived field(s) {unknown}. "
                    "Those come from the English record."
                )
            overlays[str(entry["source"])] = entry
        loaded[code] = overlays
    return loaded


def check_translation_freshness(
    code: str,
    overlays: dict[str, dict],
    sources: dict[str, dict],
    today: date,
) -> list[str]:
    """English edits that have not reached their translation yet.

    `stale_ack` lets an English edit land before its retranslation: it carries
    the new hash, a reason, and an expiry, and is a warning until that date and
    an error after it. Same shape as editorial-overdue.
    """
    problems: list[str] = []
    for source_path in sorted(overlays):
        overlay = overlays[source_path]
        source = sources.get(source_path)
        if source is None:
            problems.append(f"{code}: {source_path} has no English source record")
            continue
        fragment = (SOURCE_ROOT / str(source["content"])).read_text(encoding="utf-8")
        expected = {"source_hash": source_hash(fragment), "source_meta_hash": meta_hash(source)}
        acknowledged = overlay.get("stale_ack") or {}
        for field, current in expected.items():
            recorded = str(overlay.get(field, ""))
            if recorded == current:
                continue
            if str(acknowledged.get(field, acknowledged.get("source_hash", ""))) == current:
                expires = str(acknowledged.get("expires", ""))
                try:
                    if date.fromisoformat(expires) >= today:
                        continue
                except ValueError:
                    problems.append(f"{code}: {source_path} stale_ack has an invalid expires {expires!r}")
                    continue
                problems.append(
                    f"{code}: {source_path} stale_ack expired on {expires}; retranslate it"
                )
                continue
            problems.append(
                f"{code}: {source_path} is stale ({field}). English is {current}, "
                f"translation recorded {recorded or 'nothing'}"
            )
    return problems


def localize_url(url: str, locale: dict, available: set[str]) -> str:
    """Re-point an absolute site URL at the locale's copy, when one exists.

    Asset URLs survive untouched because they are never in `available`.
    """
    if not url.startswith(SITE_URL):
        return url
    route = url[len(SITE_URL):] or "/"
    return SITE_URL + localized_route(route, locale, available)


FAQ_PAIR = re.compile(r"<h3\b[^>]*>((?:(?!</h3>).)*)</h3>\s*<p\b[^>]*>(.*?)</p>", re.DOTALL)
MARKUP = re.compile(r"<[^>]+>")


def faq_pairs(fragment: str) -> list[tuple[str, str]]:
    """Every `<h3>` question and the `<p>` answer under it, in document order."""
    return [
        (" ".join(MARKUP.sub("", q).split()), " ".join(MARKUP.sub("", a).split()))
        for q, a in FAQ_PAIR.findall(fragment)
    ]


def faq_strings(graph: object) -> list[str]:
    """Every question and answer in a `FAQPage` graph, in order."""
    if not isinstance(graph, dict) or graph.get("@type") != "FAQPage":
        return []
    out: list[str] = []
    for question in graph.get("mainEntity", []):
        if not isinstance(question, dict):
            continue
        out.append(str(question.get("name", "")))
        answer = question.get("acceptedAnswer")
        if isinstance(answer, dict):
            out.append(str(answer.get("text", "")))
    return [text for text in out if text]


def derived_faq_replacements(overlay: dict, source: dict, label: str) -> dict[str, str]:
    """Localized FAQ strings lifted out of the translated fragment.

    The visible FAQ and the `FAQPage` graph are the same content, so the graph
    is derived from the translated fragment rather than supplied a second time
    in the overlay.

    Positional, because the question text is exactly what changed. That is only
    safe while the two fragments have the same shape, so a mismatch raises
    instead of emitting a graph that is half translated.
    """
    english = faq_pairs((SOURCE_ROOT / str(source["content"])).read_text(encoding="utf-8"))
    if not english:
        return {}
    translated = faq_pairs((SOURCE_ROOT / str(overlay["content"])).read_text(encoding="utf-8"))
    if len(translated) != len(english):
        raise SystemExit(
            f"{label}: {len(english)} question-and-answer blocks in English, "
            f"{len(translated)} in the translation; the FAQ graph cannot be derived"
        )
    pairs: dict[str, str] = {}
    for (en_q, en_a), (loc_q, loc_a) in zip(english, translated):
        pairs[en_q] = loc_q
        pairs[en_a] = loc_a
    return pairs


def translate_jsonld(
    raw: str,
    overlay: dict,
    source: dict,
    locale: dict,
    available: set[str],
    strings: dict[str, dict[str, str]],
) -> str:
    """Rebuild a JSON-LD block in the target locale.

    Rewritten from the parsed English graph rather than hand-authored, so a
    translation cannot change its structure (a mistyped @type, say).
    """
    code = str(locale["code"])
    own_route = SITE_URL + localized_route(route_for(str(source["path"])), locale, available)
    # Every hub a breadcrumb can point at. The name is localized even when the
    # URL still resolves to English, because it has to match the visible
    # breadcrumb.
    hub_routes = {
        SITE_URL + localized_route(route, locale, available): key
        for route, key in (
            ("/help/", "nav.help"),
            ("/learn/", "nav.learn"),
            ("/learn/guides", "nav.guides"),
            ("/learn/calculators", "nav.calculators"),
        )
    }
    # A use-case page's crumb is its short nav label, not its long headline.
    use_case_routes = {
        SITE_URL + localized_route(route, locale, available): key
        for route, key in USE_CASE_CRUMBS
    }
    graph = json.loads(raw)
    label = f"{code}/{source['path']}"
    # The English headline is the page title without its " – AtlasDays" suffix;
    # each JSON-LD block is rewritten on its own, so it cannot come from the graph.
    english_headline = str(source.get("title", "")).rsplit(" – ", 1)[0]
    # Derived first, so an explicit `jsonld_replacements` entry still wins: the
    # homepage sets strings that are not FAQ prose, and any article can override
    # a derived pair without giving up the derivation for the rest.
    replacements = {
        **derived_faq_replacements(overlay, source, label),
        **{
            str(key): str(value)
            for key, value in dict(overlay.get("jsonld_replacements", {})).items()
        },
    }

    def walk(node: object) -> object:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        out: dict[str, object] = {}
        for key, value in node.items():
            if key in {"headline", "name"} and node.get("@type") != "ListItem":
                # A name that is the page's own English headline (a calculator's
                # WebApplication) takes the translated headline, like `headline`.
                # The brand is a name, never a headline to translate: the
                # homepage title leads with it, so it can look like one.
                out[key] = (
                    str(overlay["headline"])
                    if key == "headline" or (str(value) == english_headline and str(value) != "AtlasDays")
                    else replacements.get(str(value), value)
                )
            elif key == "description":
                out[key] = replacements.get(str(value), str(overlay["description"]))
            elif key == "text" and isinstance(value, str):
                out[key] = replacements.get(value, value)
            elif key in {"url", "item"} and isinstance(value, str):
                out[key] = localize_url(value, locale, available)
            else:
                out[key] = walk(value)
        if out.get("@type") == "ListItem":
            item = str(out.get("item", ""))
            if item in use_case_routes:
                out["name"] = str(strings[use_case_routes[item]][code])
            elif item == own_route:
                out["name"] = str(overlay["headline"])
            elif item in hub_routes:
                out["name"] = str(strings[hub_routes[item]][code])
        if out.get("@type") == "Article":
            out["inLanguage"] = code
        return out

    rendered = walk(graph)
    # An unreplaced key leaves English in the graph while the page still builds
    # and reads correctly, so it is checked here. Pages whose FAQ graph is still
    # English are listed in `faq_graph_english` and checked both ways: a page
    # not on the list may not leave English, and a page on the list must still
    # leave some, so a stale entry fails. Same contract as `untranslated`.
    if code != default_locale_code() and faq_strings(graph):
        english = set(faq_strings(graph))
        stranded = [
            text
            for text in faq_strings(rendered)
            if text in english and replacements.get(text) != text
        ]
        known = str(source["path"]) in set(locale.get("faq_graph_english", []))
        if stranded and not known:
            raise SystemExit(
                f"{label}: FAQ structured data is still English after translation: "
                f"{stranded[0]!r}. Add the localized question and answer to this "
                "overlay's jsonld_replacements."
            )
        if known and not stranded:
            raise SystemExit(
                f"{label}: listed in faq_graph_english for {code}, but its FAQ graph "
                "is fully translated. Remove the entry."
            )
    return json.dumps(rendered, indent=2, ensure_ascii=False)


def derive_record(
    overlay: dict,
    source: dict,
    locale: dict,
    locales: dict[str, dict],
    translations: dict[str, dict[str, dict]],
    available: set[str],
    strings: dict[str, dict[str, str]],
    *,
    kind: str,
) -> dict[str, object]:
    """A full page record for `source` in `locale`, from prose plus derivation."""
    code = str(locale["code"])
    source_path = str(source["path"])
    record = dict(source)
    record["path"] = f"{code}/{source_path}"
    # og:image has no localized card yet, so the social lookup must still find
    # the English one by the path it was generated for.
    record["social_source_path"] = source_path
    record["content"] = str(overlay["content"])
    if "source_note" in overlay:
        record["source_note"] = str(overlay["source_note"])

    # The suffix follows the section, not the template: a Learn article is not
    # a Help page.
    suffix_key = (
        "site.title_suffix_help"
        if kind == "article" and str(source.get("section", "")) == "help"
        else "site.title_suffix"
    )
    # Search words first, the brand only where it fits: Google shows the site
    # name on its own line, so the " – AtlasDays" suffix
    # is added only while the title stays within what Google shows, never at
    # the cost of a search word. A title written with the suffix gets the same
    # rule; one that names AtlasDays elsewhere (the homepage leads with it) is
    # left as written.
    suffix = f"{locale['title_separator']}{strings[suffix_key][code]}"
    title = translated_title(overlay).removesuffix(suffix)
    if "AtlasDays" not in title and title_width(title + suffix) <= title_budget(source, code):
        title += suffix
    description = str(overlay["description"])
    record["title"] = title
    record["social_alt"] = str(
        overlay.get("social_alt")
        or strings["social.card_alt"][code].format(title=str(overlay["headline"]))
    )

    meta: list[dict[str, str]] = []
    for attrs in source.get("meta", []):
        entry = dict(attrs)
        key = entry.get("property") or entry.get("name")
        content = str(entry.get("content", ""))
        if key in {"description", "og:description", "twitter:description"}:
            content = description
        elif key in {"og:title", "twitter:title"}:
            content = title
        elif str(entry.get("http-equiv", "")).lower() == "refresh":
            content = re.sub(
                r"(?i)(url=)(/[^; ]*)",
                lambda match: match.group(1) + localized_route(match.group(2), locale, available),
                content,
            )
        else:
            content = localize_url(content, locale, available)
        entry["content"] = content
        meta.append(entry)
    meta.append({"property": "og:locale", "content": str(locale["og_locale"])})
    if locale.get("status") != "published":
        # A draft locale builds and previews but must not be indexed or appear
        # in the sitemap. noindex is what keeps the audit's sitemap agreement
        # check honest while a new language is still being verified.
        meta.append({"name": "robots", "content": "noindex, nofollow"})
    elif is_noindex(f"{code}/{source_path}"):
        # Served and linked, but kept out of Google. The tag is addressed to
        # Googlebot alone, so other search engines keep indexing the page.
        meta.append({"name": "googlebot", "content": "noindex, follow"})
    record["meta"] = meta

    links = [
        {**link, "href": localize_url(str(link.get("href", "")), locale, available)}
        for link in source.get("links", [])
    ]
    # A draft locale emits no alternate set at all. `alternate_links` lists only
    # published locales, so a draft page would otherwise advertise en and nl
    # while omitting itself, and the published pages would not point back: a
    # one-way hreflang cluster.
    # A noindex page emits none either: it is not a member of the set its
    # siblings advertise.
    record["links"] = links + (
        alternate_links(source_path, locales, translations, indexed_only=True)
        if source.get("locale_alternates") is not False
        and locale.get("status") == "published"
        and not is_noindex(f"{code}/{source_path}")
        else []
    )

    record["jsonld"] = [
        translate_jsonld(str(raw), overlay, source, locale, available, strings)
        for raw in source.get("jsonld", [])
    ]

    if source.get("next_steps"):
        # URLs come from the already-validated English record, so a translation
        # cannot point at a page that does not exist.
        labels = list(overlay.get("next_steps", []))
        if len(labels) != len(source["next_steps"]):
            raise SystemExit(
                f"{record['path']}: next_steps has {len(labels)} entries, "
                f"English has {len(source['next_steps'])}"
            )
        record["next_steps"] = [
            {
                "url": localized_route(str(step["url"]), locale, available),
                "title": str(label["title"]),
                "description": str(label["description"]),
            }
            for step, label in zip(source["next_steps"], labels)
        ]

    if source.get("screenshot_slots"):
        alts = overlay.get("screenshot_alt", {})
        record["screenshot_slots"] = [
            {**slot, "alt": str(alts.get(str(slot["key"]), slot.get("alt", "")))}
            for slot in source["screenshot_slots"]
        ]

    if overlay.get("search_synonyms"):
        # English aliases stay: they are how a Japanese reader who knows the
        # English term on their paperwork still finds the page.
        record["search_synonyms"] = list(source.get("search_synonyms", [])) + list(
            overlay["search_synonyms"]
        )
    return record


def alternate_links(
    source_path: str,
    locales: dict[str, dict],
    translations: dict[str, dict[str, dict]],
    *,
    indexed_only: bool = False,
) -> list[dict[str, str]]:
    """The reciprocal hreflang set for one page, in every locale that has it.

    Emitted identically on both sides, because Google discards a set whose
    members do not point back at each other. A page with no translation gets
    nothing. `indexed_only` drops the translations listed in noindex.json: the
    page head uses it, while the language menu and the `?lang=` redirect list
    every translation a reader can open.
    """
    default_code = default_locale_code()
    members: list[tuple[dict, str]] = []
    for code, locale in locales.items():
        if locale.get("status") != "published":
            continue
        if code != default_code and source_path not in translations.get(code, {}):
            continue
        if indexed_only and is_noindex(f"{code}/{source_path}"):
            continue
        route = f"/{code}{route_for(source_path)}" if code != default_code else route_for(source_path)
        members.append((locale, route))
    if len(members) < 2:
        return []
    links = [
        {"rel": "alternate", "hreflang": str(locale["hreflang"]), "href": SITE_URL + route}
        for locale, route in members
    ]
    fallback = next((route for locale, route in members if locale.get("x_default")), None)
    if fallback:
        links.append({"rel": "alternate", "hreflang": "x-default", "href": SITE_URL + fallback})
    return links


def render_language_switcher(
    source_path: str,
    locales: dict[str, dict],
    translations: dict[str, dict[str, dict]],
    current: str,
    strings: dict[str, dict[str, str]],
    *,
    indent: str = "        ",
) -> str:
    """A compact menu of this page's available languages.

    Every page already knows its alternates because it emits hreflang for them,
    so the menu is built from those same links: crawlable, no flash, and correct
    with JavaScript off. One disclosure stays the same width however many
    languages there are.
    """
    available = []
    for link in alternate_links(source_path, locales, translations):
        code = str(link["hreflang"])
        if code == "x-default":
            continue
        locale = locales.get(code)
        if locale:
            available.append((locale, str(link["href"])))
    available.sort(
        key=lambda item: (
            str(
                item[0].get("language_menu_english_name")
                or item[0].get("english_name", item[0]["native_name"])
            ).casefold(),
            str(item[0]["code"]),
        )
    )
    if len(available) < 2:
        return ""
    label = html.escape(str(strings["a11y.language"][current]))
    current_locale = locales[current]
    rows = []
    for locale, url in available:
        name = html.escape(str(locale["native_name"]))
        english_name = html.escape(
            str(
                locale.get("language_menu_english_name")
                or locale.get("english_name", locale["native_name"])
            )
        )
        code = str(locale["code"])
        secondary_name = (
            f'<span class="lang-switch-english" lang="en">{english_name}</span>'
            if english_name.casefold() != name.casefold()
            else ""
        )
        names = (
            f'<span class="lang-switch-label"><span class="lang-switch-native">{name}</span>'
            f'{secondary_name}</span>'
        )
        check = (
            '<svg class="lang-switch-check" width="15" height="15" viewBox="0 0 24 24" '
            'fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true">'
            '<path d="m5 12 4 4L19 6"/></svg>'
        )
        if code == current:
            rows.append(
                f'<span class="lang-switch-option is-current" lang="{code}" '
                f'aria-current="true">{check}{names}</span>'
            )
        else:
            rows.append(
                f'<a class="lang-switch-option" href="{html.escape(url[len(SITE_URL):])}" '
                f'lang="{code}" hreflang="{locale["hreflang"]}">'
                f'<span class="lang-switch-check" aria-hidden="true"></span>{names}</a>'
            )
    current_name = html.escape(str(current_locale["native_name"]))
    globe = (
        '<svg class="lang-switch-globe" width="16" height="16" viewBox="0 0 24 24" '
        'fill="none" stroke="currentColor" stroke-width="1.9" aria-hidden="true">'
        '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>'
    )
    caret = (
        '<svg class="lang-switch-caret" width="12" height="12" viewBox="0 0 24 24" '
        'fill="none" stroke="currentColor" stroke-width="2.5" aria-hidden="true">'
        '<path d="m6 9 6 6 6-6"/></svg>'
    )
    # Carries its own leading newline and indentation so a page without
    # alternates renders its surrounding header unchanged.
    return (
        f'\n{indent}<details class="lang-switch">'
        f'<summary aria-label="{label}" title="{label}">{globe}'
        f'<span class="lang-switch-current">{current_name}</span>{caret}</summary>'
        f'<nav class="lang-switch-panel" aria-label="{label}">{"".join(rows)}</nav>'
        '</details>'
    )


SOURCE_MARKER = re.compile(r"\{\{source:(\d+)\}\}")
FACTBOX_PATTERN = re.compile(
    r'(<div class="factbox">\s*<dl>)(.*?)(</dl>\s*</div>)', re.DOTALL
)
LEGAL_BASIS_PATTERN = re.compile(
    r'(<div class="legal-basis">\s*<dt>.*?</dt>\s*<dd>)(.*?)(</dd>\s*</div>)',
    re.DOTALL,
)


def official_source_urls(article: dict[str, object]) -> list[str]:
    urls: list[str] = []
    for source in article.get("sources", []):
        if not isinstance(source, dict) or not source.get("url"):
            raise SystemExit(f"Invalid official source metadata: {article['path']}")
        urls.append(str(source["url"]))
    return urls


def hydrate_source_note(note: str, article: dict[str, object]) -> str:
    urls = official_source_urls(article)

    def replace(match: re.Match[str]) -> str:
        index = int(match.group(1))
        if index >= len(urls):
            raise SystemExit(
                f"Official source marker {index} is out of range: {article['path']}"
            )
        return html.escape(urls[index], quote=True)

    rendered = SOURCE_MARKER.sub(replace, note)
    if "{{source:" in rendered:
        raise SystemExit(f"Unresolved official source marker: {article['path']}")
    return rendered


def render_factbox_legal_basis(
    content: str,
    article: dict[str, object],
) -> str:
    """Add the source-owned legal-basis row when the fragment lacks one.

    The row names the statute without linking it: the factbox sits above the
    fold, and a link there would be the earliest way off the page, ahead of the
    download CTA. Pages that show this row link their official sources further
    down, in prose or in the Official source card.
    """
    if article.get("section") != "learn" or 'class="factbox"' not in content:
        return content
    if LEGAL_BASIS_PATTERN.search(content):
        return content
    citation = article.get("legal_basis")
    if not citation:
        return content

    def update_factbox(match: re.Match[str]) -> str:
        body = match.group(2).rstrip() + (
            '\n        <div class="legal-basis"><dt>{{t:learn.legal_basis}}</dt>'
            f'<dd>{html.escape(str(citation))}</dd></div>\n      '
        )
        return match.group(1) + body + match.group(3)

    return FACTBOX_PATTERN.sub(update_factbox, content, count=1)


def render_learn_trust(
    content: str,
    article: dict[str, object],
    locale: dict[str, object],
    strings: dict[str, dict[str, str]],
) -> str:
    """Close Learn with the source citation, then the advice boundary as prose.

    The citation is a card because the reader may want to follow it. The
    advice boundary is the same sentence on every Learn page, so it follows the
    card as a plain paragraph with a bold lead-in.
    """
    if article.get("section") != "learn":
        return content
    code = str(locale["code"])
    body = html.escape(str(strings["learn.disclaimer"][code]))
    if not re.search(r'<p class="verified">.*?</p>', content, flags=re.DOTALL):
        raise SystemExit(f"Learn article has no verified marker: {article['path']}")
    note = str(article.get("source_note", "")).strip()
    source_block = ""
    if note:
        source_count = len({match.group(1) for match in SOURCE_MARKER.finditer(note)})
        label_key = "learn.official_sources" if source_count > 1 else "learn.official_source"
        label = html.escape(str(strings[label_key][code]))
        source_block = (
            '\n\n    <aside class="article-trust">'
            '\n      <section class="article-trust-item article-source" aria-labelledby="official-source-heading">'
            '\n        <span class="article-trust-icon" aria-hidden="true">'
            '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8">'
            '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21.5z"/>'
            '<path d="M4 5.5v16M8 7h8M8 11h7"/></svg></span>'
            f'\n        <div><h2 id="official-source-heading">{label}</h2>'
            f'\n          <p class="source-line">{hydrate_source_note(note, article)}</p></div>'
            '\n      </section>'
            '\n    </aside>'
        )
    # The colon is locale typography, not translated copy: Japanese takes the
    # full-width colon and French a nonbreaking space before it, so it comes
    # from locales.json rather than being appended as ":" in code.
    colon = str(locale["label_colon"])
    context_label = html.escape(str(strings["learn.context_label"][code]) + colon)
    # A full-width colon already carries its own trailing space in the glyph,
    # so Japanese takes no space after it. Every half-width colon does.
    gap = "" if colon == "：" else " "
    # A page that reuses licensed material names it on a second line here.
    credit = str(article.get("credit_line", "")).strip()
    credit_line = f"<br />{credit}" if credit else ""
    return content.rstrip() + source_block + (
        f'\n\n    <p class="learn-disclaimer"><strong>{context_label}</strong>{gap}{body}{credit_line}</p>\n'
    )


def render_locale_routing(
    source_path: str,
    locales: dict[str, dict],
    translations: dict[str, dict[str, dict]],
    current: str,
    strings: dict[str, dict[str, str]],
    prefix: str,
) -> str:
    """This page's other languages, as data the page can route on.

    The AtlasDays app deep-links into Learn articles with URLs frozen into
    App Store builds, so the app cannot be taught new per-language links: it
    appends `?lang=<its interface language>` to the one URL it already has and
    the page decides. The map is generated, so a locale that has not
    translated this article simply has no entry and the reader stays on
    English. A 404 is not reachable from here.

    Only published locales appear, which is the same rule hreflang and the
    switcher use. A draft locale is not somewhere to send a reader.

    The redirect fires on an explicit `?lang=` and nothing else, on every page
    including the homepage. Redirecting on `navigator.language` would take a
    reader who searched in English off the page they chose, and Google advises
    against it. That case gets the offer banner in locale-route.js instead,
    which suggests and never moves.
    """
    entries: dict[str, dict[str, str]] = {}
    for link in alternate_links(source_path, locales, translations):
        code = str(link["hreflang"])
        if code in {"x-default", current}:
            continue
        locale = locales.get(code)
        if not locale:
            continue
        entries[code] = {
            "url": str(link["href"])[len(SITE_URL):],
            "label": str(strings["locale.offer"][code]),
            "dismiss": str(strings["locale.dismiss"][code]),
        }
    if not entries:
        return ""
    payload = json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
    return (
        # Script-aware resolution, inlined because it runs before paint. A plain
        # split('-')[0] breaks on a script subtag: zh-Hant would miss its own
        # tag, and a bare `zh` (which Intl maximizes to Hans) would hit it.
        f"\n  <script>window.AtlasDaysPageLocales={payload};"
        # Exposed because locale-route.js needs the same answer over the same
        # map. Inlined because the redirect below runs before paint;
        # locale-route.js is deferred, so it always sees this.
        "window.AtlasDaysMatchLocale=function(tag,m){"
        "var w=String(tag||'').trim().replace(/_/g,'-').toLowerCase(),c;if(!w)return '';"
        "for(c in m)if(c.toLowerCase()===w)return c;"
        "var s=function(t){try{return new Intl.Locale(t).maximize().script||''}"
        "catch(err){return null}},b=w.split('-')[0],x=s(w);"
        "for(c in m){if(c.toLowerCase().split('-')[0]!==b)continue;"
        "if(x===null){if(c.indexOf('-')<0)return c;continue}"
        "if(s(c)===x)return c}"
        "return ''};"
        "(function(){var q=new URLSearchParams(location.search).get('lang');if(!q)return;"
        "var m=window.AtlasDaysPageLocales,e=m[window.AtlasDaysMatchLocale(q,m)];"
        "if(e&&e.url!==location.pathname)location.replace(e.url+location.search+location.hash)})()</script>"
        f'\n  <script defer src="{prefix}assets/js/locale-route.js?v=20260830c"></script>'
    )


def optional_block(value: object) -> str:
    text = str(value or "").rstrip()
    return "\n" + text if text else ""


# A country article can embed the 183-day calculator, preset to its own rule.
# The article's record says `"calculator": {}` (optionally with `settings`,
# e.g. {"nights": true} for a country that counts midnights); the preset comes
# from its `residency` data, so the rule is written down once. The article
# itself decides where: its fragment carries a heading, an intro sentence and
# `<div class="calculator-slot" data-calculator></div>`, so placement and
# context are written, and translated, per article. The markup, strings and
# dialog are copied from the same locale's calculator page, so an embed is
# translated wherever that page is, and the page's own scripts and styles are
# reused at their current stamps.
CALCULATOR_PAGE = "learn/183-day-rule-calculator.html"
_calculator_assets: dict[str, object] = {}


# The rule plug-ins an article can embed (article record: "calculator":
# {"rule": ..., "settings": ..., "lock": [...], "link": ..., "offer": ...}, with
# "offer" only where the article has no app_preset to offer; the 183-day rule
# needs only {}, its preset comes from the record's residency). An embed on a
# rule with its own calculator page borrows that page's labels in each
# locale; the others borrow the shared ones from the 183-day page and bring
# the rest in a <script type="application/json" data-cal-strings> inside the
# article's calculator slot.
CALCULATOR_RULES = {
    "days183": {"script": "days-183.js", "page": "learn/183-day-rule-calculator.html"},
    "dayCount": {"script": "day-count.js", "page": "learn/day-count-calculator.html", "version": "20261120a"},
    "schengen": {"script": "schengen.js", "page": "learn/schengen-calculator.html"},
    "ukIlr": {"script": "uk-ilr.js", "page": "learn/uk-ilr-absence-calculator.html"},
    "presence": {"script": "presence.js", "version": "20261028a"},
    "spt": {"script": "spt.js", "version": "20261028a"},
    "multiYear": {"script": "multi-year.js", "version": "20261215a"},
    "ukSrt": {"script": "uk-srt.js", "version": "20261114a"},
    "feie": {"script": "feie.js", "version": "20261115a"},
}
SHARED_CALCULATOR_STRINGS = {
    "hintEnd", "hintSelected", "pending", "empty", "deleteTrip", "country", "addCountry", "noMatch",
    "goal", "goalStay", "goalReach", "year", "starts", "tripDays", "remaining", "atLimit", "needed",
    "reachedTarget", "overBy",
}


def calculator_assets(rule: str = "days183") -> dict[str, str]:
    """The 183-day page's styles and scripts, with the rule's own script."""
    if not _calculator_assets:
        records = json.loads(DATA_PATH.read_text(encoding="utf-8"))["articles"]
        _calculator_assets["records"] = {str(record["path"]): record for record in records}
    records = _calculator_assets["records"]
    page = records[CALCULATOR_PAGE]
    scripts = str(page.get("page_scripts", ""))
    if rule != "days183":
        spec = CALCULATOR_RULES[rule]
        version = spec.get("version")
        if not version:
            own = re.search(re.escape(spec["script"]) + r"\?v=(\w+)", str(records[spec["page"]].get("page_scripts", "")))
            version = own.group(1)
        if rule == "dayCount":
            # The personal counter reuses the existing presence arithmetic.
            scripts = str(records[spec["page"]]["page_scripts"])
        else:
            scripts = re.sub(r"rules/days-183\.js\?v=\w+", f"rules/{spec['script']}?v={version}", scripts)
    return {"head_extra": str(page.get("head_extra", "")), "page_scripts": scripts}


def calculator_rule(article: dict[str, object]) -> str:
    return str(dict(article.get("calculator") or {}).get("rule", "days183"))


def calculator_preset(article: dict[str, object]) -> dict[str, object]:
    residency = dict(article.get("residency") or {})
    match = re.match(r"\s*(>|≥)\s*(\d+)", str(residency.get("threshold", "")))
    window = {"calendar": "calendar", "rolling": "rolling"}.get(str(residency.get("window", "")))
    if not match or not window or not residency.get("code"):
        raise SystemExit(f"{article['path']}: calculator needs residency code, a > or ≥ threshold, and a calendar or rolling window")
    number = int(match.group(2))
    settings = {
        "country": str(residency["code"]).upper(),
        "goal": "stay",
        "periodType": window,
        "limit": number,
        "residentAt": number + 1 if match.group(1) == ">" else number,
    }
    settings.update(dict(dict(article["calculator"]).get("settings", {})))
    # A country that counts only days with an overnight stay (Portugal): the
    # rule needs the country the setting belongs to.
    if settings.get("overnight") is True:
        settings["overnight"] = settings["country"]
    if residency.get("majorityOfYear"):
        settings["majorityOfYear"] = settings["country"]
    return {"settings": settings, "lock": ["country", "goal", "periodType", "limitInput"], "link": f"183-{residency['code']}"}


def calculator_link_query(article: dict[str, object]) -> str:
    """The query that opens the 183-day calculator set to an article's rule.

    A country article's link to the calculator carries its country, window and
    exact threshold, so the reader lands on a calculator already set up, and an
    import from it reports `183-<code>` (assets/js/rules/days-183.js fromQuery).
    Empty when the record's rule is not one the calculator models.
    """
    residency = dict(article.get("residency") or {})
    code = str(residency.get("code", ""))
    # "> 183 days", "≥ 183 days", or a bare "183 days …", which means 183 or more.
    match = re.match(r"\s*(>|≥)?\s*(\d+) days", str(residency.get("threshold", "")))
    if not match or not re.fullmatch(r"[a-z]{2}", code):
        return ""
    window = str(residency.get("window", ""))
    params = {"calendar": "period=calendar", "rolling": "period=rolling"}.get(window)
    if window == "income":
        start = str(residency.get("taxYearStart", ""))
        if not re.fullmatch(r"\d\d-\d\d", start):
            raise SystemExit(f"{article['path']}: an income-year rule needs residency.taxYearStart (MM-DD) for its calculator link")
        params = f"period=tax&start={start}"
    if not params:
        return ""
    number = int(match.group(2))
    resident = number + 1 if match.group(1) == ">" else number
    limit = "" if number == 183 else f"&limit={number}"
    overnight = "&overnight=1" if dict(dict(article.get("calculator") or {}).get("settings", {})).get("overnight") else ""
    majority = "&majority=1" if residency.get("majorityOfYear") else ""
    return f"?country={code.upper()}&{params}&resident={resident}{limit}{overnight}{majority}"


def render_calculator_offers(content: str, source_path: str) -> str:
    """The 183-day page's country presets, by country code: the preset the
    app offers after an import while the page still has the setup a country
    article's link gave it (days-183.js trackerOffer). `source_path` is the
    English page's, so every locale's copy gets them."""
    if source_path != CALCULATOR_PAGE:
        return content
    records = json.loads(DATA_PATH.read_text(encoding="utf-8"))["articles"]
    # The standalone calculator can also be opened from a guide. Do not send
    # a preset that the released app cannot open through this second route.
    held = json.loads((SOURCE_ROOT / "data/calculator-handoffs.json").read_text())["held_presets"]
    offers = {
        str(record["residency"]["code"]).upper(): str(record["app_preset"])
        for record in records
        if record.get("app_preset") and record["app_preset"] not in held and calculator_link_query(record)
    }
    encoded = html.escape(json.dumps(dict(sorted(offers.items())), separators=(",", ":")), quote=True)
    marker = 'data-day-calendar="days183"'
    if content.count(marker) != 1:
        raise SystemExit(f"{CALCULATOR_PAGE}: needs exactly one {marker} for its country presets")
    return content.replace(marker, f'{marker} data-cal-offers="{encoded}"', 1)


def link_calculator_to_rule(content: str, article: dict[str, object]) -> str:
    query = calculator_link_query(article)
    if not query:
        return content
    pattern = re.compile(r'href="((?:/[A-Za-z-]+)?/learn/183-day-rule-calculator)"')
    return pattern.sub(lambda m: f'href="{m.group(1)}{html.escape(query, quote=True)}"', content)


def mark_calculator_callout(content: str, article: dict[str, object]) -> str:
    """Give the paragraph that links a calculator the `calc-callout` class.

    A plain <p> in a Learn article that links a standalone day
    calculator is the reader's way to count their own dates, so it is set off
    as the article's one blue callout (assets/css/article-components.css).
    """
    if article.get("section") != "learn":
        return content
    pattern = re.compile(r'<p>(?=(?:(?!</p>).)*href="(?:/[A-Za-z-]+)?/learn/(?:183-day-rule|schengen|uk-ilr-absence|substantial-presence-test|uk-srt|us-feie|turkiye-90-180|new-zealand-citizenship|uk-citizenship-absence)-calculator[?"])', re.S)
    return pattern.sub('<p class="calc-callout">', content, count=1)


# The inline list (phones and tablets) only earns its place above a long
# article; the sidebar on wide screens sits in empty margin, so every Learn
# and Help article with sections gets it.
TOC_MIN_SECTIONS = 7
TOC_SIDE_MIN_SECTIONS = 2

# Marks the section being read in the wide-screen sidebar.
TOC_SIDE_SCRIPT = (
    "<script>(function(){var a=[].slice.call(document.currentScript.previousElementSibling.querySelectorAll('a'));"
    # The headings come after this script, so they are looked up on each pass.
    "function on(){var y=innerHeight*0.3,c=0;a.forEach(function(l,i){var e=document.getElementById(l.hash.slice(1));if(e&&e.getBoundingClientRect().top<y)c=i});"
    "a.forEach(function(l,i){if(i===c)l.setAttribute('aria-current','true');else l.removeAttribute('aria-current')})}"
    "addEventListener('scroll',on,{passive:true});on()})();</script>"
)
# Opens the inline list on tablets; it stays a one-line <details> on phones.
TOC_SCRIPT = (
    "<script>(function(){var t=document.currentScript.previousElementSibling;"
    "if(matchMedia('(min-width: 760px)').matches)t.open=true})();</script>"
)


def render_toc(content: str, article: dict[str, object]) -> str:
    """"On this page" for a Learn or Help article, or a page whose record sets "toc".

    Sections are the <h2>s outside the closing app box and the build's source
    panel; each gets an id from its text if it has none. Wide screens get a
    sticky sidebar from the top of the page on every article (.toc-side);
    phones and tablets get the list after the summary on long articles only,
    a one-line <details> on phones and an open list on tablets (.toc). CSS
    shows one or the other (assets/css/article-components.css).
    """
    if article.get("section") not in {"learn", "help"} and not article.get("toc"):
        return content
    cta = content.find('<div class="cta-box"')
    heading = re.compile(r"<h2(?P<attrs>[^>]*)>(?P<text>.*?)</h2>", re.S)
    # The closing app box and the build's source panel are furniture, not sections.
    found = [
        m for m in heading.finditer(content)
        if (cta < 0 or not _inside_cta(content, cta, m.start())) and 'id="official-source-heading"' not in m.group("attrs")
    ]
    if len(found) < TOC_SIDE_MIN_SECTIONS:
        return content
    used: set[str] = set()
    items, out, last = [], [], 0
    for index, m in enumerate(found, 1):
        attrs, text = m.group("attrs"), m.group("text")
        existing = re.search(r'\bid="([^"]+)"', attrs)
        if existing:
            ident = existing.group(1)
        else:
            plain = re.sub(r"<[^>]+>", "", html.unescape(text))
            ident = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or f"section-{index}"
            while ident in used:
                ident += "-2"
            out.append(content[last:m.start()] + f'<h2 id="{ident}"{attrs}>{text}</h2>')
            last = m.end()
        used.add(ident)
        items.append(f'        <li><a href="#{ident}">{re.sub(r"<[^>]+>", "", text).strip()}</a></li>')
    content = "".join(out) + content[last:]
    if len(found) >= TOC_MIN_SECTIONS:
        first = heading.search(content)
        block = "\n".join([
            '<details class="toc">',
            "      <summary>{{t:toc.heading}}</summary>",
            "      <ul>",
            *items,
            "      </ul>",
            "    </details>",
            ("    " + TOC_SCRIPT) if Path(str(article["path"])).name != "day-count-calculator.html" else "",
            "    ",
        ])
        content = content[:first.start()] + block + content[first.start():]
    side = "\n".join([
        '<nav class="toc-side" aria-label="{{t:toc.heading}}">',
        '      <p class="toc-title">{{t:toc.heading}}</p>',
        "      <ul>",
        *items,
        "      </ul>",
        "    </nav>",
        "    " + TOC_SIDE_SCRIPT,
        "    ",
    ])
    top = content.find('<nav class="breadcrumb">')
    if top < 0:
        # A page fragment carries its own <main>; the sidebar goes inside it.
        opening = re.match(r"\s*<main\b[^>]*>\s*", content)
        top = opening.end() if opening else len(content) - len(content.lstrip())
    return content[:top] + side + content[top:]


def _inside_cta(content: str, cta: int, position: int) -> bool:
    """Whether a position falls inside the closing app box (a nested <div>)."""
    depth = 0
    for tag in re.finditer(r"<(/?)div\b", content[cta:]):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return cta <= position < cta + tag.end()
    return position >= cta


def render_embedded_calculator(content: str, article: dict[str, object], code: str) -> str:
    if article.get("calculator") is None:
        return content
    rule = calculator_rule(article)
    folder = "learn" if code == default_locale_code() else f"{code}/learn"
    page = (SOURCE_ROOT / "content" / folder / Path(CALCULATOR_PAGE).name).read_text(encoding="utf-8")
    # The calculator is the page's <div class="daycal"> up to its own closing tag.
    start = page.index('<div class="daycal"')
    depth = 0
    for tag in re.finditer(r"<(/?)div\b", page[start:]):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            block = page[start:page.index(">", start + tag.end()) + 1]
            break
    slot = re.compile(r'<div class="calculator-slot" data-calculator>(.*?)</div>', re.S)
    slots = slot.findall(content)
    if len(slots) != 1:
        # A preview build may render English before the translations have
        # their slot; a real build never skips one.
        if not slots and code != default_locale_code() and os.environ.get("ATLASDAYS_PREVIEW_BUILD"):
            return content
        raise SystemExit(f"{article['path']} ({code}): needs exactly one calculator slot where the calculator goes")
    # A 183-day embed without a `link` takes its rule from the record's
    # residency; one with a `link` sets the rule itself, like any other (a
    # visa's days per calendar year: India, Colombia).
    if rule == "days183" and "link" not in dict(article["calculator"]):
        preset = calculator_preset(article)
    else:
        calc = dict(article["calculator"])
        preset = {"settings": calc.get("settings", {}), "lock": calc.get("lock", []), "link": calc["link"]}
        # Labels: the rule's own page (or the shared 183-day ones), then the article's.
        cal_strings = re.compile(r'(<script type="application/json" data-cal-strings>)(.*?)(</script>)', re.S)
        own_page = CALCULATOR_RULES[rule].get("page")
        if own_page:
            source = (SOURCE_ROOT / "content" / folder / Path(own_page).name).read_text(encoding="utf-8")
            labels = json.loads(cal_strings.search(source).group(2))
        else:
            labels = {key: value for key, value in json.loads(cal_strings.search(page).group(2)).items() if key in SHARED_CALCULATOR_STRINGS}
        mine = cal_strings.search(slots[0])
        if not mine:
            raise SystemExit(f"{article['path']} ({code}): a {rule} calculator brings its labels in the slot's data-cal-strings")
        labels.update(json.loads(mine.group(2)))
        text = json.dumps(labels, ensure_ascii=False, indent=2)
        block = cal_strings.sub(lambda m: m.group(1) + "\n" + text + "\n      " + m.group(3), block, count=1)
        block = block.replace('data-day-calendar="days183"', f'data-day-calendar="{rule}"', 1)
    # The tracker the app offers after the import (the import link's `p`):
    # the article's own preset, when the app has one for its rule, or the
    # calculator's `offer` on an article with no preset of its own.
    offer = dict(article["calculator"]).get("offer") or article.get("app_preset")
    if offer:
        preset["offer"] = str(offer)
    encoded = html.escape(json.dumps(preset, ensure_ascii=False, separators=(",", ":")), quote=True)
    block = block.replace('id="days-183"', f'id="embed-{rule}"', 1).replace("days-183-import-title", f"embed-{rule}-import-title")
    block = block.replace(f'data-day-calendar="{rule}"', f'data-day-calendar="{rule}" data-cal-preset="{encoded}"', 1)
    return slot.sub(lambda m: block, content, count=1)


def render_calculator_intro(
    content: str, article: dict[str, object], code: str, source_path: str, strings: dict[str, dict[str, str]]
) -> str:
    """End a Learn article's subtitle with a sentence that links its calculator.

    A reader who came for the tool gets it from the first screen: the
    calculator embedded further down, whose heading is always `#calculator`,
    or else the calculator page the article's callout links, preset and all.
    A record with "countries_map_intro" links the countries map instead. The
    sentence is chrome; its translation marks the linked words with a bare <a>,
    and the target comes from here.
    """
    if article.get("section") != "learn" or source_path in CALCULATOR_PAGES:
        return content
    if article.get("calculator") is not None:
        if 'id="calculator"' not in content:
            # As in render_embedded_calculator: a preview may build English
            # before the translations have their calculator section.
            if code != default_locale_code() and os.environ.get("ATLASDAYS_PREVIEW_BUILD"):
                return content
            raise SystemExit(f'{article["path"]} ({code}): an embedded calculator needs its heading at id="calculator"')
        key, href = "learn.calculator_intro_below", "#calculator"
    elif article.get("countries_map_intro"):
        # The countries map is the tool for an article about counting countries.
        key, href = "learn.countries_map_intro", "{{r:/learn/countries-visited-map}}"
    else:
        callout = re.search(r'<p\b[^>]*\bclass="[^\"]*\bcalc-callout\b[^\"]*"[^>]*>(.*?)</p>', content, re.S)
        link = callout and re.search(r'href="([^"]*/learn/[a-z0-9-]+-calculator\b[^"]*)"', callout.group(1))
        if not link:
            return content
        key, href = "learn.calculator_intro_page", link.group(1)
    sentence = str(strings[key][code]).replace("<a>", f'<a href="{href}">', 1)

    def extend(m: re.Match[str]) -> str:
        intro = m.group(1).rstrip()
        # Chinese and Japanese run sentences together after a full-width stop.
        space = "" if intro.endswith(("。", "！", "？")) else " "
        if key == "learn.countries_map_intro":
            return f'<p class="subtitle">{intro}{space}{sentence}</p>'
        return f'<p class="subtitle">{intro}<span data-web-only>{space}{sentence}</span></p>'

    content, found = re.subn(r'<p class="subtitle">(.*?)</p>', extend, content, count=1, flags=re.S)
    if not found:
        raise SystemExit(f"{article['path']} ({code}): the calculator sentence ends the subtitle, and there is none")
    return content


def render_app_line(content: str, article: dict[str, object], source_path: str) -> str:
    """A one-line App Store link right after a Learn article's summary box.

    Most search readers get their answer from the summary and leave before the
    closing app box, so the box's heading is repeated here as a single link.
    The heading and logo come from the box itself, already translated, so the
    line needs no copy of its own. Calculator pages hand off to the app from
    the calculator instead.
    """
    if article.get("section") != "learn" or source_path in CALCULATOR_PAGES:
        return content
    tldr = content.find('<div class="tldr">')
    cta = content.find('<div class="cta-box"')
    if tldr < 0 or cta < 0:
        return content
    # The closing box itself, up to its own </div>.
    box, depth = "", 0
    for tag in re.finditer(r"<(/?)div\b", content[cta:]):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            box = content[cta:cta + tag.end()]
            break
    heading = re.search(r"<h[23][^>]*>(.*?)</h[23]>", box, re.S)
    logos = re.findall(r'<img class="logo-(?:dark|light)"[^>]*/>', box)
    if not heading or len(logos) != 2 or APP_STORE_URL not in box:
        return content
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", heading.group(1))).strip()
    depth = 0
    for tag in re.finditer(r"<(/?)div\b", content[tldr:]):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            end = content.index(">", tldr + tag.end()) + 1
            break
    else:
        return content
    # Decorative here: the link text already names the app.
    images = "".join(
        re.sub(r'alt="[^"]*"', 'alt=""', re.sub(r'width="\d+" height="\d+"', 'width="28" height="28"', logo))
        for logo in logos
    )
    line = (
        f'\n\n    <a class="app-line" href="{APP_STORE_URL}">'
        f'<span class="app-line-logo">{images}</span>'
        f'<span class="app-line-text">{text}</span>'
        '<span class="app-line-cta">{{t:cta.get_app}}</span></a>'
    )
    return content[:end] + line + content[end:]


TRACKER_LINK = "https://go.atlasdays.app/import/#v=2&amp;c=learn&amp;p={preset}"
CTA_APP_STORE_BUTTON = re.compile(
    r'<a class="cta-btn" href="' + re.escape(APP_STORE_URL) + r'">.*?</a>', re.S
)
APP_LINE_APP_STORE = f'<a class="app-line" href="{APP_STORE_URL}">'


def render_tracker_cta(content: str, article: dict[str, object], source_path: str) -> str:
    """A Learn guide whose rule the app ships as a preset ends on one button
    that opens that tracker in AtlasDays, and its app line does the same.

    go.atlasdays.app opens the app when it is installed and otherwise forwards
    to /app/import/, which offers the App Store first. Inside the app's own
    browser navigation.js switches the link to the app scheme; on a computer it
    switches to the App Store link in `data-desktop-href`, which gets the page's
    campaign like any other App Store link. Its hover QR code holds the tracker
    link instead, captioned with `data-qr-caption`, so a phone that scans it
    opens the tracker.
    """
    preset = article.get("app_preset")
    if article.get("section") != "learn" or not preset or source_path in CALCULATOR_PAGES:
        return content
    handoffs = json.loads((SOURCE_ROOT / "data/calculator-handoffs.json").read_text())
    if preset in handoffs.get("held_presets", []):
        return content
    if not re.fullmatch(r"[a-z0-9-]+", str(preset)):
        raise SystemExit(f"{source_path}: app_preset {preset!r} is not a preset id")
    link = TRACKER_LINK.format(preset=preset)
    attributes = (
        f'data-tracker-preset="{preset}" data-desktop-href="{APP_STORE_URL}" '
        f'data-qr-caption="{{{{t:cta.scan_to_track}}}}" href="{link}"'
    )
    button = f'<a class="cta-btn" {attributes}>{{{{t:cta.track_this}}}}</a>'
    content, count = CTA_APP_STORE_BUTTON.subn(lambda _: button, content)
    if count != 1:
        raise SystemExit(f"{source_path} ({article.get('content')}): expected one App Store button in the app box, found {count}")
    if APP_LINE_APP_STORE in content:
        start = content.index(APP_LINE_APP_STORE)
        end = content.index("</a>", start)
        line = content[start:end].replace(APP_LINE_APP_STORE, f'<a class="app-line" {attributes}>', 1)
        line = line.replace("{{t:cta.get_app}}", "{{t:cta.track_this}}")
        content = content[:start] + line + content[end:]
    return content


# Blocks marked data-web-only are left out inside the app's own browser
# (html[data-from="app"], assets/css/site-header.css): that reader already has
# the app, so the App Store boxes and lines, and in an article the web
# calculators with every card that leads to one, have nothing to offer there.
# The hubs keep their calculator cards.
WEB_ONLY_BLOCK = re.compile(r'<(div|a|p)\b([^>]*\bclass="(?:cta-box|app-line|calc-callout)\b[^"]*"[^>]*)>')
WEB_ONLY_CARD = re.compile(
    r'<a\b([^>]*\bclass="rule-card\b[^"]*"[^>]*\bhref="[^"]*/learn/(?:[a-z0-9-]+-calculator|calculators)(?:[?#][^"]*)?"[^>]*)>'
)


def mark_web_only(markup: str, source_path: str, hub: bool = False) -> str:
    def mark(m: re.Match[str]) -> str:
        tag = m.group(0)
        return tag if " data-web-only" in tag else tag[:-1] + " data-web-only>"

    def mark_block(m: re.Match[str]) -> str:
        # A box or line that adds the article's tracker in the app stays for
        # a reader who browsed on from the page the app opened.
        end = markup.find("</div>", m.end())
        if "data-tracker-preset=" in m.group(0) or (
            m.group(1) == "div" and "data-tracker-preset=" in markup[m.end():end]
        ):
            return m.group(0)[:-1] + ' data-web-only="tracker">'
        return mark(m)

    markup = WEB_ONLY_BLOCK.sub(mark_block, markup)
    if not hub:
        markup = WEB_ONLY_CARD.sub(mark, markup)
    if source_path in CALCULATOR_PAGES:
        # The calculator is the page itself.
        return markup
    # An embedded calculator: its heading, the lines that introduce it, the
    # calculator, and the contents entry that jumps to it.
    heading = re.search(r'<h2\b[^>]*\bid="calculator"[^>]*>', markup)
    if heading:
        embed = re.compile(r'<div class="daycal"[^>]*>').search(markup, heading.end())
        if not embed:
            raise SystemExit(f"{source_path}: the calculator heading has no calculator after it")
        between = re.sub(r"<p\b[^>]*>", mark, markup[heading.end():embed.start()])
        markup = (
            markup[:heading.start()] + mark(heading) + between
            + mark(embed) + markup[embed.end():]
        )
        markup = markup.replace('<li><a href="#calculator">', '<li data-web-only><a href="#calculator">')
    return markup


def render_country_checklist(content: str, code: str) -> str:
    marker = "<!-- COUNTRY_CHECKLIST -->"
    if marker not in content:
        return content
    data = json.loads((SOURCE_ROOT / "data/country-count.json").read_text(encoding="utf-8"))
    codes = data["codes"]
    if len(codes) != 195 or len(set(codes)) != 195:
        raise ValueError("The country checklist needs 195 distinct countries")
    names = data["names"][code]
    labels = []
    for kind, group in (("country", codes), ("territory", data["territory_codes"]), ("other", data["other_codes"])):
        for country in group:
            name = html.escape(names[country])
            continent = html.escape(data["continents"][country], quote=True)
            hidden = ' hidden' if kind != "country" else ''
            labels.append(
                f'<button type="button" class="country-checklist-option" data-country-code="{country}" '
                f'data-country-kind="{kind}" data-continent="{continent}" aria-pressed="false"{hidden}>'
                f'<span class="cal-flag"><img src="/assets/flags/{country.lower()}.png" alt="" width="28" height="21" loading="lazy"></span>'
                f'<span class="country-checklist-name">{name}</span>'
                '<svg class="country-checklist-selected" aria-hidden="true" viewBox="0 0 20 20" fill="none" '
                'stroke="currentColor" stroke-width="2"><path d="m4 10 4 4 8-8"/></svg></button>'
            )
    # A locale without its own copy of a newer string shows the English one.
    strings = {**data["ui"]["en"], **data["ui"][code]}
    escape = lambda text: html.escape(text, quote=True)
    count = '<span class="country-checklist-continent-count" data-continent-count hidden></span>'
    chips = [
        f'<button type="button" class="country-checklist-continent" data-country-continent value="all" aria-pressed="true">'
        f'{escape(strings["allContinents"])}{count}</button>'
    ]
    for continent, name in strings["continentNames"].items():
        hidden = ' hidden' if continent == "antarctica" else ''
        chips.append(
            f'<button type="button" class="country-checklist-continent" data-country-continent value="{continent}" '
            f'aria-pressed="false"{hidden}>{escape(name)}{count}</button>'
        )
    controls = (
        f'<div class="country-checklist-continents" role="group" aria-label="{escape(strings["continent"])}">'
        + ''.join(chips) + '</div>'
        '<script type="application/json" data-country-strings>'
        + json.dumps(strings, ensure_ascii=False).replace('<', '\\u003c') + '</script>'
    )

    # The count reads like the app's Visited card: "0 countries" on the left,
    # "of 195" on the right, the number in each set large. The total is a
    # menu that switches between the 195 and every place on the list.
    def emphasize(phrase: str, number: int) -> str:
        parts = escape(phrase).split("{n}")
        return f"<strong>{number}</strong>".join(parts)
    count_form = strings["countries"].get("other") or next(iter(strings["countries"].values()))
    all_places = len(codes) + len(data["territory_codes"]) + len(data["other_codes"])
    chevron = ('<svg aria-hidden="true" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" '
               'stroke-linecap="round" stroke-linejoin="round"><path d="m6 8 4 4 4-4"/></svg>')
    tally = (
        '<div class="country-checklist-tally">'
        '<output class="country-checklist-count" data-country-count aria-live="polite" aria-atomic="true">'
        f'{emphasize(count_form, 0)}</output>'
        '<label class="country-checklist-scope">'
        f'<span data-country-total>{emphasize(strings["ofTotal"], len(codes))}</span>{chevron}'
        f'<select data-country-scope aria-label="{escape(strings["scopeLabel"])}">'
        f'<option value="countries" data-total="{len(codes)}">{escape(strings["scopeCountries"])}</option>'
        f'<option value="all" data-total="{all_places}">{escape(strings["scopeAll"])}</option>'
        '</select></label></div>'
        '<div class="country-checklist-progress" aria-hidden="true"><span data-country-progress></span></div>'
    )
    return (content.replace(marker, "\n".join(labels))
            .replace("<!-- COUNTRY_CHECKLIST_FILTERS -->", controls)
            .replace("<!-- COUNTRY_CHECKLIST_COUNT -->", tally))


def render_article(
    article: dict[str, object],
    template: str,
    header_template: str,
    footer_template: str,
    locale: dict[str, object],
    strings: dict[str, dict[str, str]],
    locales: dict[str, dict],
    translations: dict[str, dict[str, dict]],
) -> str:
    content_path = SOURCE_ROOT / str(article["content"])
    content = content_path.read_text(encoding="utf-8").rstrip()
    prefix = asset_prefix(str(article["path"]))
    source_path = str(article.get("social_source_path", article["path"]))
    code = str(locale["code"])
    content = render_english_screenshot_note(content, article, code, strings)
    content = render_country_checklist(content, code)
    content = render_factbox_legal_basis(content, article)
    content = render_learn_trust(content, article, locale, strings)
    content = render_embedded_calculator(content, article, code)
    content = render_calculator_offers(content, source_path)
    content = link_calculator_to_rule(content, article)
    content = mark_calculator_callout(content, article)
    content = render_calculator_intro(content, article, code, source_path, strings)
    content = render_app_line(content, article, source_path)
    content = render_tracker_cta(content, article, source_path)
    content = render_toc(content, article)
    switcher = render_language_switcher(source_path, locales, translations, code, strings)
    # Only routes this locale has may be prefixed; everything else falls back
    # to English, so the chrome never links to a page that was not built.
    available = {route_for(path) for path in translations.get(code, {})}
    content = render_rule_cards(content, code, locale, available)
    replacements = {
        "{{HTML_LANG}}": str(locale["html_lang"]),
        "{{HTML_CLASS}}": WASH_SUBTLE,
        "{{LOCALE_ROUTING}}": render_locale_routing(
            source_path, locales, translations, code, strings, prefix
        ),
        "{{METADATA}}": render_metadata(article, prefix),
        "{{STRUCTURED_DATA}}": render_structured_data(article),
        "{{STYLESHEETS}}": render_styles(article, "article", prefix),
        "{{SITE_HEADER}}": render_header(article, header_template, prefix, switcher),
        "{{NAV_SCRIPT}}": render_nav_script(prefix, code, strings),
        "{{SITE_FOOTER}}": footer_template.replace("{{ASSET_PREFIX}}", prefix).rstrip(),
        "{{ARTICLE_CONTENT}}": content,
        # Optional per-article assets, for the few pages with an interactive
        # component (the UK absence calculator). Inline markers, so every other
        # page is unaffected.
        "{{HEAD_EXTRA}}": optional_block(article.get("head_extra") or (calculator_assets(calculator_rule(article))["head_extra"] if article.get("calculator") is not None else "")),
        "{{PAGE_SCRIPTS}}": optional_block(article.get("page_scripts") or (calculator_assets(calculator_rule(article))["page_scripts"] if article.get("calculator") is not None else "")),
        "{{CLUSTER_RELATED}}": (
            render_help_tail(article, locale, strings)
            or render_cluster_related(article, locale, translations)
        ),
        "{{ASSET_PREFIX}}": prefix,
    }
    rendered = template
    for marker, value in replacements.items():
        rendered = rendered.replace(marker, value)
    leftovers = [marker for marker in replacements if marker in rendered]
    if leftovers:
        raise SystemExit(f"Unresolved template markers for {article['path']}: {leftovers}")
    rendered = render_calculator_handoff(rendered, article)
    rendered = localize(rendered, locale, strings, available_routes=available, context=str(article["path"]))
    return render_calculator_usage(mark_web_only(render_web_flags(rendered), source_path), source_path, prefix).rstrip() + "\n"


APP_CATALOG_PATH = SOURCE_ROOT / "data" / "app-catalog.json"
LEARN_CARDS_PATH = SOURCE_ROOT / "data" / "learn-cards.json"


def preset_card_line(preset_id: str, preset: dict, code: str, clarifications: dict) -> str:
    """Clarify approximate preset counters without changing catalogue identity."""
    clarification = clarifications.get(preset_id)
    if clarification is None:
        return str(preset["line"][code])
    source_line = clarification.get("source_line")
    if not isinstance(source_line, str) or source_line != preset["line"].get(default_locale_code()):
        raise SystemExit(f"learn-cards.json: {preset_id} catalogue line changed; review its clarification")
    line = clarification.get("line", {}).get(code)
    if not isinstance(line, str) or not line.strip():
        raise SystemExit(f"learn-cards.json: {preset_id} clarification has no {code} line")
    return line


def rule_card(path: str, code: str, locale: dict[str, object], available: set[str], preset_id: str | None = None, anchor: str = "") -> tuple[str, float, str] | None:
    """One rule article as the app's preset card, in this locale: (family,
    rank in the app's order, markup), or None when it has no card.

    Preset identity and order come from app-catalog.json. Approximate counters
    can have guarded line clarifications in learn-cards.json. Articles without
    a preset have their own card, ranked by its English title among the app's
    rows. Used by the Learn index and the use-case pages.
    """
    if not _card_data:
        _card_data["catalog"] = json.loads(APP_CATALOG_PATH.read_text(encoding="utf-8"))
        cards_data = json.loads(LEARN_CARDS_PATH.read_text(encoding="utf-8"))
        _card_data["own"] = cards_data["cards"]
        _card_data["clarifications"] = cards_data.get("line_clarifications", {})
        _card_data["records"] = {str(r["path"]): r for r in json.loads(DATA_PATH.read_text(encoding="utf-8"))["articles"]}
    catalog, own = _card_data["catalog"], _card_data["own"]
    record = _card_data["records"].get(path, {})
    default = default_locale_code()
    preset_id = preset_id or record.get("app_preset")
    if preset_id:
        preset = catalog["presets"][preset_id]
        family, flag, rank = preset["family"], preset["flag"], float(preset["rank"][code])
        title = preset["title"][code]
        line = preset_card_line(preset_id, preset, code, _card_data.get("clarifications", {}))
    elif path in own:
        card = own[path]
        family, flag = card["family"], card["flag"]
        title, line = card["title"].get(code), card["line"].get(code)
        if (not title or not line) and os.environ.get("ATLASDAYS_PREVIEW_BUILD"):
            title, line = card["title"][default], card["line"][default]
        if not title or not line:
            raise SystemExit(f"learn-cards.json: {path} has no {code} title or line")
        english = card["title"][default]
        ranks = [p["rank"][code] for p in catalog["presets"].values() if p["family"] == family and p["title"][default] < english]
        rank = (max(ranks) if ranks else -1) + 0.5
    else:
        return None
    href = html.escape(localized_route(route_for(path), locale, available) + (f"#{anchor}" if anchor else ""), quote=True)
    # A rule for any country gets the globe icon, not the AtlasDays logo.
    image = (
        f'<img class="rule-flag" src="/assets/flags/{flag.lower()}.png" alt="" width="36" height="25" loading="lazy" />'
        if flag else GLOBE_ICON
    )
    pill = "tax" if family == "usState" else family
    markup = (
        f'          <a class="rule-card" href="{href}" data-filter-item data-groups="{pill}">'
        f'{image}'
        f'<span class="rule-text"><strong>{html.escape(title)}</strong><span>{html.escape(line)}</span></span></a>'
    )
    return family, rank, markup


_card_data: dict[str, object] = {}


def render_rule_cards(content: str, code: str, locale: dict[str, object], available: set[str]) -> str:
    """`<!-- RULE_CARDS: learn/a.html learn/b.html -->` becomes those articles'
    cards, in the order given (the use-case pages pick their own; they list
    only rules the app offers as presets)."""
    def cards(match: re.Match) -> str:
        rows = []
        for token in match.group(1).split():
            # path@preset: that preset's card, linking to that article (the
            # EU long-term resident preset has no article of its own).
            # path#anchor links to a section of it (the calculators hub:
            # #calculator, an article's embedded calculator).
            path, _, preset = token.partition("@")
            path, _, anchor = path.partition("#")
            card = rule_card(path, code, locale, available, preset or None, anchor)
            if card is None:
                raise SystemExit(f"RULE_CARDS: {path} has no card (no app_preset, not in learn-cards.json)")
            rows.append(card[2])
        return "\n".join(rows)
    return re.sub(r"<!-- RULE_CARDS: ([^>]*?) -->", cards, content)


def render_learn_rules(content: str, code: str, locale: dict[str, object], available: set[str]) -> str:
    """The Learn index's rules as the app's preset cards.

    `<!-- LEARN_CHIPS -->` becomes the app's filter pills and
    `<!-- LEARN_RULES -->` one section per app family with every rule
    article's card (rule_card), in the order the app shows them.
    """
    if "<!-- LEARN_RULES -->" not in content:
        return content
    catalog = json.loads(APP_CATALOG_PATH.read_text(encoding="utf-8"))
    records = json.loads(DATA_PATH.read_text(encoding="utf-8"))["articles"]
    cards: dict[str, list[tuple[float, str]]] = {}
    for record in records:
        card = rule_card(str(record["path"]), code, locale, available)
        if card:
            cards.setdefault(card[0], []).append((card[1], card[2]))
    sections = []
    for section in catalog["sections"]:
        family = section["family"]
        if family not in cards:
            continue
        rows = "\n".join(markup for _, markup in sorted(cards[family], key=lambda item: item[0]))
        sections.append(
            f'      <section class="hub-section rule-section" id="rules-{family.lower()}" data-filter-section>\n'
            f'        <p class="hub-label">{html.escape(section["title"][code])}</p>\n'
            f'        <div class="rule-cards">\n{rows}\n        </div>\n      </section>'
        )
    chips = "\n".join(
        f'        <button type="button" data-filter-chip="{section["family"]}" aria-pressed="false">{html.escape(section["pill"][code])}</button>'
        for section in catalog["sections"] if section["family"] != "usState" and section["family"] in cards
    )
    return content.replace("<!-- LEARN_RULES -->", "\n".join(sections)).replace("<!-- LEARN_CHIPS -->", chips)


def render_hub(
    hub: dict[str, object],
    template: str,
    header_template: str,
    footer_template: str,
    locale: dict[str, object],
    strings: dict[str, dict[str, str]],
    locales: dict[str, dict],
    translations: dict[str, dict[str, dict]],
    *,
    family: str = "hub",
) -> str:
    content = (SOURCE_ROOT / str(hub["content"])).read_text(encoding="utf-8").rstrip()
    prefix = asset_prefix(str(hub["path"]))
    source_path = str(hub.get("social_source_path", hub["path"]))
    code = str(locale["code"])
    content = render_country_checklist(content, code)
    switcher = render_language_switcher(source_path, locales, translations, code, strings)
    header = render_header(hub, header_template, prefix, switcher)
    # The homepage opts out of the shared QR popover for its inline code.
    nav_script = render_nav_script(
        prefix, code, strings, version="20261212a" if source_path == "index.html" else NAVIGATION_VERSION
    )
    search_copy = json.dumps(
        {
            "resultOne": strings["search.result_one"][code],
            "resultMany": strings["search.result_many"][code],
            "emptyHelp": strings["search.empty_help"][code],
            "emptyLearn": strings["search.empty_learn"][code],
            "emptyCalculators": strings["search.empty_calculators"][code],
            "unavailable": strings["search.unavailable"][code],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("</", "<\\/")
    # Only routes this locale has may be prefixed; everything else falls back
    # to English, so the chrome never links to a page that was not built.
    available = {route_for(path) for path in translations.get(code, {})}
    content = render_learn_rules(content, code, locale, available)
    content = render_rule_cards(content, code, locale, available)
    if hub.get("toc"):
        content = render_toc(content, hub)
    replacements = {
        "{{HTML_LANG}}": str(locale["html_lang"]),
        # Hubs are marketing surfaces and take the full wash; the legal and
        # about pages built through this same template are long-form reading
        # and step down with the articles. A page record can opt back into
        # the full wash with "wash": "full" (the use-case pages, which share
        # the homepage's marketing layout).
        "{{HTML_CLASS}}": WASH_SUBTLE if family == "page" and hub.get("wash") != "full" else "",
        "{{LOCALE_ROUTING}}": render_locale_routing(
            source_path, locales, translations, code, strings, prefix
        ),
        "{{METADATA}}": render_metadata(hub, prefix),
        "{{STRUCTURED_DATA}}": render_structured_data(hub),
        "{{STYLESHEETS}}": render_styles(hub, family, prefix),
        "{{HEAD_EXTRA}}": str(hub.get("head_extra", "")).rstrip(),
        "{{SITE_HEADER}}": header,
        "{{NAV_SCRIPT}}": nav_script,
        "{{LANGUAGE_SWITCHER}}": switcher,
        "{{MAIN_CONTENT}}": content,
        "{{SITE_FOOTER}}": footer_template.replace("{{ASSET_PREFIX}}", prefix).rstrip(),
        "{{PAGE_SCRIPTS}}": str(hub.get("page_scripts", "")).rstrip(),
        "{{SEARCH_STYLESHEET}}": (
            f'  <link rel="stylesheet" href="{prefix}assets/css/search.css?v=20261006b" />\n'
            f'  <link rel="stylesheet" href="{prefix}assets/css/rule-cards.css?v={RULE_CARDS_VERSION}" />'
            if family == "hub" else ""
        ),
        "{{SEARCH_SCRIPT}}": (
            f"  <script>window.AtlasDaysSearchStrings={search_copy};</script>\n"
            f'  <script src="{prefix}assets/js/search.js?v=20261113a"></script>'
            if family == "hub" else ""
        ),
        "{{ASSET_PREFIX}}": prefix,
    }
    rendered = template
    for marker, value in replacements.items():
        rendered = rendered.replace(marker, value)
    # The standalone template is a bare shell: its page fragment carries the
    # header slot itself, not the template. MAIN_CONTENT is substituted after
    # the header and switcher slots above, so resolve both once more now that
    # the fragment is in place.
    rendered = rendered.replace("{{SITE_HEADER}}", header)
    rendered = rendered.replace("{{NAV_SCRIPT}}", nav_script)
    rendered = rendered.replace("{{LANGUAGE_SWITCHER}}", switcher)
    rendered = localize(rendered, locale, strings, available_routes=available, context=str(hub["path"]))
    return render_calculator_usage(mark_web_only(render_responsive_images(render_web_flags(rendered)), source_path, hub=True), source_path, prefix).rstrip() + "\n"


def noindex_problems(
    sources: dict[str, dict],
    locales: dict[str, dict],
    translations: dict[str, dict[str, dict]],
) -> list[str]:
    """Entries in noindex.json that the list may not hold.

    A whole published translation can be listed under `locales`. Under
    `pages`, only translated Learn and Help articles can be listed: hubs, root
    pages and the calculator pages of a translation follow its locale.
    """
    problems = []
    for code in sorted(noindex_locales()):
        locale = locales.get(code)
        if code == default_locale_code() or not locale or locale.get("status") != "published":
            problems.append(f"{code}: not a published translation")
    for entry in sorted(noindex_paths()):
        code, _, source_path = entry.partition("/")
        locale = locales.get(code)
        if code == default_locale_code() or not locale or locale.get("status") != "published":
            problems.append(f"{entry}: not a page of a published translation")
        elif source_path not in sources or not source_path.startswith(("learn/", "help/")):
            problems.append(f"{entry}: only Learn and Help articles can be listed")
        elif source_path not in translations.get(code, {}):
            problems.append(f"{entry}: {code} has no translation of {source_path}")
        elif source_path.endswith("-calculator.html"):
            problems.append(f"{entry}: calculator pages stay indexed")
    return problems


def recap_pages() -> list[tuple[Path, str]]:
    """Build the unlisted pages for individually shared videos."""
    template = (SOURCE_ROOT / "templates/recap.html").read_text(encoding="utf-8")
    pages = []
    for entry in json.loads((SOURCE_ROOT / "data/recaps.json").read_text(encoding="utf-8")):
        slug, filename = entry["slug"], entry["file"]
        if not re.fullmatch(r"[a-z0-9-]+", slug) or not re.fullmatch(r"[A-Za-z0-9-]+[.]mp4", filename):
            raise ValueError("Invalid recap path")
        folder = SITE_ROOT / slug
        version, size = entry["version"], entry["bytes"]
        if not re.fullmatch(r"[0-9a-f]{16}", version) or not isinstance(size, int) or size <= 0:
            raise ValueError("Invalid recap media metadata")
        media = f"https://atlasdays-recaps.jorickvm.workers.dev/{version}/{filename}"
        values = {
            "NAME": entry["name"], "MESSAGE": entry["message"], "FILE": filename, "MEDIA": media,
            "SECONDS": str(entry["duration"]), "SIZE": f"{size / 1_000_000:.1f}",
            "URL": f"{SITE_URL}/{slug}/",
        }
        rendered = template.replace("{{FAVICONS}}", render_favicon_links())
        for key, value in values.items():
            rendered = rendered.replace("{{" + key + "}}", html.escape(value))
        pages.append((folder / "index.html", rendered))
    return pages


def main() -> int:
    args = parse_args()
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    validate_help_next_steps(data.get("articles", []))
    locales = load_locales()
    locale = locales[default_locale_code()]
    strings = load_ui_strings()
    translations = load_translations(locales)
    hub_data = json.loads(HUB_DATA_PATH.read_text(encoding="utf-8")) if HUB_DATA_PATH.exists() else {"hubs": []}
    page_data = json.loads(PAGE_DATA_PATH.read_text(encoding="utf-8")) if PAGE_DATA_PATH.exists() else {"pages": []}
    product_pages = json.loads(PRODUCT_PAGES_PATH.read_text(encoding="utf-8")) if PRODUCT_PAGES_PATH.exists() else {}
    sources = {str(record["path"]): record for record in data.get("articles", [])}
    hub_sources = {str(record["path"]): record for record in hub_data.get("hubs", [])}
    page_sources = {str(record["path"]): record for record in page_data.get("pages", [])}

    unlistable = noindex_problems(sources, locales, translations)
    if unlistable:
        print("Refusing to build: _site-src/data/noindex.json lists a page it may not hold.")
        for problem in unlistable:
            print(f"  {problem}")
        return 1

    stale = [
        problem
        for code, overlays in translations.items()
        for problem in check_translation_freshness(
            code, overlays, {**sources, **hub_sources, **page_sources}, date.today()
        )
    ]
    if stale:
        print("Refusing to build: a translation no longer matches its English source.")
        for problem in stale:
            print(f"  {problem}")
        print(
            "\nRetranslate the page and record the new hash, or add a stale_ack with an\n"
            "expiry if the English edit does not change the meaning."
        )
        return 1

    too_wide = check_title_widths({**sources, **hub_sources}, translations, date.today())
    if too_wide:
        print("Refusing to build: a Learn title is wider than search results show.")
        for problem in too_wide:
            print(f"  {problem}")
        print(
            f"\nShorten the English title or the translation's page_title to {TITLE_WIDTH}, without\n"
            "the AtlasDays suffix. A page under evaluation can be listed in\n"
            "_site-src/data/title-exceptions.json with an expiry."
        )
        return 1

    def with_alternates(record: dict[str, object]) -> dict[str, object]:
        """English pages advertise their translations; untranslated ones stay bare.
        The <title> is fitted here too, the one place every English page passes."""
        limit = title_limit(str(record["path"]), default_locale_code())
        record = {**record, "title": fitted_title(str(record["title"]), limit)}
        if record.get("locale_alternates") is False:
            return record
        alternates = alternate_links(str(record["path"]), locales, translations, indexed_only=True)
        if not alternates:
            return record
        return {**record, "links": list(record.get("links", [])) + alternates}

    template = ARTICLE_TEMPLATE.read_text(encoding="utf-8")
    header_template = HEADER_TEMPLATE.read_text(encoding="utf-8")
    footer_template = FOOTER_TEMPLATE.read_text(encoding="utf-8")
    hub_template = HUB_TEMPLATE.read_text(encoding="utf-8")
    standalone_template = STANDALONE_TEMPLATE.read_text(encoding="utf-8")
    changed: list[str] = []
    selected = 0
    # (output_path, rendered) queued until every de-listing check has passed, so
    # an aborted build leaves the working tree untouched rather than half-written.
    pending: list[tuple[Path, str]] = []
    delistings: list[tuple[str, list[str]]] = []

    def queue(
        output_path: Path, rendered: str, *, guard: bool = False, campaign: str = "web-other", ppid: str | None = None,
        locale_code: str | None = None,
    ) -> None:
        nonlocal selected
        selected += 1
        if output_path.suffix == ".html":
            if "{{RECAP_APP_STORE_URL}}" in rendered:
                # Only the seasonal banner opens the Travel History campaign.
                # Keep the surrounding page's ordinary buttons and QR code.
                target = product_pages["pages"]["travel-history"]["ppid"]
                link = APP_STORE_CAMPAIGN_URL.format(campaign="web-recap") + f"&amp;ppid={target}"
                rendered = rendered.replace("{{RECAP_APP_STORE_URL}}", link)
                rendered = rendered.replace("{{RECAP_QR_IMAGE}}", "/assets/qr/recap.png")
            rendered = with_campaign_links(rendered, campaign, ppid)
            rendered = version_import_script(rendered)
        if locale_code is not None and PRODUCT_PAGES_MARKER in rendered:
            rendered = rendered.replace(PRODUCT_PAGES_MARKER, product_page_presets(locale_code, product_pages))
        current = output_path.read_text(encoding="utf-8") if output_path.exists() else ""
        if current == rendered:
            return
        relative = output_path.relative_to(SITE_ROOT).as_posix()
        changed.append(relative)
        if guard and current:
            dropped = delisted_live_pages(current, rendered)
            if dropped:
                delistings.append((relative, dropped))
        pending.append((output_path, rendered))

    for article in data.get("articles", []):
        if args.section != "all" and article.get("section") != args.section:
            continue
        queue(
            SITE_ROOT / str(article["path"]),
            render_article(
                with_alternates(article), template, header_template, footer_template,
                locale, strings, locales, translations,
            ),
            campaign=campaign_for(str(article["path"]), article),
            ppid=product_page_ppid(
                str(article["path"]), article.get("app_preset"), default_locale_code(), product_pages,
            ),
        )

    if args.section == "all":
        for path, markup in recap_pages():
            queue(path, markup)
        for hub in hub_data.get("hubs", []):
            queue(
                SITE_ROOT / str(hub["path"]),
                render_hub(
                    with_alternates(hub), hub_template, header_template, footer_template,
                    locale, strings, locales, translations,
                ),
                guard=True,
                campaign=campaign_for(str(hub["path"]), hub),
                ppid=product_page_ppid(str(hub["path"]), None, default_locale_code(), product_pages),
            )

    if args.section == "all" and PAGE_DATA_PATH.exists():
        for page in page_data.get("pages", []):
            page_template = standalone_template if page.get("template") == "standalone" else hub_template
            page_family = "standalone" if page.get("template") == "standalone" else "page"
            queue(
                SITE_ROOT / str(page["path"]),
                render_hub(
                    with_alternates(page),
                    page_template,
                    header_template,
                    footer_template,
                    locale,
                    strings,
                    locales,
                    translations,
                    family=page_family,
                ),
                guard=True,
                campaign=campaign_for(str(page["path"]), page),
                ppid=product_page_ppid(str(page["path"]), None, default_locale_code(), product_pages),
                locale_code=default_locale_code(),
            )

    for code, overlays in translations.items():
        if code == default_locale_code() or not overlays:
            continue
        target = locales[code]
        available = {route_for(path) for path in overlays}
        for source_path in sorted(overlays):
            source = sources.get(source_path) or hub_sources.get(source_path) or page_sources[source_path]
            kind = (
                "article" if source_path in sources
                else "hub" if source_path in hub_sources
                else "page"
            )
            if args.section != "all" and source.get("section") != args.section:
                continue
            record = derive_record(
                overlays[source_path], source, target, locales, translations,
                available, strings, kind=kind,
            )
            renderer = render_article if kind == "article" else render_hub
            localized_template = (
                standalone_template
                if kind == "page" and source.get("template") == "standalone"
                else hub_template
            )
            localized_family = (
                "standalone"
                if kind == "page" and source.get("template") == "standalone"
                else "page"
            )
            queue(
                SITE_ROOT / str(record["path"]),
                renderer(
                    record,
                    template if kind == "article" else localized_template,
                    header_template, footer_template,
                    target, strings, locales, translations,
                    **({"family": localized_family} if kind == "page" else {}),
                ),
                campaign=campaign_for(source_path, source),
                ppid=product_page_ppid(source_path, source.get("app_preset"), code, product_pages),
                locale_code=code,
            )

    if args.section == "all":
        # Short links that forward to the App Store: /r is all the small QR
        # encodes, /download is the link in the Instagram bio. Each destination
        # is fixed here, independently of any query supplied by a visitor.
        short_links = {"r.html": "web-qr", "download.html": "instagram-biz"}
        ppid = product_pages["pages"]["travel-history"]["ppid"]
        redirect = (SOURCE_ROOT / "templates/app-store-redirect.html").read_text(encoding="utf-8")
        for name, campaign in short_links.items():
            link = APP_STORE_CAMPAIGN_URL.format(campaign=campaign) + f"&amp;ppid={ppid}"
            queue(SITE_ROOT / name, redirect.replace("{{TARGET}}", link))

    if args.section in {"all", "learn"}:
        for output_path, rendered in redirect_outputs(locales, translations, sources, strings):
            queue(output_path, rendered)

    if args.section == "all" and ROUTES.exists():
        routes = expanded_routes(json.loads(ROUTES.read_text(encoding="utf-8"))["routes"])
        # Pages queued above are not on disk yet (a new translation has no file
        # at all), so llms.txt reads their titles from the queue.
        queued = {
            output_path.relative_to(SITE_ROOT).as_posix(): rendered
            for output_path, rendered in pending
            if output_path.suffix == ".html"
        }
        # Each set's delisting guard runs over the set as one document. Per
        # file it would misfire in both directions: sitemap.xml is an index
        # carrying no page URLs at all, and moving a page between locale
        # files is not a delisting. Losing it from every file in the set is.
        for label, outputs in (("sitemap.xml", sitemap_files(routes, recrawl_sitemap())), ("llms.txt", llms_files(routes, queued))):
            previous = "\n".join(
                path.read_text(encoding="utf-8") for path in outputs if path.exists()
            )
            dropped = delisted_live_pages(previous, "\n".join(outputs.values())) if previous else []
            # A page listed in noindex.json leaves these sets on purpose.
            dropped = [path for path in dropped if not is_noindex(path)]
            if dropped:
                delistings.append((label, dropped))
            for path, rendered in outputs.items():
                queue(path, rendered)

    if delistings and not args.allow_delisting:
        print("Refusing to build: this would unlink pages that are still published.")
        for relative, dropped in delistings:
            print(f"  {relative} would stop linking to:")
            for path in dropped:
                print(f"    {path}")
        print(
            "\nThese pages exist but are missing from the build data, so a rebuild\n"
            "drops them from search engines and site navigation. Register them in\n"
            "_site-src/data/ first, or pass --allow-delisting if the removal is intended."
        )
        return 1

    if not args.check:
        for output_path, rendered in pending:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered, encoding="utf-8")

    if args.check and changed:
        print("Generated article output is stale:")
        for path in changed:
            print(f"  {path}")
        return 1
    action = "Checked" if args.check else "Built"
    print(f"{action} {selected} generated pages; {len(changed)} changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
