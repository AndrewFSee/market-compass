"""Market data job: pull inputs, compute every indicator, save results for the page.

Run through the hub runner:   python run_jobs.py            (real data)
                              python run_jobs.py --demo     (synthetic data)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from core import store
from modules.market import config as cfg
from modules.market import indicators as ind

MODULE = cfg.MODULE
CAP_REFRESH_DAYS = 7


# ----------------------------------------------------------------- inputs
def _apply_credit_override(fred: dict, log) -> None:
    o = cfg.CREDIT_OVERRIDE
    if not o:
        return
    df = store.load_frame(o["module"], o["name"])
    if df is None:
        log(f"  credit override: {o['module']}/{o['name']} not found, using FRED spreads")
        return
    df.index = pd.to_datetime(df.index)
    fred[cfg.HY_OAS] = df[o["hy"]].astype(float)
    fred[cfg.IG_OAS] = df[o["ig"]].astype(float)
    log(f"  credit spreads taken from {o['module']}/{o['name']}")


def _market_caps(symbols: list[str], log) -> pd.Series:
    from modules.market import sources

    cached = store.load_frame(MODULE, "market_caps")
    now = datetime.now(timezone.utc).isoformat()
    if cached is not None and len(cached):
        fresh = cached[pd.to_datetime(cached["fetched"]) > datetime.now(timezone.utc) - timedelta(days=CAP_REFRESH_DAYS)]
        missing = [s for s in symbols if s not in fresh.index or pd.isna(fresh.at[s, "market_cap"])]
        if len(missing) < 0.1 * len(symbols):
            if missing:  # e.g. new index members: top up just those
                extra = sources.fetch_market_caps(missing, log).to_frame().assign(fetched=now)
                fresh = pd.concat([fresh.drop(index=missing, errors="ignore"), extra])
                store.save_frame(MODULE, "market_caps", fresh)
            else:
                log("  market caps: using cached values")
            return fresh["market_cap"]
    caps = sources.fetch_market_caps(symbols, log)
    store.save_frame(MODULE, "market_caps", caps.to_frame().assign(fetched=now))
    return caps


def fetch_inputs(log=print) -> dict:
    from modules.market import sources

    log("Fetching FRED series...")
    fred, missing = sources.fetch_fred_many(cfg.all_fred_ids(), log)
    _apply_credit_override(fred, log)
    log("Fetching ETF prices...")
    etf = sources.download_closes(cfg.all_etf_tickers(), cfg.PRICE_PERIOD, log=log)
    long = sources.download_closes([cfg.BENCHMARK, cfg.VIX], cfg.BENCHMARK_LONG_PERIOD, log=log)
    spy_long = long[cfg.BENCHMARK] if cfg.BENCHMARK in long else None
    vix_long = long[cfg.VIX] if cfg.VIX in long else None
    index_ohlc = sources.download_ohlc(cfg.WEEKLY_OVERSOLD_INDEX, "max", log=log)
    log("Fetching rotation-map history...")
    rotation = sources.download_closes(cfg.rotation_tickers() + cfg.cross_asset_yahoo(), cfg.ROTATION_PERIOD,
                                       log=log)
    log("Fetching global markets...")
    glob = sources.download_closes(cfg.global_tickers(), cfg.GLOBAL_PERIOD, log=log)
    log("Fetching fund flows (State Street)...")
    ssga = sources.fetch_ssga_history(cfg.FLOW_TICKERS, cfg.SSGA_NAV_URL, log=log)
    log("Fetching index members...")
    cons = sources.fetch_constituents(log)
    log("Fetching stock prices (this takes a minute or two)...")
    stocks = sources.download_closes(cons["yf_symbol"].tolist(), cfg.PRICE_PERIOD, log=log)
    caps = _market_caps(cons["yf_symbol"].tolist(), log)
    missing += [t for t in cfg.all_etf_tickers() if t not in etf.columns]
    missing += [t for t in cfg.global_tickers() if t not in glob.columns]
    return {"fred": fred, "etf": etf, "spy_long": spy_long, "vix_long": vix_long, "index_ohlc": index_ohlc,
            "rotation_prices": rotation, "ssga": ssga,
            "global_prices": glob,
            "constituents": cons, "stocks": stocks, "caps": caps, "missing": missing, "demo": False}


# ----------------------------------------------------------------- outputs
def _f(x):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) or pd.isna(x) else float(x)


def _summary(key: str, comp: ind.Composite, at=None, weights: dict | None = None,
             market: pd.Series | None = None) -> dict:
    """Latest reading, components, trend vs earlier readings and the link to `market`."""
    spec = cfg.GAUGES[key]
    s = comp.value.dropna()
    base = {"title": spec["title"], "lo": spec["lo"], "hi": spec["hi"], "cuts": spec["cuts"],
            "colors": spec["colors"], "caption": spec["caption"]}
    if s.empty:
        return {**base, "value": None, "label": cfg.gauge_label(key, None), "date": None, "components": []}
    date = at if at is not None and at in s.index else s.index[-1]
    value = float(s.loc[date])
    components = []
    for c in comp.scores.columns:
        raw = comp.raw[c].loc[:date].dropna() if c in comp.raw else pd.Series(dtype=float)
        sc = comp.scores[c].loc[:date].dropna()
        row = {"component": c,
               "reading": _f(raw.iloc[-1]) if len(raw) else None,
               "score": _f(sc.iloc[-1]) if len(sc) else None,
               "as_of": raw.index[-1].strftime("%Y-%m-%d") if len(raw) else None}
        if weights is not None:
            total = sum(weights.values()) or 1
            row["weight"] = weights.get(c, 0) / total
        components.append(row)
    horizon, horizon_label = cfg.GAUGE_HORIZON[key]
    link = (ind.market_link(s.loc[:date], market, horizon, spec["cuts"], lag=cfg.GAUGE_PUBLICATION_LAG[key])
            if market is not None else {})
    return {**base, "value": value, "label": cfg.gauge_label(key, value),
            "date": date.strftime("%Y-%m-%d"), "components": components,
            "trend": ind.changes(s, date, cfg.GAUGE_TREND[key]),
            "vs_spy": {**link, "horizon_label": horizon_label} if link else None}


def weekly_oversold(ohlc: pd.DataFrame | None, session: pd.Timestamp) -> tuple[dict | None, pd.DataFrame, pd.DataFrame]:
    """The weekly oversold flag (config.WEEKLY_OVERSOLD): summary for the technical gauge, the weekly history
    (completed weeks + the current one) and every past episode with what the S&P did next."""
    if ohlc is None or ohlc.empty:
        return None, pd.DataFrame(), pd.DataFrame()
    p = cfg.WEEKLY_OVERSOLD
    daily = ohlc.loc[cfg.WEEKLY_OVERSOLD_START:session].dropna()
    if len(daily) < (p["pct_min_weeks"] + p["ma_weeks"]) * 5:
        return None, pd.DataFrame(), pd.DataFrame()
    v = ind.weekly_oversold(daily, p["rsi"], p["stoch"], p["smooth"], p["ma_weeks"], p["pct_min_weeks"])
    last = daily.index[-1]
    # the latest week counts once it has ended: a Friday close, or a later week has started (holiday Fridays)
    partial = v.index[-1] == last and last.weekday() != 4
    done = v.iloc[:-1] if partial else v
    eps = ind.oversold_episodes(done, daily["close"], p["cut"], p["gap_weeks"])
    on = bool(done.iloc[-1] <= p["cut"])
    summary = {"value": _f(done.iloc[-1]), "week": done.index[-1].strftime("%Y-%m-%d"), "flag": on,
               "cut": p["cut"], "since": eps["start"].iloc[-1].strftime("%Y-%m-%d") if on and len(eps) else None,
               "provisional": _f(v.iloc[-1]) if partial else None,
               "provisional_date": v.index[-1].strftime("%Y-%m-%d") if partial else None,
               "last_episode": eps["start"].iloc[-1].strftime("%Y-%m-%d") if len(eps) else None,
               "episodes": int(len(eps)), "history_start": done.index[0].strftime("%Y-%m-%d"),
               "test": cfg.WEEKLY_OVERSOLD_TEST}
    # the week's last close (a holiday Friday has no bar of its own)
    hist = pd.DataFrame({"value": v, "close": daily["close"].reindex(v.index, method="ffill"), "complete": True})
    hist.loc[hist.index[-1], "complete"] = not partial
    return summary, hist.rename_axis("date"), eps


def decline_severity(ohlc: pd.DataFrame | None, fred: dict, session: pd.Timestamp) -> tuple[dict | None, pd.DataFrame]:
    """Every 10% decline of the S&P 500 since config.DECLINE['start'] with its outcome and the credit-growth reading
    at its onset, and where today stands (config.DECLINE, DECLINE_CREDIT, DECLINE_SIGNALS)."""
    if ohlc is None or ohlc.empty:
        return None, pd.DataFrame()
    p, cr, sg = cfg.DECLINE, cfg.DECLINE_CREDIT, cfg.DECLINE_SIGNALS
    close = ohlc["close"].loc[:session].dropna()
    # the window needs a year before the start; declines are kept from the start on
    close = close.loc[pd.Timestamp(p["start"]) - pd.DateOffset(years=2):]
    eps = ind.decline_episodes(close, p["threshold"], p["window"])
    eps = eps[eps["onset"] >= pd.Timestamp(p["start"])].reset_index(drop=True)
    if eps.empty:
        return None, pd.DataFrame()

    credit = fred.get(cr["series"])
    growth = (ind.published(credit - credit.shift(cr["years"] * 4), months=cr["lag_months"])
              if credit is not None else pd.Series(dtype=float))
    eps["credit_growth"] = [ind.as_of(growth, t) for t in eps["onset"]]
    rec = fred.get(sg["recession"])
    eps["recession"] = [bool(rec.loc[r.peak.to_period("M").to_timestamp():r.trough + pd.DateOffset(months=6)].max() > 0)
                        if rec is not None and not r.ongoing else None for r in eps.itertuples()]
    eps["bear"] = eps["max_drawdown"] <= p["bear"]

    # where today stands
    hi = close.iloc[-p["window"]:]
    last = close.index[-1]
    now = {"date": last.strftime("%Y-%m-%d"), "close": _f(close.iloc[-1]), "high": _f(hi.max()),
           "high_date": hi.idxmax().strftime("%Y-%m-%d"), "drawdown": _f((close.iloc[-1] / hi.max() - 1) * 100)}
    cur = eps.iloc[-1] if bool(eps["ongoing"].iloc[-1]) else None
    decline = None
    if cur is not None:
        decline = {"peak": cur.peak.strftime("%Y-%m-%d"), "onset": cur.onset.strftime("%Y-%m-%d"),
                   "low": _f(cur.max_drawdown), "low_date": cur.trough.strftime("%Y-%m-%d"),
                   "below_peak": _f((close.iloc[-1] / cur.peak_close - 1) * 100)}
    g_now = growth.loc[:last].dropna()
    done = eps[~eps["ongoing"] & eps["credit_growth"].notna()]
    credit_now = None
    if len(g_now) and len(done) >= 9:
        value = float(g_now.iloc[-1])
        cuts = done["credit_growth"].quantile([1 / 3, 2 / 3]).to_list()
        third = 0 if value <= cuts[0] else 1 if value <= cuts[1] else 2
        lo_hi = [-np.inf, *cuts, np.inf]
        grp = done[(done["credit_growth"] > lo_hi[third]) & (done["credit_growth"] <= lo_hi[third + 1])]
        credit_now = {
            "value": value, "data_quarter": (g_now.index[-1] - pd.DateOffset(months=cr["lag_months"])).strftime("%Y-%m-%d"),
            "years": cr["years"], "lag_months": cr["lag_months"], "third": ["slowest", "middle", "fastest"][third],
            "cuts": cuts, "pctile": float((done["credit_growth"] < value).mean() * 100),
            "group": {"n": int(len(grp)), "bears": int(grp["bear"].sum()),
                      "long": int((grp["months_underwater"].fillna(np.inf) >= p["long_months"]).sum()),
                      "median_dd": _f(grp["max_drawdown"].median())},
        }

    # recession signals, as published by the last session
    def monthly(sid):
        return ind.published(fred.get(sid), months=1, days=1)
    curve = (monthly(sg["long_rate"]) - monthly(sg["bill"])).dropna()
    ff = monthly(sg["fed_funds"])
    sahm = monthly(sg["sahm"])
    curve_recent = curve.loc[:last].tail(sg["curve_months"])
    signals = {
        "curve": _f(curve_recent.iloc[-1]) if len(curve_recent) else None,
        "curve_min": _f(curve_recent.min()) if len(curve_recent) else None,
        "curve_months": sg["curve_months"],
        "fed_funds_change_12m": _f(ff.loc[:last].iloc[-1] - ff.loc[:last].iloc[-13]) if len(ff.loc[:last]) > 12 else None,
        "sahm": _f(sahm.loc[:last].iloc[-1]) if len(sahm.loc[:last]) else None,
    }
    completed = eps[~eps["ongoing"]]
    summary = {"now": now, "decline": decline, "credit": credit_now, "signals": signals,
               "threshold": p["threshold"] * 100, "bear": p["bear"], "long_months": p["long_months"],
               "start": p["start"][:4], "episodes": int(len(completed)), "bears": int(completed["bear"].sum()),
               "test": cfg.DECLINE_TEST}
    table = eps.drop(columns=["peak_close", "onset_close", "trough_close", "end"])
    return summary, table


def rotation(daily: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Rotation map per group: weekly paths, the latest position of each ETF, and how the
    map's readings were followed historically (config.ROTATION_*)."""
    wk = ind.weekly(daily)
    bench, h = wk[cfg.BENCHMARK], cfg.ROTATION_HORIZON
    split = pd.Timestamp(cfg.ROTATION_SPLIT)
    periods = {"before": wk.index < split, "after": wk.index >= split}
    paths, rows = [], []
    stats = {"horizon_weeks": h, "split": cfg.ROTATION_SPLIT, "rsi_cuts": list(cfg.ROTATION_RSI_CUTS), "groups": {}}
    for group, names in cfg.ROTATION_GROUPS.items():
        tickers = [t for t in names if t in wk and wk[t].notna().any()]
        if len(tickers) < 2:
            continue
        lr = ind.log_ratio(wk[tickers], bench)
        x, y = ind.rotation_axes(lr, cfg.ROTATION_TREND_WEEKS, cfg.ROTATION_MOMENTUM_WEEKS, cfg.ROTATION_Z_WEEKS)
        rel_rsi = ind.rs_signal(lr, {"kind": "rsi", "weeks": cfg.ROTATION_RSI_WEEKS})
        quad = ind.quadrant(x, y)
        m = cfg.ROTATION_MOMENTUM_WEEKS
        for t in tickers:
            if pd.isna(x[t].iloc[-1]) or pd.isna(y[t].iloc[-1]):
                continue  # no current reading (short history or stale prices)
            path = pd.DataFrame({"x": x[t], "y": y[t]}).iloc[-(cfg.ROTATION_TAIL_WEEKS + 1):]
            paths.append(path.rename_axis("date").reset_index().assign(group=group, ticker=t))
            xv, yv = float(x[t].iloc[-1]), float(y[t].iloc[-1])
            own = ind.rsi(daily[t].dropna())
            rows.append({"group": group, "ticker": t, "name": names[t], "x": xv, "y": yv,
                         "quadrant": ind.QUADRANTS[int(quad[t].iloc[-1])], "angle": float(ind.clock_angle(xv, yv)),
                         "dx": _f(xv - x[t].iloc[-1 - m]), "dy": _f(yv - y[t].iloc[-1 - m]),
                         "rel_rsi": _f(rel_rsi[t].iloc[-1]), "rsi": _f(own.iloc[-1]) if len(own) else None,
                         "rel_ret": _f((np.exp(lr[t].iloc[-1] - lr[t].iloc[-1 - m]) - 1) * 100)})
        fwd = lr.shift(-h) - lr
        g = {"periods": {}, "candidates": []}
        for key, mask in periods.items():
            have = x[mask].dropna(how="all").index
            g["periods"][key] = {"start": have[0].strftime("%Y-%m-%d") if len(have) else None,
                                 "end": have[-1].strftime("%Y-%m-%d") if len(have) else None,
                                 **ind.rotation_stats(x[mask], y[mask], rel_rsi[mask], fwd[mask], h,
                                                      cfg.ROTATION_RSI_CUTS)}
        for name, spec in cfg.ROTATION_CANDIDATES.items():
            sig = ind.rs_signal(lr, spec, cfg.ROTATION_Z_WEEKS)
            g["candidates"].append({"name": name, **{key: ind.ic_summary(ind.cross_ic(sig[mask], fwd[mask], h))
                                                     for key, mask in periods.items()}})
        stats["groups"][group] = g
    path_df = pd.concat(paths, ignore_index=True) if paths else pd.DataFrame(columns=["date", "x", "y", "group", "ticker"])
    return path_df, pd.DataFrame(rows), stats


