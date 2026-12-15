#!/usr/bin/env python3
"""Build structured editorial and content-cluster manifests from Learn sources."""

from __future__ import annotations

import argparse
import calendar
import json
import re
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "_site-src"
ARTICLES = SOURCE / "data" / "articles.json"
EDITORIAL = SOURCE / "data" / "editorial.json"
CLUSTERS = SOURCE / "data" / "content-clusters.json"
QUEUE = SOURCE / "data" / "editorial-review-queue.md"
APP_STORE = "apps.apple.com"
MONTHS = {month: number for number, month in enumerate(calendar.month_name) if month}


def args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail when generated governance files are stale")
    return parser.parse_args()


def description(record: dict[str, object]) -> str:
    return next(
        (str(meta["content"]) for meta in record.get("meta", []) if meta.get("name") == "description"),
        str(record["title"]),
    )


def classify(slug: str) -> str:
    if slug in {"denmark-overseas-work-42-day-rule", "china-90-day-tax-exemption",
                "hong-kong-60-day-salaries-tax-exemption", "uk-srt-calculator", "us-feie-calculator"}:
        return "tax-residency"
    if slug in {"ca4-tourist-stay", "italy-residence-permit-absence", "switzerland-permit-absence",
                "qatar-residence-return-planning", "france-resident-card-absence",
                "spain-long-term-residence-eu-absence", "spain-long-term-residence-absences"}:
        return "immigration-and-entry"
    tax_markers = ("tax-residency", "safe-harbor", "183-day", "180-day-tax", "substantial-presence", "statutory-residence")
    entry_markers = ("schengen", "visa", "visitor", "eta", "ilr", "citizenship", "overstay", "japan-90", "turkiye-90")
    if any(marker in slug for marker in tax_markers):
        return "tax-residency"
    if any(
        marker in slug
        for marker in ("travel-history", "flight-history", "prove-", "rebuild-", "export-", "entry-exit-records")
    ):
        return "travel-record-evidence"
    if any(marker in slug for marker in entry_markers):
        return "immigration-and-entry"
    if any(marker in slug for marker in ("atlasdays", "flighty", "icloud")):
        return "product-workflow"
    return "travel-day-method"


# Review effort follows the volatility of what a page claims, not its slug.
# The tier is an explicit "review_tier" field on each learn record in
# articles.json; a page without one fails the build.
#   1: volatile legal rules (entry/visa day limits) - 6-monthly, exact date
#   2: stable statutory thresholds (183-day tax residency and kin) - yearly, exact date
#   3: evergreen how-to and method content - yearly light pass, no exact-date duty
REVIEW_TIERS = {
    1: ("high", 182, "exact-date-required"),
    2: ("high", 365, "exact-date-required"),
    3: ("medium", 365, "annual-light-pass"),
}


# Keeping a residence status or qualifying for citizenship, outside the UK and
# US clusters (which keep their own national pillars). These rules share one
# question, how long you can be away, so they share the comparison pillar
# instead of hanging off the visitor overstay explainer.
ABSENCE_RULE_MARKERS = (
    "citizenship", "naturalization", "permit", "resident-card", "residence-return",
    "residency-obligation", "resident-return", "long-term-residence", "super-overseas",
    "residence-visa", "long-term-resident",
)


def cluster_for(slug: str, category: str) -> tuple[str, str]:
    if not slug.startswith(("uk-", "us-")) and any(marker in slug for marker in ABSENCE_RULE_MARKERS):
        return "residence-and-citizenship-absence", "learn/residence-permit-citizenship-absence-rules.html"
    if "schengen" in slug:
        return "schengen-mechanics", "learn/schengen-90-180-rule.html"
    if slug.startswith("uk-"):
        return "uk-entry-residence-and-absence", "learn/uk-standard-visitor-visa-180-day-rule.html"
    if slug.startswith("us-") and "tax-residency" not in slug and "state" not in slug:
        return "us-entry-and-presence", "learn/us-b1-b2-visa-180-day-limit.html"
    if category == "tax-residency":
        return "tax-residency", "learn/tax-residency-by-country.html"
    if category == "travel-record-evidence":
        return "travel-history-and-proof", "learn/travel-history-for-visa-applications.html"
    if category == "product-workflow":
        return "product-and-import-workflows", "learn/how-to-use-atlasdays.html"
    if any(marker in slug for marker in ("country", "countries", "layover", "track-travel", "what-counts", "calendar-year-vs-rolling")):
        return "day-counting-and-country-models", "learn/how-to-track-travel-days.html"
    # A cluster pillar must be an article the related-links renderer can title
    # and link, so the general stay-limit explainer is the default pillar.
    return "country-stay-limits", "learn/overstaying-a-visa-or-stay-limit.html"


