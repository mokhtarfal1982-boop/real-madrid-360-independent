"""Read-only mapping discovery. No production writes."""
import os, json, re, time
from pathlib import Path
from datetime import datetime, timezone, timedelta
from urllib.request import Request, urlopen

ROOT = Path(".")
OUT = Path(os.environ["RUNNER_TEMP"]) / "rm360-bootstrap"
OUT.mkdir(exist_ok=True)
TOKEN = os.environ["FOOTBALL_DATA_TOKEN"]
if not TOKEN:
    raise SystemExit("Missing FOOTBALL_DATA_TOKEN")
def api(path):
    time.sleep(7)
    with urlopen(Request("https://api.football-data.org/v4/" + path,
                         headers={"X-Auth-Token": TOKEN}), timeout=45) as response:
        if response.status != 200:
            raise RuntimeError("HTTP " + str(response.status))
        return json.load(response)
def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
def dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))
def save(name, obj):
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

tables = read("site/feed/tables.json")
matches = read("site/feed/matches.json")["matches"]
# Exact code candidates only; aliases and Arabic labels require human review.
codes = {k: {r["t"] for r in tables[k]} for k in ("liga", "ucl")}
match_codes = {k: {m[x] for m in matches if m["c"] == k for x in ("h","a")} for k in codes}
labels = {}
for p in Path("src").rglob("*.js"):
    s = p.read_text(encoding="utf-8")
    for code, label in re.findall(r"""['"]?([A-Z0-9]{2,4})['"]?\s*:\s*['"]([^'"]*[\u0600-\u06ff][^'"]*)['"]""", s):
        labels.setdefault(code, set()).add(label)
report = {"teams": [], "matches": [], "unmatched_site_matches": [], "warnings": []}
seen = set()
for comp, kind, count in [("PD","liga",20), ("CL","ucl",36)]:
    teams = api(f"competitions/{comp}/teams")["teams"]
    standings = api(f"competitions/{comp}/standings")["standings"]
    save(comp+"-teams.json", teams)
    save(comp+"-standings.json", standings)
    rows = [r for g in standings if g["type"]=="TOTAL" for r in g["table"]]
    if len(rows)!=count or len({r["team"]["id"] for r in rows})!=count:
        report["warnings"].append(f"{comp}: expected {count} unique TOTAL standings rows; got {len(rows)}")
    rm = [t for t in teams if t.get("name")=="Real Madrid CF"]
    if len(rm)!=1:
        raise RuntimeError(f"{comp}: cannot uniquely identify Real Madrid CF")
    rm_id=rm[0]["id"]
    data=api(f"teams/{rm_id}/matches?competitions={comp}&season={2026}")["matches"]
    save(comp+"-matches.json", data)
    by_id={t["id"]:t for t in teams}
    by_id.update({r["team"]["id"]:r["team"] for r in rows if r["team"]["id"] not in by_id})
    for t in by_id.values():
        tla=t.get("tla")
        report["teams"].append({"competition":comp,"id":t["id"],"name":t["name"],"TLA":tla,
          "table_code_candidate":tla if tla in codes[kind] else None,
          "match_code_candidate":tla if tla in match_codes[kind] else None,
          "arabic_candidates":sorted(labels.get(tla,set())),
          "in_standings":any(r["team"]["id"]==t["id"] for r in rows)})
    for m in data:
        h,a=m["homeTeam"],m["awayTeam"]
        def code(t):
            return "RMA" if t["id"]==rm_id else (t.get("tla") or by_id.get(t["id"],{}).get("tla"))
        candidates=[x for x in matches if x["c"]==kind and abs((dt(x["d"])-dt(m["utcDate"])).total_seconds())<=36*3600]
        exact=[x for x in candidates if x["h"]==code(h) and x["a"]==code(a)]
        pair=exact[0]["id"] if len(exact)==1 else None
        if pair in seen:
            report["warnings"].append("Duplicate proposed site ID: "+pair)
            pair=None
        if pair: seen.add(pair)
        report["matches"].append({"competition":comp,"fd_id":m["id"],"site_id_candidate":pair,
            "utcDate":m["utcDate"],"ast":dt(m["utcDate"]).astimezone(timezone(timedelta(hours=3))).isoformat(),
            "home":h,"away":a,"nearby_site_candidates":candidates,"status":m["status"],
            "goal_events_present":"goals" in m,"goal_events_count":len(m.get("goals") or [])})
report["unmatched_site_matches"]=[m for m in matches if m["id"] not in seen]
report["site_arabic_candidates"]={k:sorted(v) for k,v in labels.items()}
report["site_table_codes"]={k:sorted(v) for k,v in codes.items()}
report["site_match_codes"]={k:sorted(v) for k,v in match_codes.items()}
save("mapping-report.json", report)
def cell(v):
    return str(v if v is not None else "UNMAPPED").replace("|","\\|").replace("\n"," ")
with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
    f.write("# RM360 read-only bootstrap\n\nAll matches and aliases are proposals, not approved mappings.\n\n")
    f.write("| Competition | FD ID | Name | TLA | Table code | Match code | Arabic candidates |\n|---|---|---|---|---|---|---|\n")
    for t in report["teams"]:
        f.write("| "+" | ".join(cell(t[k]) for k in ("competition","id","name","TLA","table_code_candidate","match_code_candidate","arabic_candidates"))+" |\n")
    f.write("\n| Competition | FD match ID | Site ID | AST | Home | Away | Nearby site IDs | Goal events |\n|---|---|---|---|---|---|---|---|\n")
    for m in report["matches"]:
        f.write("| "+" | ".join(map(cell,[m["competition"],m["fd_id"],m["site_id_candidate"],m["ast"],m["home"]["name"],m["away"]["name"],[x["id"] for x in m["nearby_site_candidates"]],m["goal_events_count"]]))+" |\n")
    f.write("\nUnmatched site IDs: "+cell([m["id"] for m in report["unmatched_site_matches"]])+"\n\nWarnings: "+cell(report["warnings"])+"\n")
if report["warnings"]:
    raise SystemExit("Bootstrap validation warnings; inspect artifact")