def sector_internals(rot: pd.DataFrame, stocks: pd.DataFrame, cons: pd.DataFrame, caps: pd.Series) -> dict:
    """Participation inside each sector, which members drive its move, and whether broad
    participation has told you anything about a rotation lasting (config.INTERNALS_*)."""
    sp = cons[cons["sp500"]].set_index("yf_symbol")
    sector_of = sp["sector"].map(cfg.GICS_TO_ETF).dropna()
    sector_of = sector_of[sector_of.index.isin(stocks.columns)]
    if sector_of.empty or cfg.BENCHMARK not in rot:
        return {}
    members, bench = stocks[sector_of.index], rot[cfg.BENCHMARK]
    part = ind.sector_internals(members, sector_of, bench, caps, cfg.INTERNALS_WINDOW)
    contrib = pd.concat([ind.contributions(members, sector_of, bench, caps, n).assign(window=label)
                         for label, n in cfg.CONTRIBUTION_WINDOWS.items()], ignore_index=True)
    contrib["name"] = contrib["ticker"].map(sp["name"])

    # the test: weekly participation vs the rotation map's momentum and the next weeks' returns
    etfs = [e for e in cfg.GICS_TO_ETF.values() if e in rot]
    wk = ind.weekly(rot[[*etfs, cfg.BENCHMARK]])
    lr = ind.log_ratio(wk[etfs], wk[cfg.BENCHMARK])
    _, momentum = ind.rotation_axes(lr, cfg.ROTATION_TREND_WEEKS, cfg.ROTATION_MOMENTUM_WEEKS, cfg.ROTATION_Z_WEEKS)
    h = cfg.ROTATION_HORIZON
    beating = ind.weekly(part.pivot(index="date", columns="sector", values="beating"))
    stats = ind.confirmation_stats(beating, momentum, lr.shift(-h) - lr, h, cfg.INTERNALS_BROAD)
    stats.update(horizon_weeks=h, broad=cfg.INTERNALS_BROAD, window_days=cfg.INTERNALS_WINDOW)

    dates = part["date"].drop_duplicates().sort_values()
    recent = part[part["date"] >= dates.iloc[-min(len(dates), cfg.INTERNALS_HISTORY_DAYS)]]
    return {"sector_internals": recent.reset_index(drop=True), "sector_contrib": contrib,
            "sector_confirmation": stats}


