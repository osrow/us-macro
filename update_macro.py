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
    return [o for o in obs if o["value"] != "."]

def fred_yoy(series_id):
    obs = fred_latest(series_id, count=15)
    if len(obs) < 13:
        return None, None
    cur = float(obs[0]["value"])
    prev_yr = float(obs[12]["value"])
    return round(((cur / prev_yr) - 1) * 100, 1), obs[0]["date"]

def fred_prev_year_close(series_id, year):
    url = (
        f"https://api.stlouisfed.org/fred/series/observations"
        f"?series_id={series_id}&api_key={FRED_KEY}&file_type=json"
        f"&observation_start={year - 1}-12-20&observation_end={year - 1}-12-31"
        f"&sort_order=desc&limit=5"
    )
    with urllib.request.urlopen(url, timeout=15) as r:
        obs = json.loads(r.read().decode())["observations"]
    vals = [float(o["value"]) for o in obs if o["value"] != "."]
    return vals[0] if vals else None

with open(SNAPSHOT_PATH, "r", encoding="utf-8") as f:
    snap = json.load(f)

now_utc = datetime.datetime.now(datetime.timezone.utc)
now_iso = now_utc.strftime("%Y-%m-%d %H:%M UTC")
snap["exportedAt"] = now_iso

# --- 1. Update FRED Macro Series ---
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

# --- 2. Update Markets via yfinance (price, day chg, YTD %, + 1M chart for core) ---
markets = snap.setdefault("markets", [])
mkt_by_id = {m["id"]: m for m in markets if "id" in m}

# id -> (yf_symbol, ticker, name, category, currency_prefix, snapshot_only)
yf_markets = {
    # Core charted assets
    "spx":    ("^GSPC",    "SPX",    "S&P 500 Index",                                   "Equities & Vol",       "",   False),
    "qqq":    ("QQQ",      "QQQ",    "Invesco QQQ Trust",                               "Equities & Vol",       "$",  False),
    "vix":    ("^VIX",     "VIX",    "CBOE Volatility Index",                           "Equities & Vol",       "",   False),
    "oil":    ("CL=F",     "WTI",    "Crude Oil Futures (CLW00)",                       "Commodities & Crypto", "$",  False),
    "gold":   ("GC=F",     "GOLD",   "Gold Futures (GCW00)",                            "Commodities & Crypto", "$",  False),
    "silver": ("SI=F",     "SILVER", "Silver Futures (SIW00)",                          "Commodities & Crypto", "$",  False),
    "btc":    ("BTC-USD",  "BTC",    "Bitcoin (BTC / USD)",                             "Commodities & Crypto", "$",  False),
    "dxy":    ("DX-Y.NYB", "DXY",    "US Dollar Index",                                 "Macro",                "",   False),
    # 31 Watchlist ETFs (Quick Snapshot only)
    "xlc":    ("XLC",      "XLC",    "State Street Com Svc Sel Sec SPDR ETF",           "Equities & Vol",       "$",  True),
    "xle":    ("XLE",      "XLE",    "State Street Energy Select Sector SPDR ETF",      "Equities & Vol",       "$",  True),
    "xlf":    ("XLF",      "XLF",    "State Street Financial Sel Sec SPDR ETF",         "Equities & Vol",       "$",  True),
    "xlk":    ("XLK",      "XLK",    "State Street Technology Select Sector SPDR ETF",  "Equities & Vol",       "$",  True),
    "xli":    ("XLI",      "XLI",    "State Street Industrial Select Sector SPDR ETF",  "Equities & Vol",       "$",  True),
    "xlb":    ("XLB",      "XLB",    "State Street Materials Select Sector SPDR ETF",   "Equities & Vol",       "$",  True),
    "xly":    ("XLY",      "XLY",    "State Street Consumer Disc Sel Sect SPDR ETF",    "Equities & Vol",       "$",  True),
    "xlv":    ("XLV",      "XLV",    "State Street Health Care Select Sector SPDR ETF", "Equities & Vol",       "$",  True),
    "xlp":    ("XLP",      "XLP",    "State Street Consumer Staples Sel Sect SPDR ETF", "Equities & Vol",       "$",  True),
    "xlu":    ("XLU",      "XLU",    "State Street Utilities Select Sector SPDR ETF",   "Equities & Vol",       "$",  True),
    "xlre":   ("XLRE",     "XLRE",   "State Street Real Estate Select Sector SPDR ETF", "Equities & Vol",       "$",  True),
    "xhb":    ("XHB",      "XHB",    "State Street SPDR S&P Homebuilders ETF",          "Equities & Vol",       "$",  True),
    "vgt":    ("VGT",      "VGT",    "Vanguard Information Technology ETF",             "Equities & Vol",       "$",  True),
    "tqqq":   ("TQQQ",     "TQQQ",   "ProShares UltraPro QQQ",                          "Equities & Vol",       "$",  True),
    "tecl":   ("TECL",     "TECL",   "Direxion Daily Technology Bull 3X ETF",           "Equities & Vol",       "$",  True),
    "smh":    ("SMH",      "SMH",    "VanEck Semiconductor ETF",                        "Equities & Vol",       "$",  True),
    "soxx":   ("SOXX",     "SOXX",   "iShares Semiconductor ETF",                       "Equities & Vol",       "$",  True),
    "soxl":   ("SOXL",     "SOXL",   "Direxion Daily Semiconductor Bull 3X ETF",        "Equities & Vol",       "$",  True),
    "hack":   ("HACK",     "HACK",   "Amplify Cybersecurity ETF",                       "Equities & Vol",       "$",  True),
    "mags":   ("MAGS",     "MAGS",   "Roundhill Magnificent Seven ETF",                 "Equities & Vol",       "$",  True),
    "igv":    ("IGV",      "IGV",    "iShares Expanded Tech-Software Sector ETF",       "Equities & Vol",       "$",  True),
    "ita":    ("ITA",      "ITA",    "iShares US Aerospace & Defense ETF",              "Equities & Vol",       "$",  True),
    "ibb":    ("IBB",      "IBB",    "iShares Biotechnology ETF",                       "Equities & Vol",       "$",  True),
    "pave":   ("PAVE",     "PAVE",   "Global X US Infrastructure Development ETF",      "Equities & Vol",       "$",  True),
    "botz":   ("BOTZ",     "BOTZ",   "Global X Robotics & AI ETF",                      "Equities & Vol",       "$",  True),
    "dram":   ("DRAM",     "DRAM",   "Roundhill Memory ETF",                            "Equities & Vol",       "$",  True),
    "eem":    ("EEM",      "EEM",    "iShares MSCI Emerging Markets ETF",               "Equities & Vol",       "$",  True),
    "xiu":    ("XIU.TO",   "XIU",    "iShares S&P/TSX 60 Index ETF (CAD)",              "Equities & Vol",       "C$", True),
    "gdx":    ("GDX",      "GDX",    "VanEck Gold Miners ETF",                          "Commodities & Crypto", "$",  True),
    "sil":    ("SIL",      "SIL",    "Global X Silver Miners ETF",                      "Commodities & Crypto", "$",  True),
    "ura":    ("URA",      "URA",    "Global X Uranium ETF",                            "Commodities & Crypto", "$",  True),
}

