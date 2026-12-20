import datetime
import json
import os
import urllib.request
import yfinance as yf

FRED_KEY = os.environ["FRED_API_KEY"]
SNAPSHOT_PATH = "snapshot.json"

def fred_latest(series_id, count=1):
    url = (
        f"https://api.stlouisfed.org/fred/series/observations"
        f"?series_id={series_id}&api_key={FRED_KEY}&file_type=json"
        f"&sort_order=desc&limit={count}"
    )
    with urllib.request.urlopen(url, timeout=15) as r:
        obs = json.loads(r.read().decode())["observations"]
    vals = [o for o in obs if o["value"] != "."]
    return vals

def fred_yoy(series_id):
    obs = fred_latest(series_id, count=15)
    if len(obs) < 13:
        return None, None
    cur = float(obs[0]["value"])
    prev_yr = float(obs[12]["value"])
    return round(((cur / prev_yr) - 1) * 100, 1), obs[0]["date"]

with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
    snap = json.load(f)

now_iso = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
snap["exportedAt"] = now_iso

# --- 1. Update FRED Macro & Yield Series ---
macro_by_id = {m["id"]: m for m in snap.get("macroVariables", [])}

if "fed_funds" in macro_by_id:
    hi = fred_latest("DFEDTARU", 1)
    lo = fred_latest("DFEDTARL", 1)
    if hi and lo:
        macro_by_id["fed_funds"]["current"] = f"{float(lo[0]['value']):.2f}%–{float(hi[0]['value']):.2f}%"
        macro_by_id["fed_funds"]["releaseDate"] = hi[0]["date"]

for mid, sid in [("unrate", "UNRATE"), ("umich", "UMCSENT")]:
    if mid in macro_by_id:
        res = fred_latest(sid, 1)
        if res:
            val = float(res[0]["value"])
            macro_by_id[mid]["current"] = f"{val:.1f}%" if mid == "unrate" else f"{val:.1f}"
            macro_by_id[mid]["releaseDate"] = res[0]["date"]

if "cpi" in macro_by_id:
    yoy, dt = fred_yoy("CPIAUCSL")
    core_yoy, _ = fred_yoy("CPILFESL")
    if yoy is not None:
        macro_by_id["cpi"]["current"] = f"{yoy:.1f}% YoY"
        macro_by_id["cpi"]["releaseDate"] = dt
        if core_yoy is not None:
            macro_by_id["cpi"]["subValue"] = f"Core CPI: {core_yoy:.1f}% YoY"

if "core_pce" in macro_by_id:
    yoy, dt = fred_yoy("PCEPILFE")
    if yoy is not None:
        macro_by_id["core_pce"]["current"] = f"{yoy:.1f}% YoY"
        macro_by_id["core_pce"]["releaseDate"] = dt

if "payrolls" in macro_by_id:
    obs = fred_latest("PAYEMS", count=2)  # PAYEMS is in thousands
    if len(obs) >= 2:
        diff = int(round((float(obs[0]["value"]) - float(obs[1]["value"])) * 1000))
        macro_by_id["payrolls"]["current"] = f"{diff:+,}"
        macro_by_id["payrolls"]["releaseDate"] = obs[0]["date"]

if "t10y2y" in macro_by_id:
    res = fred_latest("T10Y2Y", 1)
    if res:
        val = float(res[0]["value"])
        macro_by_id["t10y2y"]["current"] = f"{val:+.2f}%"
        macro_by_id["t10y2y"]["releaseDate"] = res[0]["date"]

# --- 2. Update Markets via yfinance + Treasury Yields via FRED ---
mkt_by_id = {m["id"]: m for m in snap.get("markets", [])}
yf_map = {
    "spx": ("^GSPC", False),
    "qqq": ("QQQ", True),
    "vix": ("^VIX", False),
    "oil": ("CL=F", True),
    "gold": ("GC=F", True),
    "silver": ("SI=F", True),
    "dxy": ("DX-Y.NYB", False),
}

for mid, (ticker, dollar) in yf_map.items():
    if mid not in mkt_by_id:
        continue
    hist = yf.Ticker(ticker).history(period="1mo", interval="1d")
    if hist.empty:
        continue
    closes = hist["Close"].dropna().tolist()
    labels = [d.strftime("%b %d") for d in hist.index]
    last = float(closes[-1])
    prev = float(closes[-2]) if len(closes) >= 2 else last
    chg = ((last / prev) - 1) * 100 if prev else 0.0
    m = mkt_by_id[mid]
    m["price"] = round(last, 2)
    m["formattedPrice"] = f"${last:,.2f}" if dollar else f"{last:,.2f}"
    m["changePct"] = round(chg, 2)
    m["labels"] = labels
    m["series"] = [round(float(x), 2) for x in closes]
    m["feedType"] = f"Auto · {now_iso[:10]}"

for mid, sid in [("us10y", "DGS10"), ("us2y", "DGS2")]:
    if mid not in mkt_by_id:
        continue
    obs = list(reversed(fred_latest(sid, 22)))
    if not obs:
        continue
    vals = [float(o["value"]) for o in obs]
    m = mkt_by_id[mid]
    m["price"] = vals[-1]
    m["formattedPrice"] = f"{vals[-1]:.2f}%"
    m["labels"] = [o["date"][5:] for o in obs]
    m["series"] = vals
    m["feedType"] = f"FRED · {obs[-1]['date']}"

with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
    json.dump(snap, f, indent=2)

print("Updated snapshot.json at", now_iso)