def fund_flows(ssga: pd.DataFrame | None, rot: pd.DataFrame, session) -> dict:
    """Sector fund flows from State Street's daily shares outstanding, and whether they
    have said anything about the next weeks (config.FLOW_*)."""
    if ssga is None or ssga.empty:
        return {}
    flows, tna = ind.fund_flows(ssga[ssga["date"] <= session])
    shares = {label: ind.flow_share(flows, tna, n) for label, n in cfg.FLOW_WINDOWS.items()}
    dollars = {label: flows.rolling(n, min_periods=1).sum() for label, n in cfg.FLOW_WINDOWS.items()}
    rows = []
    for t in flows.columns:
        s4 = shares["4 wk"][t].dropna()
        if s4.empty:
            continue
        row = {"ticker": t, "date": s4.index[-1].strftime("%Y-%m-%d"), "tna": float(tna[t].dropna().iloc[-1]),
               "pct_rank_4wk": float((s4 < s4.iloc[-1]).mean() * 100), "since": s4.index[0].strftime("%Y-%m-%d")}
        for label in cfg.FLOW_WINDOWS:
            row[f"usd_{label}"] = float(dollars[label][t].dropna().iloc[-1])
            row[f"pct_{label}"] = float(shares[label][t].dropna().iloc[-1])
        rows.append(row)

    # the test: last week's 4-week flows (known by then) vs the next weeks' relative return
    etfs = [t for t in flows.columns if t in rot]
    h, split = cfg.ROTATION_HORIZON, pd.Timestamp(cfg.ROTATION_SPLIT)
    wk = ind.weekly(rot[[*etfs, cfg.BENCHMARK]])
    lr = ind.log_ratio(wk[etfs], wk[cfg.BENCHMARK])
    fwd = lr.shift(-h) - lr
    stats = {"horizon_weeks": h, "split": cfg.ROTATION_SPLIT, "signals": {}}
    for label in ("4 wk", "13 wk"):
        sig = ind.weekly(shares[label].shift(1)).reindex(wk.index)  # flows through the day before
        stats["signals"][label] = {
            key: {"ic": ind.ic_summary(ind.cross_ic(sig[mask], fwd[mask], h)),
                  "spread": ind.extreme_spread(sig[mask], fwd[mask], h)}
            for key, mask in (("before", wk.index < split), ("after", wk.index >= split))}
    keep = flows.index[-cfg.FLOW_HISTORY_DAYS:]
    history = pd.concat({"flow": flows.loc[keep], "pct_4wk": shares["4 wk"].loc[keep]}, axis=1)
    history = history.stack(level=1, future_stack=True).rename_axis(["date", "ticker"]).reset_index()
    return {"flows_summary": {"rows": rows, "stats": stats}, "flows_history": history}


