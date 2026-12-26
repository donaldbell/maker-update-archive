"""
Rebuilds docs/data.json from Donald's current, actively-edited Airtable
data (data/airtable_live_snapshot.json), instead of the older locally-
generated data/searchable_dataset.json.

Applies the same hygiene rules as final_cleanup.py's Airtable-import pass
(bare-URL-title companion-link merge, commentary/event junk exclusion,
zero-tag drop), adapted to the Airtable pull.

Companion-link order (fixed 2026-12-25): a bare-URL row belongs to the
item listed just above it in the original show sheet. Airtable returns
records in record-ID order, NOT sheet order, so "the row above" has to be
looked up in data/to_tag.csv (tab + row_index). Using Airtable's own order
attached 96 of 98 companion links to a project from the wrong episode.

Chapter timestamps (fixed 2026-12-25): the show sheets store "m:ss" in
cells Excel reads as "h:mm", so every &t= value in Airtable is 60x too
large (3:07 -> 11220s). fix_timestamp() corrects this at build time. If
the values are ever corrected in Airtable itself, remove that call.

Shorts exclusion: the Airtable schema has no `section` field, so Shorts
rows can't be identified the way final_cleanup.py did it (section=="short").
As a proxy, titles are cross-checked against the known Shorts-title set
recovered from data/to_tag.csv's `section` column (still available locally,
independent of Airtable). This is title-based, not row-identity-based, so
it's an approximation: a handful of titles do legitimately recur across
different episodes for non-Shorts content, and any of those would be
excluded too if they happen to collide with a Shorts title. Traded off
deliberately in favor of catching the ~171 Shorts rows confirmed present
in Donald's current Airtable data (spot-checked against the original
343-row Shorts exclusion) over leaving them all in.

No-source-URL exclusion: reapplies the "no source URL = not useful, drop
it" rule from the 2026-09-09 pass (drop_no_source_url.py) -- this rebuild
had dropped it, letting 82 no-source-URL rows back into the live dataset.

Year-end/best-of recap duplicate exclusion (2026-09-16): year-end and
"favorite projects of <year>" episodes re-mention projects already
featured earlier that same year, creating duplicate entries pointing at
the same source. Donald wants those duplicates gone from the site while
the original debut-episode entry stays put. The Airtable schema carries
no episode title or "is this a recap episode" flag, so recap episodes are
identified via data/to_tag.csv's `special_type` column (best_of /
year_end / favorites_roundup), cross-referenced by episode_number.

This is a DUPLICATE exclusion, not a blanket episode exclusion: a recap
row is only dropped if a matching source_url or exact title is also found
on a non-recap row elsewhere in the CURRENT Airtable data. An earlier
version of this rule dropped every row from a recap episode outright, on
the assumption (verified against data/to_tag.csv, the older pre-Airtable
source) that recap rows always duplicate an earlier row. But to_tag.csv
predates a lot of Donald's manual Airtable cleanup, and 8 of the 57 recap
rows in the live Airtable snapshot turned out to have no surviving
duplicate anywhere else in the current data -- their original debut-
episode row is already gone (dropped in some earlier cleanup pass before
this snapshot), so the recap mention is now the ONLY surviving record of
that project (e.g. "Introducing the Raspberry Pi Pico", ep263). Blanket-
excluding those would delete real content, not dedupe it, so they're kept.

Approved desk rows (added 2026-12-25): rows marked Approved in the "Maker
Update Archive Desk" base are saved to data/desk_approved.json by
import_approved_rows.py and added here. A row that started in a season base
replaces its original. Approved rows skip the title-based exclusions
(commentary, events, Shorts), since a person has already decided on them, and
skip fix_timestamp(), since their chapter times are already correct. The
duplicate, no-tags and no-source rules still apply, and every approved row
left off the site is listed with the reason when the build runs.
"""
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter, defaultdict