# Fetch back to Dec 26 of prior year so holidays/weekends still include Dec 31 close
hist_start = f"{now_utc.year - 1}-12-26"

for mid, (yf_sym, ticker, name, category, prefix, snap_only) in yf_markets.items():
    try:
        hist = yf.Ticker(yf_sym).history(start=hist_start, interval="1d", auto_adjust=False)
        if hist.empty:
            print(f"[warn] No data for {mid} ({yf_sym})")
            continue

        closes = hist["Close"].dropna()
        if closes.empty:
            continue

        last = float(closes.iloc[-1])
        prev = float(closes.iloc[-2]) if len(closes) >= 2 else last
        chg = ((last / prev) - 1) * 100 if prev else 0.0

        prior_yr = closes[closes.index.year < now_utc.year]
        if not prior_yr.empty:
            ytd_base = float(prior_yr.iloc[-1])
            ytd_pct = round(((last / ytd_base) - 1) * 100, 2) if ytd_base else None
        else:
            ytd_pct = None

        m = mkt_by_id.get(mid)
        if m is None:
            m = {
                "id": mid,
                "ticker": ticker,
                "name": name,
                "category": category,
                "targetValue": None,
                "targetDisplay": "—",
                "targetSource": "Watchlist ETF",
                "snapshotOnly": snap_only,
                "color": "#64748b",
                "labels": [],
                "series": [],
            }
            markets.append(m)
            mkt_by_id[mid] = m

        m["price"] = round(last, 2)
        m["formattedPrice"] = f"{prefix}{last:,.2f}"
        m["changePct"] = round(chg, 2)
        m["ytdPct"] = ytd_pct
        m["feedType"] = f"Auto · {now_iso[:10]}"

        # Keep ~1-month daily chart series for core charted assets only
        if not snap_only:
            recent = closes.tail(22)
            m["labels"] = [d.strftime("%b %d") for d in recent.index]
            m["series"] = [round(float(x), 2) for x in recent.tolist()]
    except Exception as e:
        print(f"[warn] Failed {mid} ({yf_sym}): {e}")

# --- 3. Update Treasury Yields via FRED (with YTD % change) ---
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
    if len(vals) >= 2 and vals[-2] != 0:
        m["changePct"] = round(((vals[-1] / vals[-2]) - 1) * 100, 2)
    ytd_base = fred_prev_year_close(sid, now_utc.year)
    if ytd_base:
        m["ytdPct"] = round(((vals[-1] / ytd_base) - 1) * 100, 2)
    m["labels"] = [o["date"][5:] for o in obs]
    m["series"] = vals
    m["feedType"] = f"FRED · {obs[-1]['date']}"

with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
    json.dump(snap, f, indent=2)

print("Updated snapshot.json at", now_iso)