def leadership(rot: pd.DataFrame) -> dict:
    """Weekly leadership heatmap (4-week return vs SPY) and sector dispersion / correlation."""
    etfs = [e for e in cfg.SECTORS if e in rot]
    if not etfs or cfg.BENCHMARK not in rot:
        return {}
    wk = ind.weekly(rot[[*etfs, cfg.BENCHMARK]])
    rel = ind.relative_returns(wk[etfs], wk[cfg.BENCHMARK], cfg.ROTATION_MOMENTUM_WEEKS)
    disp = ind.dispersion(rot[etfs], cfg.ROTATION_MOMENTUM_WEEKS, cfg.DISPERSION_DAYS)
    return {"sector_leadership": rel.iloc[-cfg.LEADERSHIP_WEEKS:].rename_axis("date"),
            "sector_dispersion": disp.rename_axis("date")}


def _driver(c: dict, wk: pd.DataFrame, fred: dict) -> pd.Series | None:
    if c["kind"] == "fred":
        s = fred.get(c["driver"])
        if s is None or s.dropna().empty:
            return None
        return s.dropna().resample("W-FRI").last().reindex(wk.index, method="ffill", limit=2)
    parts = c["driver"].split("/")
    if any(p not in wk for p in parts):
        return None
    drv = wk[parts[0]] / wk[parts[1]] if len(parts) == 2 else wk[parts[0]]
    return drv.where(drv > 0)  # a negative futures print can't be compared


