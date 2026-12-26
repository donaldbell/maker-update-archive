"""
Saves the Approved rows from the "Maker Update Archive Desk" Airtable base
into data/desk_approved.json, which build_site_data_from_airtable.py adds to
the site.

How to run it:
  1. Export the desk's Items table as JSON with the Airtable connector in
     Claude Code (list_records_for_table, every field, no filter). If the
     export comes in several pages, pass every page.
  2. python3 import_approved_rows.py export.json [export-page-2.json ...]
  3. python3 build_site_data_from_airtable.py

The output is replaced on every run, so changing a row from Approved back to
To review or Skip takes it off the site at the next build.
"""
import json
import sys
from collections import Counter
from pathlib import Path

OUT = Path(__file__).parent / "data" / "desk_approved.json"

FIELDS = {
    "title": "fldkHVgQ2rVQ6cH8L",
    "review": "fldsRT29Ok1NKoemC",
    "creator": "fldAuETAewPF1fpSu",
    "category": "fldesLiUMVrKSaMC2",
    "tags": "fldfnLCP2qwCWBPiK",
    "synopsis": "fldfsiLRMAfgCA5tR",
    "episode_number": "fldogtIJLI8pjuZ4D",
    "episode_date": "fldSsN9UPOnhOyhZi",
    "edition": "fld6xmCO6R3kIOjDU",
    "source_url": "fldYWRhXlJzDOXMY1",
    "secondary_urls": "fldO9uiCvdbgaaZFY",
    "episode_video_url": "fldLMqrskaKIohIrR",
    "episode_blog_url": "fldSp0YHmMgUxnknM",
    "original_record_id": "fldpdeEa459TMQDBp",
}
REVIEW_CHOICES = {"To review", "Approved", "Skip"}


def plain(value):
    """Select fields arrive as {"name": ...} objects; keep just the name."""
    if isinstance(value, dict):
        return value["name"]
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value.strip() if isinstance(value, str) else value


def convert(record):
    cells = {name: plain(record["cellValuesByFieldId"].get(fid)) for name, fid in FIELDS.items()}
    original = cells["original_record_id"] or None
    return {
        # Rows that came from a season base keep their original ID, so the
        # build can swap the approved version in for the original.
        "airtable_record_id": original or record["id"],
        "desk_record_id": record["id"],
        "season": None,
        "title": cells["title"] or "",
        "creator": cells["creator"] or None,
        "category": cells["category"],
        "tags": cells["tags"] or [],
        "synopsis": cells["synopsis"] or None,
        "confidence": "high",
        "episode_number": cells["episode_number"],
        "episode_date": cells["episode_date"],
        "edition": cells["edition"] or "main",
        "source_url": cells["source_url"] or None,
        "secondary_urls": (cells["secondary_urls"] or "").split(),
        "episode_video_url": cells["episode_video_url"] or None,
        "episode_blog_url": cells["episode_blog_url"] or None,
    }


def load_export(paths):
    records, expected = {}, 0
    for path in paths:
        page = json.loads(Path(path).read_text(encoding="utf-8"))
        records.update((r["id"], r) for r in page["records"])
        expected = max(expected, page.get("metadata", {}).get("totalRecordCount", 0))
    if not records or len(records) < expected:
        # A partial export would silently take approved rows off the site.
        sys.exit(f"Incomplete export: {len(records)} of {expected} rows. Nothing was changed.")
    return list(records.values())


def main(paths):
    if not paths:
        sys.exit(__doc__)
    records = load_export(paths)
    reviews = Counter(plain(r["cellValuesByFieldId"].get(FIELDS["review"])) for r in records)
    unknown = set(reviews) - REVIEW_CHOICES - {None}
    if unknown:
        sys.exit(f"Unexpected Review values {unknown}. Nothing was changed.")

    approved = [convert(r) for r in records
                if plain(r["cellValuesByFieldId"].get(FIELDS["review"])) == "Approved"]
    repeated = [i for i, n in Counter(r["airtable_record_id"] for r in approved).items() if n > 1]
    if repeated:
        sys.exit(f"Two approved rows share an Original Record ID: {repeated}. Nothing was changed.")
    approved.sort(key=lambda r: (r["episode_date"] or "", r["desk_record_id"]))

    OUT.write_text(json.dumps(approved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"desk rows: {len(records)} {dict(reviews)}")
    print(f"wrote {OUT}: {len(approved)} approved rows")


if __name__ == "__main__":
    main(sys.argv[1:])