ROOT = Path(__file__).parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"
URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def load_shorts_titles():
    with open(DATA / "to_tag.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return {r["title_guess"].strip() for r in rows if r["section"] == "short" and r["title_guess"].strip()}


TIMESTAMP_RE = re.compile(r"([?&]t=)(\d+)s?")


def fix_timestamp(url):
    """Undo the h:mm / m:ss mix-up in an episode deep link."""
    def repl(m):
        seconds = int(m.group(2))
        if seconds % 60:
            raise ValueError(f"timestamp is not a multiple of 60, already corrected? {url}")
        return f"{m.group(1)}{seconds // 60}s"

    return TIMESTAMP_RE.sub(repl, url) if url else url


def add_approved_rows(records):
    """Add approved desk rows, replacing the season-base row each came from."""
    path = DATA / "desk_approved.json"
    approved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    by_id = {r["airtable_record_id"]: r for r in approved}
    combined = [by_id.pop(r["airtable_record_id"], r) for r in records]
    return combined + list(by_id.values()), approved


def load_companion_parent_titles():
    """Map (episode_number, bare URL title) -> titles listed above it, nearest first."""
    by_tab = defaultdict(list)
    with open(DATA / "to_tag.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            by_tab[(r["source_file"], r["tab"])].append(r)
    parents = {}
    for rows in by_tab.values():
        rows.sort(key=lambda r: int(r["row_index"]))
        for i, r in enumerate(rows):
            title = r["title_guess"].strip()
            if not URL_RE.match(title) or not r["episode_number"].strip():
                continue
            above = []
            for cand in reversed(rows[:i]):
                # A link never belongs to an item in a different show section.
                if cand["section"] != r["section"]:
                    break
                cand_title = cand["title_guess"].strip()
                if cand_title and not URL_RE.match(cand_title):
                    above.append((cand_title, cand["primary_url"].strip()))
            parents[(int(r["episode_number"]), title)] = above
    return parents


RECAP_SPECIAL_TYPES = {"best_of", "year_end", "favorites_roundup"}

# Episodes 65 and 213 are also year-end recap shows but predate/missed the
# to_tag.csv special_type tagging pass. Found by scanning every Dec/Jan
# episode for what fraction of its rows duplicate a source_url or title
# found elsewhere: 65 (89%) and 213 (83%, one row literally titled "Best
# of 2020 - Adafruit Edition") sit with the confirmed recap episodes
# (79-100%), while every other Dec/Jan episode tops out at 33% -- a clean
# cliff, not a judgment call.
MANUAL_RECAP_EPISODE_NUMBERS = {65, 213}


def load_recap_episode_numbers():
    with open(DATA / "to_tag.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    nums = set(MANUAL_RECAP_EPISODE_NUMBERS)
    for r in rows:
        if r["special_type"] in RECAP_SPECIAL_TYPES and r["episode_number"].strip():
            try:
                nums.add(int(r["episode_number"]))
            except ValueError:
                pass
    return nums

COMMENTARY_EXCLUDE_TITLES = {
    "Shoutout",
    "Shout Out",
    "Thanks to everyone who liked or commented or shared a Maker Update this year. Big thanks to DigiKey.",
    "Happy new year! We'll see you soon.",
    "Maybe a teaser for the full year in review show?",
    "Use code: MAKER30 for 30% off entire purchase of any items (excluding subscriptions).",
    "Move to Fridays, every other week. Work at ADSK.",
}

EVENT_EXCLUDE_TITLES = {
    "2018 Midwest RepRap Festival 3/23-25",
    "Market St. Prototyping Festival",
    "Eyeo Festival June 3-6",
    "Plotter People Meetup #2",
    "Maker Music Festival",
    "Chimera Arts launches First Annual “Maker Music Festival” Saturday, October 13th, 2018",
    "2023 Open Hardware Summit",
    "LLUM BCN Light Festival",
    "Donald talks at EBMF",
    "Moat Boat Paddle Battle",
}

EXCLUDE_TITLES = COMMENTARY_EXCLUDE_TITLES | EVENT_EXCLUDE_TITLES


def main():
    with open(DATA / "airtable_live_snapshot.json", encoding="utf-8") as f:
        season_records = json.load(f)
    records, approved = add_approved_rows(season_records)
    approved_ids = {r["airtable_record_id"] for r in approved}

    shorts_titles = load_shorts_titles()
    recap_episode_numbers = load_recap_episode_numbers()

    # A recap row is only a duplicate-drop candidate if the same source_url
    # or exact title also appears on a non-recap row -- see docstring above
    # for why this can't be a blanket per-episode exclusion.
    nonrecap_urls = {
        (r["source_url"] or "").strip()
        for r in records
        if r["episode_number"] not in recap_episode_numbers and (r["source_url"] or "").strip()
    }
    nonrecap_titles = {
        (r["title"] or "").strip().lower()
        for r in records
        if r["episode_number"] not in recap_episode_numbers and (r["title"] or "").strip()
    }

    # Titles can be edited in Airtable, so parents are found by title or URL.
    by_episode = defaultdict(list)
    for r in records:
        by_episode[r["episode_number"]].append(r)
    parent_titles = load_companion_parent_titles()

    drop_reasons = Counter()
    drop_reason_by_id = {}
    pre_drop = set()
    for r in records:
        title = (r["title"] or "").strip()
        url = (r["source_url"] or "").strip()
        is_approved = r["airtable_record_id"] in approved_ids
        if title in EXCLUDE_TITLES and not is_approved:
            pre_drop.add(r["airtable_record_id"])
            drop_reasons["commentary_or_event"] += 1
        elif title in shorts_titles and not is_approved:
            pre_drop.add(r["airtable_record_id"])
            drop_reasons["shorts_segment"] += 1
        elif r["episode_number"] in recap_episode_numbers and (
            (url and url in nonrecap_urls) or (title and title.lower() in nonrecap_titles)
        ):
            pre_drop.add(r["airtable_record_id"])
            drop_reasons["year_review_recap_duplicate"] += 1
            drop_reason_by_id[r["airtable_record_id"]] = "repeats an item from an earlier episode"

    consumed = set()
    merged_count = 0
    orphaned_count = 0

    for r in records:
        rid = r["airtable_record_id"]
        title = (r["title"] or "").strip()
        if rid in pre_drop or not URL_RE.match(title):
            continue
        # Only the item directly above counts. If it has since been pruned from
        # Airtable, its companion link goes too rather than sliding onto an
        # unrelated project.
        parent = None
        for cand_title, cand_url in parent_titles.get((r["episode_number"], title), [])[:1]:
            for cand in by_episode[r["episode_number"]]:
                if cand["airtable_record_id"] in pre_drop or cand is r:
                    continue
                same_title = (cand["title"] or "").strip() == cand_title
                same_url = cand_url and (cand["source_url"] or "").strip() == cand_url
                if same_title or same_url:
                    parent = cand
                    break
        consumed.add(rid)
        drop_reason_by_id[rid] = "its title is only a link"
        if parent is None:
            drop_reasons["orphaned_url_row"] += 1
            orphaned_count += 1
            continue
        extra_url = (r["source_url"] or title).strip()
        if extra_url and extra_url not in parent["secondary_urls"]:
            parent["secondary_urls"].append(extra_url)
        merged_count += 1

    # Both checked post-merge (not pre_drop) so a companion row whose own
    # source_url/tags happen to be blank still gets a chance to be merged
    # into its parent first -- checking these too early was the bug that
    # silently dropped ~120 companion links in an earlier version of this
    # pipeline (final_cleanup.py, 2026-09-07).
    zero_tag_drop = set()
    no_source_drop = set()
    for r in records:
        rid = r["airtable_record_id"]
        if rid in pre_drop or rid in consumed:
            continue
        if not r["tags"]:
            zero_tag_drop.add(rid)
            drop_reasons["zero_tag"] += 1
            drop_reason_by_id[rid] = "it has no tags"
        elif not (r["source_url"] or "").strip():
            no_source_drop.add(rid)
            drop_reasons["no_source_url"] += 1
            drop_reason_by_id[rid] = "it has no Source URL"

    drop_set = pre_drop | consumed | zero_tag_drop | no_source_drop
    kept = [r for r in records if r["airtable_record_id"] not in drop_set]

    # Global duplicate-source cleanup (2026-09-16): outside of recap
    # episodes, some projects get re-mentioned in a later regular episode
    # (e.g. a product revisited months later). Donald wants the earlier/
    # original mention kept and later ones dropped. Only applies across
    # DIFFERENT episodes -- two rows sharing a URL within the SAME episode
    # are almost always one source video/page covering two distinct
    # topics, not a re-mention, and are left alone (episodes 187, 199,
    # 215, 312 all had this shape on inspection). A couple of shared URLs
    # are excluded as known non-duplicates, spot-checked individually
    # rather than guessed: a generic magazine "browse all issues" landing
    # page (two different issues, not the same one twice), a community
    # post URL covering two differently-named creator projects, and a
    # persistent robot-platform page whose two mentions name different
    # named robots.
    NOT_DUPLICATE_SHARED_URLS = {
        "https://hackspace.raspberrypi.org/issues",
        "https://community.makezine.com/share/nick-brewer/vintage-intercom-echo-5d90bd?ref=platform&ref_id=18265_trending___&offset=24",
        "https://letsrobot.tv/robocaster/makerdonald/robot/67834441",
    }

    by_url_kept = defaultdict(list)
    for r in kept:
        u = (r["source_url"] or "").strip()
        if u:
            by_url_kept[u].append(r)

    global_dup_drop = set()
    for url, group in by_url_kept.items():
        if url in NOT_DUPLICATE_SHARED_URLS or len(group) < 2:
            continue
        # Keyed on (episode_number, episode_date), not episode_number alone:
        # episodes 81-84 and 495 each cover two distinct air dates under the
        # same episode_number (a numbering glitch in the source data), so
        # episode_number alone would wrongly treat those as one episode and
        # skip real cross-episode duplicates.
        episode_keys = {(r["episode_number"], r["episode_date"]) for r in group}
        if len(episode_keys) < 2:
            continue  # same-episode co-listing, not a cross-episode re-mention
        earliest_key = min(episode_keys, key=lambda k: (k[1] or "", k[0] or 0))
        for r in group:
            if (r["episode_number"], r["episode_date"]) != earliest_key:
                global_dup_drop.add(r["airtable_record_id"])
                drop_reasons["global_duplicate_source"] += 1
                drop_reason_by_id[r["airtable_record_id"]] = (
                    f"same Source URL as an item from episode {earliest_key[0]}")

    kept = [r for r in kept if r["airtable_record_id"] not in global_dup_drop]
    drop_set = drop_set | global_dup_drop

    items = []
    for r in kept:
        items.append({
            "id": r["airtable_record_id"],
            "title": r["title"],
            "creator": r["creator"],
            "category": r["category"],
            "tags": r["tags"],
            "synopsis": r["synopsis"],
            "confidence": r["confidence"],
            "episode_number": r["episode_number"],
            "episode_date": r["episode_date"],
            "edition": r["edition"],
            "source_url": r["source_url"],
            "secondary_urls": r["secondary_urls"],
            "episode_video_url": (
                r["episode_video_url"] if r["airtable_record_id"] in approved_ids
                else fix_timestamp(r["episode_video_url"])),
            "episode_blog_url": r["episode_blog_url"],
        })

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(items),
        "items": items,
    }

    out_path = DOCS / "data.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    size_kb = out_path.stat().st_size / 1024
    print(f"starting records: {len(season_records)} from season bases, "
          f"{len(approved)} approved desk rows")
    print(f"URL-companion rows merged into parent: {merged_count}")
    print(f"URL-companion rows orphaned (dropped): {orphaned_count}")
    print(f"drop reasons: {dict(drop_reasons)}")
    print(f"total dropped: {len(drop_set)}")
    print(f"wrote {out_path}: {len(items)} items, {size_kb:.0f} KB")
    left_out = [r for r in approved if r["airtable_record_id"] in drop_set]
    print(f"approved rows on the site: {len(approved) - len(left_out)} of {len(approved)}")
    for r in left_out:
        print(f"  NOT on the site: ep {r['episode_number']} {r['title']!r}: "
              f"{drop_reason_by_id[r['airtable_record_id']]}")


if __name__ == "__main__":
    main()