def cross_asset(rot: pd.DataFrame, fred: dict) -> dict:
    """Each sector's relative strength against the driver that should move it (config.CROSS_ASSET)."""
    if cfg.BENCHMARK not in rot:
        return {}
    wk = ind.weekly(rot)
    logs = np.log(wk)
    rows, hist = [], []
    for i, c in enumerate(cfg.CROSS_ASSET):
        if c["sector"] == "OFFENSE":
            off, dfn = [t for t in cfg.OFFENSE if t in wk], [t for t in cfg.DEFENSE if t in wk]
            if not off or not dfn:
                continue
            rel = (logs[off].diff().mean(axis=1) - logs[dfn].diff().mean(axis=1)).cumsum()
            name = "Offense / defense"
        elif c["sector"] in wk:
            rel, name = logs[c["sector"]] - logs[cfg.BENCHMARK], f"{c['sector']} vs SPY"
        else:
            continue
        drv = _driver(c, wk, fred)
        if drv is None or drv.dropna().empty:
            continue
        check = ind.cross_asset_check(rel, drv, c["kind"], c["sign"], cfg.CROSS_ASSET_WEEKS,
                                      cfg.CROSS_ASSET_CORR_WEEKS)
        if not check:
            continue
        rows.append({"pair": i, "name": name, "sector": c["sector"], "driver": c["label"], "why": c["why"],
                     "sign": c["sign"], "kind": c["kind"], **check})
        h = pd.DataFrame({"rel": rel, "driver": drv}).dropna().iloc[-156:]  # 3 years for the chart
        h["rel"] = (np.exp(h["rel"] - h["rel"].iloc[0]) - 1) * 100
        hist.append(h.rename_axis("date").reset_index().assign(pair=i))
    if not rows:
        return {}
    return {"cross_asset": {"weeks": cfg.CROSS_ASSET_WEEKS, "corr_weeks": cfg.CROSS_ASSET_CORR_WEEKS, "pairs": rows},
            "cross_asset_history": pd.concat(hist, ignore_index=True)}


