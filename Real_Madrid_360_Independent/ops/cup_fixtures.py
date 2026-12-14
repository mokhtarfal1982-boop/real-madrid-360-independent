"""Merge officially sourced cup fixtures outside the PD/CL provider feed."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

def stamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Missing kickoff timezone")
    return result

def merge_cup(matches, config, names):
    if config["schema"] != "rm360-official-cup/1":
        raise ValueError("Invalid cup fixture schema")
    verified = stamp(config["verifiedAt"])
    if verified > datetime.now(timezone.utc):
        raise ValueError("Future verification date")
    base = {row["id"]: row for row in matches if row["c"] != "cup"}
    old_cup = {row["id"]: row for row in matches if row["c"] == "cup"}
    seen = set()
    for row in config["matches"]:
        item_id = row["id"]
        if (not re.fullmatch(r"[0-9]{4,12}", item_id) or item_id in base or item_id in seen
                or row["c"] != "cup" or row["h"] not in names or row["a"] not in names
                or (row["h"] == "RMA") == (row["a"] == "RMA") or row["tc"] is not True):
            raise ValueError("Invalid official cup fixture: " + item_id)
        kickoff = stamp(row["d"])
        notes = row["notes"]
        source = urlsplit(notes["source"]["url"])
        if (source.scheme != "https" or source.netloc not in {"rfef.es", "www.realmadrid.com"}
                or not 0 < len(notes["round"].strip()) <= 30 or not 0 < len(notes["venue"].strip()) <= 60
                or not 0 < len(notes["source"]["label"].strip()) <= 80):
            raise ValueError("Invalid official cup source or venue")
        has_score = "hs" in row or "as" in row
        if has_score and (kickoff > datetime.now(timezone.utc)
                          or not all(type(row.get(k)) is int and 0 <= row[k] <= 20 for k in ("hs", "as"))):
            raise ValueError("Invalid cup score")
        prior = old_cup.get(item_id)
        if prior and ((row["h"], row["a"]) != (prior["h"], prior["a"])
                      or ("hs" in prior and (row.get("hs"), row.get("as")) != (prior["hs"], prior["as"]))):
            raise ValueError("Cup fixture identity or final score changed")
        seen.add(item_id)
        base[item_id] = row
    if not set(old_cup) <= seen:
        raise ValueError("Existing official cup fixtures missing")
    return sorted(base.values(), key=lambda m: (stamp(m["d"]), m["id"])), verified

if __name__ == "__main__":
    # Seed the generated feed without updating provider standings or results.
    feed = Path("site/feed/matches.json")
    data = json.loads(feed.read_text())
    config = json.loads(Path("ops/cup_fixtures.json").read_text())
    names = set(re.findall(r"(\w+):\s*\['", Path("src/js/00-teams.js").read_text()))
    data["matches"], verified = merge_cup(data["matches"], config, names)
    data["updatedAt"] = max(stamp(data["updatedAt"]), verified).isoformat()
    feed.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