def jurisdiction(slug: str, cluster: str) -> str:
    if cluster == "schengen-mechanics":
        return "Schengen Area"
    if slug.startswith("uk-"):
        return "United Kingdom"
    if slug.startswith("us-virgin-islands-"):
        return "US Virgin Islands"
    if slug.startswith("saudi-arabia-"):
        return "Saudi Arabia"
    if slug.startswith("us-"):
        return "United States"
    names = {
        "nz-super": "New Zealand", "cyprus": "Cyprus", "denmark": "Denmark",
        "france": "France", "italy": "Italy", "qatar": "Qatar", "spain": "Spain",
        "switzerland": "Switzerland", "oman": "Oman", "hong-kong": "Hong Kong",
        "puerto-rico": "Puerto Rico",
        "uae": "United Arab Emirates", "turkiye": "Türkiye", "new-zealand": "New Zealand",
        "new-york": "New York", "new-jersey": "New Jersey", "north-dakota": "North Dakota",
        "rhode-island": "Rhode Island", "georgia-us": "Georgia (US state)",
        "canada": "Canada", "australia": "Australia", "netherlands": "Netherlands",
        "germany": "Germany", "india": "India", "norway": "Norway",
        "colombia": "Colombia", "indonesia": "Indonesia", "ireland": "Ireland",
        "mexico": "Mexico", "thailand": "Thailand", "destination-thailand": "Thailand",
    }
    for prefix, name in sorted(names.items(), key=lambda item: len(item[0]), reverse=True):
        if slug.startswith(prefix + "-"):
            return name
    match = re.match(r"([a-z]+(?:-[a-z]+)?)-(?:183|180|90|tax)", slug)
    return match.group(1).replace("-", " ").title() if match else "Multiple jurisdictions"


def verified_month(content: str) -> str | None:
    match = re.search(r"Last verified:\s*([A-Z][a-z]+)\s+(20\d{2})", content)
    if not match:
        return None
    return f"{match.group(2)}-{MONTHS[match.group(1)]:02d}"


def verification_date(record: dict[str, object], content: str) -> tuple[str | None, str | None]:
    exact = record.get("last_fact_verified")
    if exact is not None:
        try:
            parsed = date.fromisoformat(str(exact))
        except ValueError:
            raise SystemExit(f"{record['path']}: invalid last_fact_verified: {exact!r}")
        if parsed.isoformat() != exact:
            raise SystemExit(f"{record['path']}: last_fact_verified must use YYYY-MM-DD")
        return str(exact), "day"
    month = verified_month(content)
    return month, "month" if month else None


def review_due(verified: str | None, interval: int) -> str | None:
    if not verified:
        return None
    if len(verified) == 10:
        reviewed = date.fromisoformat(verified)
    else:
        year, number = map(int, verified.split("-"))
        reviewed = date(year, number, calendar.monthrange(year, number)[1])
    return (reviewed + timedelta(days=interval)).isoformat()


def review_by(record: dict[str, object]) -> tuple[str, str] | None:
    """A known date on which this page's facts are expected to go stale.

    The tier cadence answers "how volatile is this kind of claim in general".
    It cannot answer "this specific page says a thing starts in Q4 2026", and a
    page that describes a scheduled change is wrong from the day that change
    lands, not six months later. `review_by` lets a record name that date, and
    the earlier of the two wins.
    """
    declared = record.get("review_by")
    if declared is None:
        return None
    if not isinstance(declared, dict) or not declared.get("date") or not declared.get("reason"):
        raise SystemExit(f"{record['path']}: review_by needs both a date and a reason")
    try:
        date.fromisoformat(str(declared["date"]))
    except ValueError:
        raise SystemExit(f"{record['path']}: review_by.date is not an ISO date: {declared['date']!r}")
    return str(declared["date"]), str(declared["reason"])


def external_sources(content: str) -> list[str]:
    urls = re.findall(r'href="(https?://[^"#]+)', content)
    return sorted({url for url in urls if APP_STORE not in url and "atlasdays.app" not in url})


def structured_sources(record: dict[str, object], content: str) -> list[str]:
    """Source-owned URLs, with a compatibility fallback for unmigrated records."""
    declared = record.get("sources")
    if declared is None:
        return external_sources(content)
    urls = []
    for source in declared:
        if not isinstance(source, dict) or not source.get("url"):
            raise SystemExit(f"{record['path']}: invalid sources entry")
        urls.append(str(source["url"]))
    return sorted(set(urls))