def last_complete_session(etf: pd.DataFrame, stocks: pd.DataFrame, min_coverage: float = 0.9) -> pd.Timestamp:
    """Latest date with a benchmark close and prices for most stocks.

    Yahoo sometimes serves today's row half-filled (e.g. VIX but not SPY, or only some
    stocks); computing on it would mix sessions in breadth and returns."""
    last = etf[cfg.BENCHMARK].dropna().index[-1]
    if not stocks.empty:
        counts = stocks.notna().sum(axis=1)
        full = counts[counts >= min_coverage * counts.tail(20).max()]
        if len(full):
            last = min(last, full.index[-1])
    return last


def build(inputs: dict, log=print) -> dict:
    fred, etf, stocks, cons = inputs["fred"], inputs["etf"], inputs["stocks"], inputs["constituents"]
    if cfg.BENCHMARK not in etf:
        raise RuntimeError(f"No prices for {cfg.BENCHMARK}; cannot build the market page")
    session = last_complete_session(etf, stocks)
    if etf.index[-1] > session or (not stocks.empty and stocks.index[-1] > session):
        log(f"  dropping incomplete price rows after {session:%Y-%m-%d}")
    etf, stocks = etf.loc[:session], stocks.loc[:session]
    spy = etf[cfg.BENCHMARK].dropna()
    # full benchmark history (demo data has none: fall back to the ETF window)
    spy_long = inputs.get("spy_long")
    spy_long = spy if spy_long is None or spy_long.dropna().empty else spy_long.dropna().loc[:session]
    spy_monthly = spy_long.resample("MS").last()  # month-start label, month-end close (econ calendar)
    vix_long = inputs.get("vix_long")
    if vix_long is None or vix_long.dropna().empty:
        vix_long = etf.get(cfg.VIX, pd.Series(dtype=float))
    vix_long = vix_long.dropna().loc[:session]

    log("Computing breadth...")
    sp_cols = [c for c in cons.loc[cons["sp500"], "yf_symbol"] if c in stocks.columns]
    breadth = ind.breadth(stocks[sp_cols]) if sp_cols else pd.DataFrame()

    log("Computing gauges...")
    fg = ind.fear_greed(spy, etf.get(cfg.VIX), etf.get(cfg.SAFE_HAVEN),
                        fred.get(cfg.HY_OAS), fred.get(cfg.IG_OAS), breadth)
    tech = ind.technical(spy_long)  # trailing windows only, so recent values match a 5-year fit
    liq = ind.liquidity(fred, cfg.LIQUIDITY_FACTORS, tuple(cfg.NETLIQ_PARTS))
    econ = ind.economic(fred, cfg.ECON_INDICATORS, cfg.GDP_SERIES, cfg.ECON_LEAD_MONTHS,
                        coverage_threshold=cfg.ECON_COVERAGE_THRESHOLD)

    gauges = {
        "fear_greed": _summary("fear_greed", fg, market=spy),
        "liquidity": _summary("liquidity", liq, market=spy_long),
        "technical": _summary("technical", tech, market=spy_long),
        "economic": _summary("economic", econ, at=econ.extra.get("as_of"), weights=econ.extra.get("weights"),
                             market=spy_monthly),
    }
    wo, wo_hist, wo_eps = weekly_oversold(inputs.get("index_ohlc"), session)
    if wo is not None:
        gauges["technical"]["weekly_oversold"] = wo
    decline, decline_eps = decline_severity(inputs.get("index_ohlc"), fred, session)
    e = gauges["economic"]
    if e["value"] is not None:
        as_of = econ.extra["as_of"]
        text = (f"As of {as_of:%b %Y}. Composite of {econ.extra['n']} leading indicators, weighted by "
                f"their fit to GDP growth {cfg.ECON_LEAD_MONTHS} months ahead. Higher = expanding, "
                f"lower = contracting.")
        if econ.extra.get("provisional") is not None:
            text += (f" {econ.extra['provisional']:%b %Y} provisional "
                     f"({econ.extra['provisional_coverage']:.0%} of indicators reported).")
        e["caption"] = text

    history = pd.concat({"fear_greed": fg.value, "technical": tech.value,
                         "liquidity": liq.value.reindex(spy.index.union(liq.value.index))}, axis=1, sort=True)
    history = history.loc[history.index >= spy.index[0]].dropna(how="all")
    history["spy"] = spy.reindex(history.index)
    econ_history = pd.DataFrame({"economic": econ.value, "coverage": econ.extra.get("coverage")})
    econ_history["spy"] = spy_monthly.reindex(econ_history.index)

    # long daily series for other modules (e.g. the look-alike engine); as-dated, no lags applied
    long_history = pd.DataFrame({
        "spy": spy_long,
        "vix": ind.align(vix_long, spy_long.index, limit=5),
        "technical": tech.value.reindex(spy_long.index),
        "liquidity": ind.align(liq.value, spy_long.index, limit=10),
        "t10y3m": ind.align(fred.get("T10Y3M"), spy_long.index, limit=10),
    }, index=spy_long.index).astype(float)  # a missing input comes back as None -> NaN column

    log("Computing rotation map...")
    rot = inputs.get("rotation_prices")
    # a ticker the long download missed keeps its PRICE_PERIOD history from the ETF pull
    rot = etf if rot is None or rot.empty else rot.combine_first(etf)
    rot = rot.loc[:session, [t for t in cfg.rotation_tickers() + cfg.cross_asset_yahoo() if t in rot]]
    rotation_path, rotation_now, rotation_stats = rotation(rot)
    log("Computing sector internals, leadership and cross-asset checks...")
    extras = {**sector_internals(rot, stocks, cons, inputs["caps"]), **leadership(rot), **cross_asset(rot, fred),
              **fund_flows(inputs.get("ssga"), rot, session)}

    log("Computing global markets and headline economy...")
    glob = inputs.get("global_prices")
    glob = etf if glob is None or glob.empty else glob
    glob = glob.loc[:session, [t for t in cfg.global_tickers() if t in glob]]
    info = pd.DataFrame(cfg.GLOBAL_MARKETS, columns=["ticker", "name", "group", "region"]).set_index("ticker")
    global_markets = info.join(ind.market_snapshot(glob, cfg.GLOBAL_SPARK_WEEKS), how="inner").reset_index()
    headline = {"items": ind.headline_econ(fred, cfg.HEADLINE_ECON, cfg.HEADLINE_SPARK)}
    funding, funding_now = ind.funding_spreads(fred, cfg.FUNDING, cfg.FUNDING_START, cfg.FUNDING_SMOOTH,
                                               cfg.FUNDING_CHANGE)
    funding_out = {"funding": funding, "funding_summary": {**funding_now, "test": cfg.FUNDING_TEST}} if len(funding) else {}

    log("Computing returns...")
    etf_returns = ind.period_returns(etf.drop(columns=[cfg.VIX], errors="ignore"), cfg.TIMEFRAMES)
    stock_returns = ind.period_returns(stocks, cfg.TIMEFRAMES)
    caps = inputs["caps"].rename("market_cap")
    cons_perf = (cons.set_index("yf_symbol")
                 .join(caps, how="left")
                 .join(stock_returns.drop(columns=["date"], errors="ignore"), how="left")
                 .reset_index())

    now = datetime.now()
    meta = {
        "run_at": now.isoformat(timespec="seconds"),
        "run_at_local": now.strftime("%b %d, %Y %I:%M %p"),
        "as_of": spy.index[-1].strftime("%b %d, %Y"),
        "demo": bool(inputs.get("demo")),
        "missing": sorted(set(inputs.get("missing", []))),
        "counts": {"etfs": int(etf.shape[1]), "stocks": int(stocks.shape[1]), "fred": len(fred)},
    }
    # the price panels themselves, for the risk module (betas, volatility, portfolio risk) to reuse
    closes = {"stock_closes": stocks.astype("float32"),
              "etf_closes": etf.combine_first(glob.drop(columns=[c for c in glob if c in etf])).astype("float32")}
    return {"gauges": gauges, "gauge_history": history, "econ_history": econ_history, "long_history": long_history,
            "breadth": breadth, "etf_returns": etf_returns, "constituents_perf": cons_perf, **closes,
            "rotation_path": rotation_path, "rotation_now": rotation_now, "rotation_stats": rotation_stats,
            "global_markets": global_markets, "headline_econ": headline, **funding_out, **extras,
            **({"weekly_oversold": wo_hist, "weekly_oversold_episodes": wo_eps} if wo is not None else {}),
            **({"decline_severity": decline, "decline_episodes": decline_eps} if decline is not None else {}), "meta": meta}


def save(outputs: dict) -> None:
    for name, obj in outputs.items():
        if isinstance(obj, pd.DataFrame):
            store.save_frame(MODULE, name, obj)
        else:
            store.save_json(MODULE, name, obj)


def run(demo: bool = False, log=print) -> dict:
    if demo:
        from modules.market import demo as demo_data
        inputs = demo_data.generate()
    else:
        inputs = fetch_inputs(log)
    outputs = build(inputs, log)
    save(outputs)
    log(f"Market data saved (through {outputs['meta']['as_of']}).")
    return outputs["meta"]
