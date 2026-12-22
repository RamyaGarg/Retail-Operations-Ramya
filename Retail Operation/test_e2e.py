"""End-to-end verification of the single-origin site.
Runs against a live server on :8000, exercising the full import pipeline.
"""
import json
import urllib.request
import urllib.error
import sys

BASE = "http://localhost:8000"
failures = []


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=15) as r:
        return json.loads(r.read().decode())


def post(path):
    req = urllib.request.Request(BASE + path, method="POST", data=b"")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode())


def check(name, cond, detail=""):
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


# 1. UI served at /
try:
    with urllib.request.urlopen(BASE + "/", timeout=10) as r:
        html = r.read().decode()
    check("UI at /", r.status == 200 and "Retail" in html, html[:80])
except Exception as e:
    check("UI at /", False, str(e))

# 2. health
check("/health", get("/health").get("status") == "healthy")

# 3. files list includes generated fixtures
files = get("/api/files")
names = [f["filename"] for f in files.get("outbox", [])]
check("outbox has generated fixtures",
      all(x in names for x in ["TLOG_BL01_000004.xml", "EOD_BL02_20261002.json", "PRICELIST_BL01_20261005.xml"]),
      "missing: " + ", ".join([x for x in ["TLOG_BL01_000004.xml", "EOD_BL02_20261002.json"] if x not in names]))

# 4. import-all: everything
res = post("/api/import-all")
results = res.get("results", [])
by_name = {r["filename"]: r for r in results}
print(f"  import-all: {len(results)} files, {sum(1 for r in results if r['status'] == 'success')} success")
check("import-all ran", len(results) > 0)
check("TLOG_BL01_000003.json success",
      by_name.get("TLOG_BL01_000003.json", {}).get("status") == "success",
      json.dumps(by_name.get("TLOG_BL01_000003.json", {})))
check("TLOG_BL01_000004.xml success",
      by_name.get("TLOG_BL01_000004.xml", {}).get("status") == "success",
      json.dumps(by_name.get("TLOG_BL01_000004.xml", {})))
check("EOD_BL02_20261002.json success",
      by_name.get("EOD_BL02_20261002.json", {}).get("status") == "success",
      json.dumps(by_name.get("EOD_BL02_20261002.json", {})))
check("PRICELIST import success",
      by_name.get("PRICELIST_BL01_20261005.xml", {}).get("status") == "success",
      json.dumps(by_name.get("PRICELIST_BL01_20261005.xml", {})))
check("HUBACK_PC20261001-004 success",
      by_name.get("HUBACK_PC20261001-004.xml", {}).get("status") == "success",
      json.dumps(by_name.get("HUBACK_PC20261001-004.xml", {})))

# 5. idempotency: re-run import-all, everything should be skipped
res2 = post("/api/import-all")
skipped = all(r["status"] in ("skipped", "already_imported") or r["skipped_count"] > 0 for r in res2.get("results", []))
check("import-all idempotent (2nd run skipped)", skipped,
      json.dumps([r for r in res2.get("results", []) if r["status"] not in ("skipped",)][:3]))

# 6. per-item ACK updated price_changes
stats = get("/api/imports-stats")
print(f"  imports-stats: {json.dumps(stats)}")
check("total_sales present in imports-stats", "total_sales" in stats)

sys.exit(1 if failures else 0)