def build() -> tuple[dict[str, object], dict[str, object], str]:
    source = json.loads(ARTICLES.read_text(encoding="utf-8"))
    editorial_entries = []
    cluster_entries = []
    for record in source["articles"]:
        if record.get("section") != "learn":
            continue
        path = str(record["path"])
        slug = Path(path).stem
        content = (SOURCE / str(record["content"])).read_text(encoding="utf-8")
        category = classify(slug)
        tier = record.get("review_tier")
        if tier not in REVIEW_TIERS:
            raise SystemExit(f"{path}: missing or invalid review_tier (expected 1, 2, or 3, got {tier!r})")
        risk, interval, status = REVIEW_TIERS[tier]
        cluster, pillar = cluster_for(slug, category)
        verified, precision = verification_date(record, content)
        sources = structured_sources(record, content)
        cadence_due = review_due(verified, interval)
        scheduled = review_by(record)
        due, trigger, trigger_reason = cadence_due, "tier-cadence", None
        if scheduled and (cadence_due is None or scheduled[0] < cadence_due):
            due, trigger, trigger_reason = scheduled[0], "known-change", scheduled[1]
        editorial_entries.append(
            {
                "path": path,
                "jurisdiction": jurisdiction(slug, cluster),
                "rule_category": category,
                "review_tier": tier,
                "risk_level": risk,
                "review_interval_days": interval,
                "last_fact_verified": verified,
                "verification_precision": precision,
                "next_review_due": due,
                "review_trigger": trigger,
                "review_trigger_reason": trigger_reason,
                "cadence_review_due": cadence_due,
                "source_urls": sources,
                "review_status": status if verified else "verification-missing",
                "review_notes": (
                    "Official-source review recorded in articles.json."
                    if precision == "day" else
                    "Migrated from the visible month-level verification label; record an exact date at the next substantive source review."
                ),
            }
        )
        cluster_entries.append(
            {
                "path": path,
                "cluster": cluster,
                "pillar": pillar,
                "primary_intent": description(record),
                "relationship": "pillar" if path == pillar else "supporting",
            }
        )

    editorial = {
        "schema_version": 1,
        "policy": {
            "fact_verification_is_separate_from_date_modified": True,
            "migration_note": "Legacy pages recorded only a verification month. Exact dates must be set only after a substantive official-source review.",
        },
        "articles": sorted(editorial_entries, key=lambda entry: entry["path"]),
    }
    clusters = {
        "schema_version": 1,
        "clusters": sorted(cluster_entries, key=lambda entry: entry["path"]),
    }
    ordered = sorted(editorial_entries, key=lambda entry: (entry["next_review_due"] or "0000", entry["path"]))
    queue_lines = [
        "# Editorial Review Queue", "", "Generated by `scripts/build_content_governance.py`.", "",
        "Tier 1 (volatile entry/visa rules) re-verifies every 6 months and tier 2 (stable statutory thresholds) yearly, both against official sources with an exact date recorded. Tier 3 (evergreen guides) takes a yearly light pass; the weekly link-rot check covers its sources in between. Work the months in order - each heading is one sitting.", "",
        "Legacy articles expose only a verification month. The next substantive review must record an exact date; cosmetic edits must not change it.", "",
    ]
    scheduled_entries = [entry for entry in ordered if entry["review_trigger"] == "known-change"]
    if scheduled_entries:
        queue_lines.extend([
            "## Brought forward by a known change", "",
            "These pages describe something scheduled to change. The tier cadence would review them later, which would leave them wrong in the meantime, so `review_by` in `articles.json` pulls the date forward.", "",
            "| Due | Article | Cadence would say | Why earlier |", "|---|---|---|---|",
        ])
        for entry in scheduled_entries:
            route = "/" + str(entry["path"]).removesuffix(".html")
            queue_lines.append(
                f"| {entry['next_review_due']} | [{entry['path']}]({route}) | "
                f"{entry['cadence_review_due'] or 'n/a'} | {entry['review_trigger_reason']} |"
            )
        queue_lines.append("")
    current_month = None
    for entry in ordered:
        due = entry["next_review_due"]
        month_heading = due[:7] if due else "Overdue: no verification recorded"
        if month_heading != current_month:
            if current_month is not None:
                queue_lines.append("")
            current_month = month_heading
            queue_lines.extend([f"## {month_heading}", "", "| Due | Tier | Article | Status | Sources |", "|---|---|---|---|---:|"])
        route = "/" + str(entry["path"]).removesuffix(".html")
        queue_lines.append(
            f"| {due or 'Now'} | {entry['review_tier']} | [{entry['path']}]({route}) | {entry['review_status']} | {len(entry['source_urls'])} |"
        )
    return editorial, clusters, "\n".join(queue_lines) + "\n"


def main() -> int:
    options = args()
    editorial, clusters, queue = build()
    expected = {
        EDITORIAL: json.dumps(editorial, indent=2, ensure_ascii=False) + "\n",
        CLUSTERS: json.dumps(clusters, indent=2, ensure_ascii=False) + "\n",
        QUEUE: queue,
    }
    stale = [path for path, value in expected.items() if not path.exists() or path.read_text(encoding="utf-8") != value]
    if options.check:
        if stale:
            print("Stale governance output:")
            for path in stale:
                print(f"  {path.relative_to(ROOT)}")
            return 1
        print(f"Checked {len(editorial['articles'])} editorial records and {len(clusters['clusters'])} cluster assignments.")
        return 0
    for path, value in expected.items():
        path.write_text(value, encoding="utf-8")
    print(f"Built {len(editorial['articles'])} editorial records and {len(clusters['clusters'])} cluster assignments.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
