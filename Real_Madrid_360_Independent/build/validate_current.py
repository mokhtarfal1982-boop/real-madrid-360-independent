import json
import os
import re
import sys


def main(out_path):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    override_path = os.path.join(root, "build", "current_overrides.json")
    data_path = os.path.join(out_path, "data-3.js")

    with open(override_path, "r", encoding="utf-8") as f:
        overrides = json.load(f)
    with open(data_path, "r", encoding="utf-8") as f:
        text = f.read()

    m = re.search(r"d\.absences=(\[.*?\]);d\.absencesSource=", text)
    if not m:
        raise RuntimeError("Validation failed: absences payload not found in data-3.js")
    deployed_absences = json.loads(m.group(1))

    expected_absences = overrides.get("absences", [])
    if deployed_absences != expected_absences:
        raise RuntimeError(
            "Validation failed: generated absences do not match current_overrides.json"
        )

    names = [x.get("name") for x in deployed_absences]
    if "إيدير ميليتاو" in names:
        raise RuntimeError("Validation failed: Eder Militao is still listed as absent")

    for removed_id in overrides.get("removeFallbackNewsIds", []):
        if removed_id in text:
            raise RuntimeError(
                f"Validation failed: stale fallback news id still present: {removed_id}"
            )

    from pathlib import Path
    dist = Path(out_path)
    feed = Path(root) / "site" / "feed"
    tables = json.loads((feed / "tables.json").read_text())
    matches = json.loads((feed / "matches.json").read_text())
    meta = json.loads((dist / "data-1.js").read_text().split("window.RM360_DATA=", 1)[1].strip().rstrip(";"))
    table_js = (dist / "data-2.js").read_text()
    liga = json.loads(table_js.split("d.liga=", 1)[1].split(";d.ucl=", 1)[0])
    ucl = json.loads(table_js.split(";d.ucl=", 1)[1].split(";})", 1)[0])
    if meta["matches"] != matches["matches"] or liga != tables["liga"] or ucl != tables["ucl"]:
        raise RuntimeError("Bundled sports data differs from verified feed")
    if meta["tablesUpdatedAt"] != tables["updatedAt"] or meta["dataSource"] != tables.get("source", "SportRadar"):
        raise RuntimeError("Bundled attribution or freshness differs from feed")
    for name in ("matches.json", "tables.json"):
        if json.loads((dist / "feed" / name).read_text()) != json.loads((feed / name).read_text()):
            raise RuntimeError("Published feed differs: " + name)
    print("VALIDATION OK: bundled fixtures, standings, attribution and published feed match")
    print("VALIDATION OK: current squad-status data matches overrides")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dist")
