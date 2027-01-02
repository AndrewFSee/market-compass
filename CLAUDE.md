# Dashboard Hub - notes for Claude Code

Personal Streamlit hub that collects several dashboard projects in one app. The first
module is a market regime/breadth dashboard inspired by indicators seen in RIA's
SimpleVisor. The aim is to build my own versions of those indicators from public data
and extend them over time; do not copy SimpleVisor branding, layouts or proprietary
scores.

## Commands
- Install: `pip install -r requirements.txt` (use the project's `.venv`)
- Refresh data: `python run_jobs.py` (real data) / `python run_jobs.py --demo` (synthetic, no network)
- One job only: `python run_jobs.py --only market`
- Run the app: `streamlit run app.py`, or `python start_apps.py` for the hub plus every project's
  full app (ports 8502-8506; `--status`, `--stop`; logs in `data/logs/apps/`). The sidebar's
  "Other dashboards" links go through the hidden page `views/launch.py` (`/launch?app=<port>`),
  which starts a stopped app (`core/apps.py`, shared with `start_apps.py`) and then forwards to it.
- Tests: `python -m pytest -q` (runs the full pipeline on demo data and renders pages headlessly)

## Architecture - keep this split
- **Jobs compute, pages display.** A job fetches + computes and saves results with
  `core.store.save_frame(module, name, df)` / `save_json(...)` into `data/<module>/`.
  Pages only read with `store.load_frame` / `load_json` (cached on file mtime). Never
  fetch from the network inside a page.
- `registry.py` is the single place to register pages (`PAGES`), sidebar links (`LINKS`)
  and data jobs (`JOBS`). A job is either `"module:function"` (run in the hub's Python as
  `fn(demo=bool, log=callable)`) or `{"cmd": [...], "cwd": ...}` - another project's publish
  script run with **that project's own venv**, so the hub never needs its dependencies. The
  child gets `HUB_DATA_DIR`, the hub on `PYTHONPATH` (`from core import store`) and `--demo`.
- Private jobs: `<data dir>/local_jobs.json` (git-ignored, same shape as `JOBS`) adds jobs that run after the
  registered ones (`registry.local_jobs`); a name already in `JOBS` is ignored. Keep their scripts under `data/` too.
- `run_jobs.py` loads secrets from the git-ignored `.env` (`core/env.py`) and holds
  `data/jobs.lock` so a scheduled and a manual refresh can't overlap. A lock whose process is gone is cleared by the
  next run (`core/procs.py`), any lock after 3 h. On 2026-12-25 a SentIQ run that ended without removing it (probably
  its 20-min task limit) blocked the 18:15 refresh and the 19:15 catch-up; before that fix only the 3 h rule existed.
- FRED: set `FRED_API_KEY` in `.env`. The keyless `fredgraph.csv` endpoint resets connections
  from this machine; it is only a slow sequential fallback.
- Windows Smart App Control is on here and can block venv `python.exe`/`pythonw.exe` and
  scheduled tasks (result `0x800711C7`, CodeIntegrity event 3077). Check that before
  debugging a job that "silently" fails.
- New project = new folder under `modules/<name>/` with `config.py`, `job.py`, `page.py`
  (and `indicators.py` for pure calculations), then register it.
- `core/ui.py` holds shared visuals (gauge, donut, tiles) and Streamlit-version shims
  (`ui.chart`, `ui.table`, `ui.choice`). Use these rather than calling `st.plotly_chart` directly.

## Market module conventions
- Each gauge summary carries `trend` (reading N periods back, `GAUGE_TREND`) and `vs_spy`
  (`indicators.market_link`: coincident r, next-period Spearman on non-overlapping periods,
  next-period return by band). Next-period stats use readings `GAUGE_PUBLICATION_LAG`
  periods after their date; keep that when adding gauges built on lagged data.
- SPY is also pulled with full history (`BENCHMARK_LONG_PERIOD`) for the technical gauge
  and those stats; `gauge_history` / `econ_history` include a `spy` column for the charts.
- All tickers, FRED series, indicator recipes, gauge bands and labels live in
  `modules/market/config.py`. Change recipes there, not in the page.
- `indicators.py` is pure pandas (no I/O) so it stays testable. Every gauge returns a
  `Composite(value, raw, scores, extra)`.
- Data sources: FRED API (`FRED_API_KEY`, keyless CSV as fallback), Yahoo Finance via `yfinance`,
  Wikipedia for index members. Breadth uses S&P 500 members as an NYSE proxy.
- Any new input must also get a synthetic version in `modules/market/demo.py` so
  `--demo` and the tests keep working offline.
- Keep `python -m pytest -q` passing after every change; add a test for new calculations.
- Rotation map (`job.rotation`, `indicators` rotation section, settings `ROTATION_*`): weekly
  ETF/SPY ratio; trend = 26-wk gap in sd, momentum = its 4-wk change, overbought/oversold =
  14-wk RSI of the ratio. Uses full-history downloads (`ROTATION_PERIOD`) so `rotation_stats`
  can test candidates before/after `ROTATION_SPLIT`. Measured 2026-11-01: no candidate ranks
  next-4-week winners reliably (best: 12-1 momentum, IC +0.03-0.08, t <= 2); clockwise
  motion is mostly arithmetic (momentum = change in trend); sectors at relative RSI >= 70
  trailed the group ~0.4% over 4 weeks in both halves (55% hit). The page's expander states
  this from the numbers; keep it that way if the recipe changes. Measured 2026-11-13 (scratch
  script, not in the job): an equal-weight vote of 22 standard daily signals (price vs SMA
  20/50/100/200, SMA crosses and slopes, MACD, RSI-14, Williams %R-36, recent MA crosses), on price
  and on the ETF/SPY ratio, 12 sector ETFs since 2000, 338 non-overlapping 4-week periods: IC vs
  next-4-week return over SPY -0.02 (t -0.9; ~0 in both halves); top-3 minus bottom-3 -0.24% per
  4 weeks (t -1.1); sectors with relative vote > +0.3 did no better than the middle.
  Measured 2026-12-24 (scratch `resmom/resmom.py`): beta-adjusted residual momentum (126-day rolling beta vs SPY,
  126-day sum of residuals, hold the top 2 of the 9 original SPDRs, daily). A notebook showing it beat SPY 2018-23
  sat in cash through 2018 (warm-up), ignored ~44x/yr turnover and owed it to 2022 (47% XLE). 1999-2026 net of 5 bp:
  CAGR 3.3% vs 9.2% equal-weight sectors (t -2.4, both halves, 7 of 28 years ahead); 36 variants (residual, residual /
  its vol, excess, raw; 63/126/252 days; top 2 daily, top 2/3 monthly) all within +0.65%/yr of equal weight (t <= 0.4);
  rank IC vs next month -0.02..+0.02. As map confirmation (next 4 weeks vs the sector average): top 2 by residual
  momentum -0.30% (t -2.0), in Leading -0.37% (t -1.9); quadrant entries backed by it no better (|t| < 1.1).
- Weekly oversold flag (added 2026-12-05; `ind.weekly_oversold`, `ind.oversold_episodes`, `job.weekly_oversold`, settings
  `WEEKLY_OVERSOLD*`): weekly bars of ^GSPC since 1950 (`sources.download_ohlc`, unadjusted high/low/close), mean of weekly
  RSI-14, 14-week stochastic raw and 3-week smoothed, and the expanding percentile of the gap to the 34-week average; flag
  while <= 20 on completed weeks. Shown on the technical card plus an expander (history, episodes); saved as
  `weekly_oversold` / `weekly_oversold_episodes`. Measured 2026-12-05 (numbers in `WEEKLY_OVERSOLD_TEST`, which the page
  states): first week of each episode vs an average week, 1995-2026 29 episodes +3.6% next 4 weeks (t 2.4), but 2011-26
  +6.5% (t 3.6) vs 1995-2010 +1.7% (t 0.8) and 1954-94 +0.8% (t 0.8); closes only t 1.8, SPY since 1993 t 1.3. The daily
  gauge at <= 20 or at a cut as rare (<= 12) ~0. Overbought (>= 80) no reversal. The 1950 start matters (from 1927 the
  percentile shifts ~1 pt); keep it.
- Decline severity (added 2026-12-23; descriptive; `ind.decline_episodes`, `job.decline_severity`, settings `DECLINE*`):
  every close >= 10% below the 252-session high of ^GSPC since 1950 (same daily bars as the weekly oversold flag) starts
  a decline that ends at a new 252-session high; each is scored on the 3-year change in BIS private credit / GDP
  (QUSPAM770A, used 9 months after its quarter starts), today's reading placed in a third of past declines. Recession
  signals (10Y - 3M from GS10 / TB3MS, FEDFUNDS, SAHMREALTIME, USREC) are context only. Saved as `decline_severity` /
  `decline_episodes`; an expander under the gauges, open while a decline is under way. Numbers in `DECLINE_TEST` (see
  "Bear markets vs corrections" under Open items), which the page states; rerun the scratch test if the recipe changes.
- Sector internals / leadership / cross-asset (`job.sector_internals`, `leadership`, `cross_asset`;
  settings `INTERNALS_*`, `CONTRIBUTION_WINDOWS`, `LEADERSHIP_WEEKS`, `CROSS_ASSET*`): S&P 500 members
  mapped to sector ETFs by GICS (`GICS_TO_ETF`); weights = today's cap with share count held
  fixed, so contributions approximate the ETFs' holdings. Participation test covers only the
  5 years of member prices and today's members (survivorship). Measured 2026-11-07: ranking
  sectors by % of members beating SPY had IC +0.055 (t 1.3); falling momentum with broad
  participation did not trail falling + narrow (the opposite). Cross-asset links (signed corr of
  weekly changes, since ~1999): oil/XLE +0.58, HY spread/offense-defense +0.42, 10Y/XLRE +0.38,
  10Y/XLU +0.28, curve/XLF +0.17, copper-gold/XLB +0.14. Commodity drivers are Yahoo futures
  (CL=F, HG=F, GC=F), downloaded with the rotation history.
- Sector dispersion (`indicators.dispersion`: std of 4-week sector returns, 63-day average pairwise
  correlation). Measured 2026-11-13 (scratch script; 9 original SPDRs, 340 non-overlapping 4-week
  periods since 2000, each measure z-scored on 52 weeks): no measure, including the spread of
  technical-vote scores, moves leadership persistence (rank corr of last vs next 4-week return over
  SPY, base -0.04; slopes +0.005..+0.021 per z, |t| < 1, ~0 both halves) or makes stretched sectors
  revert more. Only link: high correlation -> wider dispersion next month (t -3.0). The page caption
  states this; the old "rotation matters most" claim was removed.
  Retested 2026-12-04 with a closer copy of a commercial 21-component sector score (scratch `disp/sv21.py`,
  `sv21_test.py`; not in the job): 20/50 and 50/200 SMA crosses, MACD signal cross, RSI-14, Williams %R-36
  (crossovers within 5 / 20 days and 3 / 10-day changes as half-weight momentum terms), price beyond the
  20/50/200-day SMA by 2.5/4/5%; sum / 13.5, on price and on ETF/SPY; dispersion = mean |sector - SPY| absolute
  score + mean |relative score|. The replica was checked against that service's own readings (kept in git-ignored
  `data/simplevisor/`). 12 sector SPDRs incl. XTN, 1999-2026, 339 non-overlapping 20-session periods, enter at
  the next close: relative-score rank IC vs next excess return -0.010 (t -0.5, ~0 both halves); top 3 minus
  bottom 3 -0.20% (t -1.0); leader / improving / weakening / lagging quadrants all within +/-0.5% (|t| < 1.8);
  relative score > 0.3 trailed the middle by 0.37% (t -2.0; 1999-2012 t -1.0, 2013- t -1.7), < -0.3 ~0;
  dispersion (expanding z) vs leadership persistence slope -0.003 (t -0.1).
- Fund flows (`job.fund_flows`, `FLOW_*`): State Street NAV-history xlsx per sector SPDR (needs
  openpyxl), since 2003-12. Flow = change in shares x NAV; splits (Dec 2025 2-for-1s), each
  fund's first 63 days and days moving >50% of assets (XLRE's 2016 spin-off) are excluded;
  signals lag one day. Measured 2026-11-07: no predictive link in either half.
- Global markets and headline economy (added 2026-11-13; descriptive, no gauge uses them):
  `GLOBAL_MARKETS` (~57 US-listed ETFs: equities by region, bonds, commodities, currencies/bitcoin,
  `GLOBAL_PERIOD` 2y download) -> `ind.market_snapshot` -> `global_markets` (returns 1D/1W/MTD/YTD/1Y on
  adjusted closes, 52-wk range position, vs 50/200-day, 200-day slope, RSI-14, weekly sparkline).
  `HEADLINE_ECON` (fed funds target range, 10Y, 10Y-2Y, unemployment, payrolls change, CPI/core CPI/
  core PCE y/y, real GDP q/q SAAR, Atlanta Fed GDPNow for the quarter under way) -> `ind.headline_econ` ->
  `headline_econ.json`; daily series compare with a month earlier, others with the prior release, the nowcast
  with the last reported quarter (plus its track record vs GDP as revised: since 2011 mean miss 1.4 pts, 61
  quarters); the page takes each next release date from TickerLake's `events/calendar` (`release` key).
  GDPNow is coincident, so it stays out of the economic gauge (leading indicators; GDP only sets its weights,
  and one revised quarter moves the gauge ~0.01).
- Funding stress (added 2026-12-03; descriptive, no gauge uses it): `FUNDING` (FRED SOFR, EFFR, IORB / IOER before
  2021-07-29, SOFR99) -> `ind.funding_spreads` -> `funding` (daily since 2018-04, spreads in bp, 5-session medians,
  month-end flag) + `funding_summary.json`; page section "Funding stress (SOFR)" between the gauge table and the
  economy tiles. Month-ends lift SOFR - EFFR ~5 bp on their own, hence the medians. Measured 2026-12-03 (scratch
  `sofr_test.py`, numbers in `config.FUNDING_TEST`, which the page states): the spread's level predicts neither SPY's next
  month nor its drawdown (t -0.6 / -0.2); a 20-session rise came before deeper next-month drawdowns (~0.1% per bp,
  t -2.3, -2.2 beyond VIX and 21-day vol; SOFR - IORB t -2.5) but only in 2018-21 (t -2.1), not since 2022 (t -0.8);
  nothing for 3-month returns. On 2026-12-02 both spreads (+10 / +9 bp) were above 98% of days since 2018.
  A liquidity recipe built on this spread (20%), reserve and balance-sheet levels, an IG spread (Baa-10Y as proxy) and
  65-day vol / 130-day trend of the dollar and the 10Y, z-scored on 3 years, rebuilt 2009-2026 (scratch
  `liq_theirs_test.py`): corr 0.44 with ours; neither predicts SPY's next 1m / 3m (|t| < 0.7, both halves); the funding
  spread barely changes it (corr 0.96 with and without); beyond VIX and 21-day vol its low readings came before more
  next-month vol (t -1.8; 2009-17 0.0, 2018- -1.9), ours -0.9.
- `core.store` retries `os.replace` on PermissionError: on Windows a reader (the running hub)
  briefly blocks replacing a file, which once failed a market run.

## Integrating my other Streamlit projects
- Quick: add the project's script to `PAGES` with an absolute path and remove its
  `st.set_page_config` call (the hub sets it once).
- Preferred: split it into a job that publishes into the hub data folder plus a page that
  only reads (see the status below for the four already done this way).

## Integrated projects (2026-10-26)
Each has `scripts/publish_to_hub.py` in its own repo (on `main`, pushed 2026-10-31), run by `run_jobs.py` with that project's
venv (see `JOBS` in `registry.py`), a read-only page `modules/<name>/page.py`, and its full app
as a `LINKS` entry with an `app` launch spec (ports 8502-8506, started by `start_apps.py`).
Publishers are thin: they call the project's own validated functions, never re-implement them.
- **credit** (credit-spread-analyzer) -> `data/credit/`: spreads, spreads_bps, stress,
  exposure, tiers, forecast, summary.json. Runs before "market". That project stores spreads
  in **bps**; `spreads` is converted to % points for `CREDIT_OVERRIDE` (on). HY is spliced to
  1996 from a licensed file. Its fetcher writes a new ~1.7 MB `data/market_data_*.parquet`
  cache per day (not pruned). Its stress HMM (3 states on Baa levels, refitted each January)
  is near-binary and its regime flips cluster on refit days (6 of 35 year starts vs 0.5% of
  other days, with the spread unchanged): a property of that model, shown as-is on the page.
- **macro** (macro-regime-nowcaster) -> `data/macro/`: walk_forward (copied from its
  `data/features.csv`), summary.json (live nowcast, config from `config/settings.yaml` as in
  `run_nowcast.py`). Only the walk-forward panel is used as history: a single
  `Nowcaster.run()` history is in-sample. The panel is not rebuilt by the job
  (`scripts/build_features.py --start 1967-01-31`, ~9 h in 2026-11, 18.5 h in 2026-12); the monthly task below rebuilds it,
  and the page warns when it is >45 days old.
- **vol** (stochastic-vol-surface) -> `data/vol/`: overview, history, market, forecasts,
  summary.json. No network: reads what the project's own scheduled scrapers wrote, so the
  page flags missed sessions (the scrapers are the Task Scheduler jobs DailyScraper /
  PrecloseScraper).
- **tailrisk** (tail-risk-scenario-engine) -> `data/tailrisk/`: fan, pnl_hist, summary.json
  (incl. hedges with puts priced at the VIX, and stress scenarios from its configs/scenarios).
  One simulation feeds metrics, hedges and the CVaR optimiser. Venv rebuilt 2026-10-26.
  Fixed there 2026-10-26/27: GARCH-t `mu` used as drift; single-asset copula crash;
  marginals/copula fitted on raw returns instead of GARCH-standardized residuals (double-
  counted fat tails, kurtosis 20-120); regime paths started from the long-run mix instead of
  today; 1-day backtest recursion fed each shock in twice; fixed 1.2% put premium; hedge P&L
  mixed log and simple returns; parametric stress scenarios were never applied. It now has
  `tailrisk stress` and `tailrisk validate` (walk-forward of the full 21-day engine). Results
  move ~0.2 pts run to run because Yahoo's adjusted prices differ slightly per download.
- **revisions** (TickerLake) -> `data/revisions/`: sector_revisions, revisions_history,
  revisions_names, summary.json. TickerLake's `analyst` stage (yfinance, no key) snapshots every
  member's EPS consensus daily into `analyst_estimates` and keeps broker rating changes since
  ~2012 in `analyst_ratings` (`tickerlake backfill analyst` for all past members). The publisher
  reads the lake only. The stage runs right after ohlcv in TickerLake-Daily (17:30) so the 18:15
  hub refresh gets the same day's snapshot. Since 2026-12-22 it also publishes `forward` (+ `summary.forward`):
  bottom-up S&P 500 forward P/E, forward EPS in index points (`^GSPC`, which TickerLake's volatility stage now
  stores via `yahoo_indices`) and the cap-weighted 30 / 90-day change in next-12-month estimates
  (`tickerlake.analytics.forward_eps`, tests `tests/test_forward_eps.py`). Per member NTM = FY0 / FY1 consensus
  blended by time left in FY0; total shares from `market/market_caps` held fixed, dual-class once (by CIK);
  snapshots put on today's share basis (SNDK 8-for-1 on 2026-11-20 cut its estimates 8x overnight); a '0y' row
  whose end has passed with 0 analysts has year-stale end dates (AVGO, SNPS, TDG after their Dec 2026 reports),
  so both ends move a year on. On 2026-12-21: P/E 17.7, EPS ~416, +0.5% / +2.3% over 30 / 90 days. Descriptive;
  testable after ~a year of snapshots. Rating changes were backtested there
  (`scripts/backtest_analyst_ratings.py`, 2026-11-07): the move happens before the next open;
  drift after it doesn't beat costs.
- **augury** (augury, added 2026-11-10) -> `data/augury/`: forecast (ticker x horizon 1/5/21: VaR/ES,
  90% price range, vol_ann, gjr_vol_ann, realised_vol_21d, iv), bands (21-day price quantiles), prices
  (last 260 closes), track (every walk-forward forecast since 2016 with outcome: y, var_1/var_5, hit_*,
  cov_*, crps, pit; models "augury" and, for IV tickers and single stocks, "gjr"), summary.json (groups, models,
  iv_views, short_iv_views, earnings {next_release, next_session, multiplier, event_days}, per-ticker scores
  incl. last-250-day Basel zone, errors). Since 2026-11-15 the 8 single stocks add earnings-day variance
  (augury `EventForecaster`, release times from Yahoo `get_earnings_dates`: before 12:00 NY -> that session,
  later -> next; the move's size is the EW mean of the stock's past earnings-day r^2, not a multiple of current
  vol: earnings moves are ~4.5-5.7% whatever the vol level, so a multiple ran too narrow in calm markets and too
  wide in volatile ones) and SPY's 1-day horizon uses VIX9D (`TermForecaster`, `SHORT_IV_VIEWS`); a ticker whose
  model name changed gets its track rebuilt. Measured (augury example 33, walk-forward 2016-): stocks CRPS 1-day
  -1.08%, 5-day -1.08%, 21-day -0.31%, every stock, both halves; on earnings sessions -15.3%, 1% VaR breaches
  16.5% -> 2.3%, 90% band 37% -> 90%; SPY 1-day -0.23% (t -3.3, both halves). Upcoming dates from Yahoo can be
  estimates until confirmed. Tested and left out: CPI / jobs / PPI / FOMC days as extra variance (index
  ETFs ~0, bond / credit ETFs -0.3%, equities slightly worse: their VIX-type views already price the events);
  SPY's own 30-day ATM IV instead of VIX (worse at every horizon); each ticker's own Tradier ATM IV (vol-surface
  project, only Feb-Nov 2026 for 9 tickers, Oct for the rest: pooled 1-day -0.36% t -2.6, MSFT / TSLA -0.7..-3%;
  retest after ~a year of history). Scratch: `events/event_wf.py`, `options_wf.py`. The publisher downloads from Yahoo, cuts
  partial bars (`augury.monitoring.last_final_session`, 4:15 PM New York) and extends the stored track
  record, recomputing only ~40 trailing origins on the original refit schedule (first run ~7 min for
  28 tickers, then ~25 s; `--rebuild` starts over, `--only SPY,QQQ` merges). The page (Risk Forecasts)
  complements Volatility: full return distribution at 1/5/21 days and a daily VaR backtest, not a vol
  level. Full app: augury's `dashboard/app.py` on port 8506 (any ticker, drift/vol views).
- **breadth** (TickerLake, job before "market") -> `data/breadth/`: nyse (the hub's own
  `indicators.breadth` on dividend-adjusted closes of every NYSE common stock, plus `stocks`,
  `provisional`), summary.json. TickerLake's `listings` stage snapshots Nasdaq Trader's symbol
  directories daily (classifies common/preferred/warrant/unit/right/note/etf); `listed_ohlcv`
  (subclass of its ohlcv fetcher, own dataset, never the membership table) keeps bars since 2016.
  Yahoo posts most NYSE names' daily bar hours after the close (11 of 40 at 21:30 on 11-12), so
  the 17:30 run builds missing bars from hourly bars (source `yfinance_1h`), replaced next run.
  Raw closes understate breadth (high-payout CEFs/REITs/MLPs): 11-12 above 20/50/200 = 50.8/47.8/
  41.9 raw, 51.8/50.1/46.2 adjusted (S&P members 66.9/70.6/65.1; the comparison with the trial
  service's readings lives in git-ignored `data/simplevisor/`). The
  market page defaults to NYSE; gauges still use S&P member breadth.
- **events** (TickerLake) -> `data/events/`: calendar, odds, fed, assets, other, history,
  summary.json; page `modules/events` (Events & Odds). TickerLake `econ_calendar` (FRED release
  dates for a curated list in its config; FOMC/ISM dates from Kalshi close times; FRED dates
  "FOMC Press Release" every day, so a calendar built from FRED alone lists FOMC daily) and
  `prediction_markets` (Kalshi + Polymarket public APIs, daily snapshot; `tickerlake.analytics.
  prediction` turns ladders into implied medians). Odds history starts 2026-11-12, but both venues
  serve past prices: Kalshi `/historical/markets` + `/historical/markets/{t}/candlesticks` (hourly
  bid/ask; daily KXINX/KXNASDAQ100 since 2022-04, ~1,100 days) and Polymarket CLOB `prices-history`
  (needs startTs/endTs; `interval=max` returns nothing for closed markets; gamma `/events/keyset`
  past offset 500). Measured 2026-11-12 on Polymarket daily "Up or Down" (17 tickers, 3,888 markets
  since 2025-10, median volume $2.7k): price at the prior close sits at ~0.50 (mean |p-0.5| 0.017)
  and predicts nothing (slope 0.02, t 0.1); at the open it is worse than a normal model from the gap
  and trailing vol (Brier 0.214 vs 0.202) and its deviations from that model add nothing (t 1.0).
  Measured 2026-11-13 on Kalshi daily S&P 500 / Nasdaq-100 ranges read at 11:30 ET (899 / 865 days
  since 2022-12; older events have no strike fields; series INX/INXD/KXINX, NASDAQ100/D/KX...):
  ranges too wide (central 50% held the close 60% / 56% of days, 80% held 88% / 86%; partly
  mid-quotes of empty-bid buckets). Size of the rest-of-day move: Kalshi IQR rank corr 0.35, about
  VIX1D at 11:30 (0.37, QLIKE -10.12 vs -10.07) and adds nothing beyond it (t 1.2 vs 2.6); beats VIX
  and VXN prev close. Direction (median vs Yahoo 11:30 level, ~680 days): S&P slope +0.5 (t 1.2),
  Nasdaq -0.1 (t -1.2). Kalshi minute candles exist only for minutes with a change; historical
  per-market candles use `close`, live ones `close_dollars`; ~4 requests/s.
- **style** (TickerLake, added 2026-11-13) -> `data/style/`: stocks (latest value/growth, quadrant, each
  factor raw and z), stock_history and sectors (month-ends since 2012-12 + latest session), summary.json
  (incl. the backtest). Method in TickerLake `tickerlake.analytics.style` (tests `tests/test_style.py`):
  CRSP-style factors from `filings_facts`, first-reported values usable the day after filing (a quarter
  counts only once every input it uses has been filed: 22% of quarters had an input, e.g. assets or cash
  flow, first filed as a later comparative, median 282 days after net income), quarterly flows from
  3-month or differenced YTD facts, share counts (period averages, not differenced) on today's split
  basis; value = B/P, trailing E/P, S/P, D/P; growth = 3-yr EPS and sales-per-share trend, capex/assets,
  ROA. The analyst-forecast factors are left out until the estimate snapshots (since 2026-11-07) have
  history. Each factor clipped 2.5/97.5%, z vs the cap-weighted mean; latest caps from
  `market/market_caps` when present. ~2 min, almost all in "Quarterly fundamentals". It took 13-16 min in the evening
  refresh until 2026-12-24 because Windows throttled the task (114 s since); see power throttling under Scheduling. Backtest (2026-11-13, 167 month-ends,
  353-503 members with prices): stock-level rank IC next 1m value +0.004 (t 0.2), growth +0.004 (t 0.4),
  ~0 both halves; cheap-and-growing corner -0.17%/month (t -1.2); sector next-3m IC value -0.05 (t -1.0),
  growth +0.07 (t 1.5). TickerLake's membership file has GICS sectors only for current members, so
  removed members drop out of sector averages (never compare against sector medians for history: a
  blank sector then flags exactly the stocks that later left the index). The page (Value & Growth) states
  this from summary.json and calls itself descriptive; keep it that way if the recipe changes.
- **buybacks** (TickerLake, added 2026-11-13) -> `data/buybacks/`: stocks (current members: last quarter's and
  trailing-year buybacks from `PaymentsForRepurchaseOfCommonStock`, buyback yield, 1-yr split-adjusted share
  count change, remaining authorization and when an increase was last reported, estimated blackout status,
  reopen / next-shut dates, release behind them and its source), blackout_share (business days 2010 -> 90
  days ahead, share of members and of today's cap estimated in blackout, `projected`), summary.json. Method in
  TickerLake `tickerlake.analytics.buybacks` (tests `tests/test_buybacks.py`): window shuts 14 days before
  the fiscal close, reopens 2 business days after the release. Release dates: TickerLake
  `scripts/backfill_earnings_releases.py` (one-off, ~4 min; full SEC submissions incl. older pages, same
  rule as the announcements stage: last Item 2.02 8-K 7..75 days after the close and before the 10-Q/10-K;
  41.6k quarters, 630 companies, 97% matched, median 29 days) -> `data/earnings_releases/`, topped up
  from the announcements stage's dated surprises; upcoming from Finnhub calendar rows, else the company's
  median lag. Membership history starts 2010. Measured 2026-11-13 (scratch `style/buyback_test.py`; numbers
  in `modules/buybacks/config.py` TEST, which the page states): share in blackout vs S&P next 20 days rank
  corr +0.12 (t 1.5, the opposite of the "blackout = weak market" lore); next day t 0.6; heavy buyers (top
  fifth, yield >~5%) open-minus-shut vs the rest +2.75 bp/day (t 1.2; 2010-17 +5.3, 2018-26 +1.3). Rerun
  the backfill now and then (new companies; the stage only dates quarters with a Finnhub surprise).
- **buyback_news** (SentIQ + Claude, added 2026-11-13) -> `data/buyback_news/`: candidates, classified,
  announcements, classify_summary.json; shown in the Buybacks page's "Recently announced" section. No new
  SEC fetcher (rate limits): SentIQ's `scripts/publish_buyback_candidates_to_hub.py` (job "buyback_news",
  read-only over SentIQ's store) reads each stored 8-K's primary document + exhibits from its raw store
  (`body_text` is truncated) and keeps passages where a share repurchase sits near an authorization /
  program / increase / ASR / tender word (repo agreements dropped). Full rescan (`--rebuild`) took ~100 min
  for 61k 8-Ks since 2019 -> 14.7k candidates (~400/month in 2026); daily runs rescan 3 days.
  `modules/buybacks/news.py` (job "buyback_news_classify") has Claude Haiku 5.5 (thinking off, structured
  output, no server-side fallback for Haiku) classify each candidate once, cached by accession: kind, first
  disclosed here, amounts. Daily: last 30 days, at most 300 (~$0.0003 each, ~1.4 s serial). History via the
  Batch API (`python -m modules.buybacks.news estimate|backfill --yes|collect`; estimate ~$1.74 for 14.7k);
  paid runs need the user's OK. Opus 5.5 would cost ~40x (~$106 backfill, ~$130/yr). Checked 2026-11-13 on
  300 filings: ~92% of flagged announcements were real first disclosures (misses: recaps of ASRs executed
  earlier, "intent" to use remaining capacity); ~7% of verdicts change on a rerun. Announcements dedupe on
  (company, amount) within 120 days. Backfill done 2026-11-13: 14.7k classified, $2.06 in total, 1,909
  announcements. Event study the same day (scratch `bb_event.py` / `bb_open.py`; numbers in
  `modules/buybacks/config.py` ANNOUNCE_TEST, which the page states): last close -> first close after the
  filing +1.30% over SPY (t 7.5); in earnings releases +1.52% vs same-week earnings releases that only recap a
  program (t 4.2); nothing after (next 20 / 60 days ~0); filed outside the session, next open -> close still
  +0.41% (t 4.5, buyback-only 8-Ks) / +0.57% (t 2.6, in earnings releases), recaps ~0, before costs.
  `tradable_at` is the next tradable moment (after-close filings map to the next 9:30); filing times
  (`published_at`): 44% 6:00-9:30 ET, 49% 16:00-18:15, so only the evening half is on the page before the
  open with the 18:15 refresh.
- Projects are found next to the hub (`registry.project()`: `<name>` or `<name>/<name>`; override
  with `HUB_PROJECTS_DIR`). A job whose project or venv is missing is skipped, not failed.
- Tests here use synthetic data in each publisher's schema; if a publisher's output changes,
  update the matching fake in `tests/test_smoke.py`.

## Scheduling
- `scripts/register_task.ps1` registers `\MarketCompass\HubRefresh` (weekdays 6:15 PM, pythonw,
  S4U), after the vol scrapers (`\StochasticVolSurface\DailyScraper` 4:30 PM). The user runs
  it; registering persistent tasks needs their approval.
- `scripts/register_panel_task.ps1` registers `\MarketCompass\MacroPanelRebuild` (20th of each
  month, 8 PM, S4U; registered 2026-11-08, needs an elevated prompt). It is XML-defined (the cmdlets
  have no monthly trigger; time limit 24 h, since a limit kills the wrapper but not the build, so its
  post-steps are lost) and runs `scripts/rebuild_macro_panel.py`: deletes a features.partial.csv
  older than a day (resuming pins that run's FRED cache), keeps features.prev.csv and restores it
  if the new panel is shorter, then runs `run_jobs.py --only macro`. Log: `data/logs/macro_panel.log`.
- `scripts/register_buyback_task.ps1` registers `\MarketCompass\BuybackPreOpen` (weekdays 9:20 AM, S4U, no
  catch-up): `run_jobs.py --only buyback_news buyback_news_classify` (~20 s), so pre-open 8-Ks are on the
  Buybacks page before 9:30. Checked 2026-11-13: SentIQ polls EDGAR every 2 min (live since 2026-10-13),
  median 4 min from acceptance to first seen; 87% of 6:00-9:30 filings seen before the open. EDGAR
  disseminates nothing after 17:30 ET, so later filings appear at ~6:00 next day (not a SentIQ gap); the one
  real outage was 2026-10-28/29 (~250 filings hours late).
- TickerLake-Daily (17:30, ~2 h) runs its options stages (~75 min, nothing in the hub reads them) last since 2026-12-23, so
  every stage the 18:15 refresh reads (analyst, listed_ohlcv, calendar / odds, filings, earnings) finishes by ~17:53
  on a normal night (~18:17 before the power-throttling exemption below). Not when Yahoo is slow: on 2026-12-23 every batch took ~3x longer from the first one, listed_ohlcv
  ran 54 min and ended 18:48, and the refresh published the previous session's NYSE breadth and odds.
- `scripts/register_catchup_task.ps1` registers `\MarketCompass\TickerLakeCatchUp` (weekdays 7:15 PM, S4U, no catch-up):
  `run_jobs.py --only breadth events` (~30 s), so a late TickerLake run still reaches those pages the same evening. If
  the evening refresh still holds `jobs.lock`, the run is skipped. The analyst brief (~18:28) can still see stale
  NYSE breadth on such nights.
- Power throttling: Python ran several times slower in the scheduled tasks than by hand because Windows
  throttles windowless background processes (EcoQoS switched on by hand: a CPU loop 5x slower, breadth 17 -> 51 s;
  BelowNormal priority alone changes little; child processes don't inherit the setting). Exempted 2026-12-24 from an
  elevated prompt with `powercfg /powerthrottling disable /path <exe>` for uv's shared CPython 3.13 (python.exe and
  pythonw.exe, under both `cpython-3.13-...` and `cpython-3.13.16-...`); undo with `reset`. TickerLakeCatchUp breadth /
  events: 68 / 115 s before, 150 / 28 s on the first run after (breadth unexplained), 12 / 19 s on the second (14 / 18 s
  by hand). First full refresh after it (2026-12-28): 13 min vs 40 on 12-24, style 114 vs 796 s, market 61 vs 241,
  macro 91 vs 249; TickerLake's stages before options took 23 min vs 47. If jobs turn slow again, check this first; redo it when uv installs a new 3.13.x (the folder name changes);
  SentIQ's 3.11 (`cpython-3.11.12-...`) exempted 2027-01-02: hourly job 51-163 s the week before, 22-24 s after (20 s by hand).
- Task triggers created with a UTC offset (`...T16:30:00-04:00`) fire an hour early after DST
  ends. `scripts/fix_task_timezones.ps1` strips the offset so they follow local time; S4U tasks
  (HubRefresh, DailyScraper, PrecloseScraper, TickerLake-Daily) need an elevated prompt.

## Growth vs value (modules/growth_value)
- Job "growth_value" (after "style"): downloads Ken French's monthly 2x3 size / book-to-market file (`FRENCH_URL`,
  0.6 MB), builds for large growth (BIG LoBM) vs large value (BIG HiBM) the value spread (French's June BE/ME moved by
  each month's return since June), the investment gap (growth minus value asset growth, FY t-1 vs t-2, from July t) and
  the profitability gap; z-scores against earlier months only (>= 10 years). Rule: value when the investment-gap z > 0.
  Backtests on time and 2/4/6 months late (French posts July data ~October), once a year, and on VUG/VTV, MGK/VTV
  (Yahoo). `calc.py` is pure; `demo.py` writes a French-format file with a planted relation.
- Measured 2026-11-14 (the job's own numbers, which the page states): rule +3.2%/yr over 50/50 (t 3.7) 1974-2026,
  +1.5 (t 1.5) before 2000, +4.9 (t 3.5) after; 4 months late +2.2 (t 2.4); ETFs +1.9-2.0 (t 1.5-1.7). One reading per
  July vs the next August-July: t 3.3, without 1998-2001 t 1.8, positive in 6 of 6 decades (the research script's
  4.1 / 2.75 counted July itself, the month of the reading). Best of ~45 growth/value timing ideas tried (`TRIES`).
- Live version: TickerLake's style job publishes `style/gaps` (`style.style_gaps`: members with positive book split at the
  30th / 70th book / price percentile by count, cap-weighted 4-quarter log asset growth clipped 2.5/97.5%, aggregate
  B/P and ROE). It runs ~12 months ahead of French's (French fixes each July from the prior fiscal year): corr 0.17 same
  month, 0.48 with French 12 months later (growth side 0.69, value side 0.19, different universe), so the page shows it
  as an "early estimate" calibrated on French a year later (`LIVE_LEAD_MONTHS`), never as the signal.

## Stock & portfolio risk (modules/risk, added 2026-12-01)
- Job "risk" runs after "market" and reuses its price panels, which the market job now saves as `market/stock_closes`
  (members, 5 years) and `market/etf_closes` (its ETFs + the global-markets ETFs); no second download. It adds any
  ticker in the saved holdings (`risk/holdings`) the panels lack (Yahoo, 5 years; `CASH` is a built-in holding that
  never moves) and Ken French's daily 5 factors + momentum (download; they end ~2 months back). Keeps only sessions
  SPY traded. Writes `stocks` (per name: beta, R^2, idiosyncratic vol, 1m/3m/1y and forecast vol, 1-day VaR / ES
  95/99 over 504 sessions, 1-year max drawdown, factor loadings), `daily_returns` (float32, for the page's portfolio
  maths), `rolling_beta` (24 month-ends), summary.json. `calc.py` is pure.
- The page (Portfolio section, "Stock & Portfolio Risk") has a holdings editor; it saves `risk/holdings` itself, the
  second deliberate exception to "pages only read" (input, not results). Portfolio: weighted beta, vol from the
  covariance of the last 252 and 63 sessions (geometric mean), risk share per holding, R^2 vs SPY, diversification
  ratio, historical VaR with today's weights, SPY hedge in dollars, deepest SPY declines replayed, factor exposures.
- Estimators chosen by a test (scratch `risk/validate.py`, `semi.py` on TickerLake member prices incl. removed members;
  numbers in `config.VALIDATION`, which the page states): 155 month-ends 2012-12..2025-10, ~440 members, target = next
  52 weeks' weekly OLS beta. Welch slope-winsorized beta (daily, 3 yrs, half-life 126 sessions, clip [-2, 4] x SPY)
  -9.7% MSE vs 1-year daily OLS (t -4.4; both halves; -15% vs next year's daily beta). Weekly 2-year OLS +12.9% (+22%
  since 2019), monthly 5-year +35%, Blume +1.4%, Vasicek on weekly 2y +4.9%, shrinking the winsorized beta 20% worse.
  Vol (log MSE vs 1-year): geometric mean of 3-month and 1-year -8.3% next 3 months (t -1.4), -2.1% next year; 1-month
  +41 / +66% and RiskMetrics EWMA 0.94 +11 / +31% worse. Downside minus upside beta does not persist (rank corr with
  next year's gap +0.02 daily, -0.01 weekly; plain beta forecasts next year's downside beta better), so not shown.
- Beta level (2026-11-30): the median member's beta to SPY is 0.60 (winsorized) / 0.70 (2-year OLS), R^2 0.14; RSP's beta
  0.75. Before 2023 the median was ~1.0 and R^2 ~0.3 (2-year OLS on TickerLake prices: 2014 1.01, 2021 1.07, 2023 0.95,
  2024 0.87, 2025 0.80): SPY's largest members dominate it. The page states this; it is not a data error.

## Look-alikes (modules/analogs)
- Job "analogs" runs after "market" (reads `market/long_history` and `credit/spreads`, no
  network). `engine.py` is pure: `build_state` (features in `config.FEATURES`, each shifted by
  its publication lag), `find_analogs` (z-scores on data up to the test date, weighted RMS
  distance, distinct episodes >= `SEPARATION_DAYS` apart, candidates end `PATH_DAYS` before
  the date so outcomes are known), `evaluate` (walk-forward, non-overlapping months).
- Measured 2026-10-27: no skill on direction (rank corr -0.03, 297 months); next-month vol
  0.48 vs 0.58 for "last month's vol continues", adding 0.21 beyond it. The page states
  this from the numbers; keep it that way if features change.
- The economic gauge is deliberately not a feature (revised data, full-sample weights).

## Analyst (modules/analyst)
- Claude (`config.MODEL`, claude-opus-5-5) via the SDK tool runner with read-only tools in
  `tools.py` (plain functions over the hub store; `agent.py` wraps them with `@beta_tool`).
  Server-side refusal fallback is on (`fallbacks="default"` + `config.FALLBACK_BETA`).
- Job "analyst" runs last and writes `analyst/brief.json` + `brief_history.json` (one per
  day, `BRIEFS_KEPT`). Without credentials it logs a skip, it doesn't fail the run.
- The page's chat is the one deliberate exception to "pages never call the network".
- Each brief attempt writes `analyst/last_attempt.json` (ok + a one-line reason, e.g. a 401 means the
  key was rejected). The page warns when the latest attempt failed after the brief it shows; the job
  still raises so run_jobs logs it as FAILED.
- Tools say what lag is normal so briefs don't report it as missing data: the economic gauge's
  final month trails by 1-2 months (75% coverage rule); the macro panel is a monthly-rebuilt
  walk-forward history (~9 h, rows knowable 60 days after their month); HYG's thin chain often
  misses the 30-day fit, so `vol_overview` adds the last available reading with its date.
- Needs `ANTHROPIC_API_KEY` in `.env` (app.py and run_jobs.py load it). Tests never call
  the API: they fake the client / `agent.ask`.

## Data quirks
- Yahoo can serve today's row half-filled after the close (e.g. VIX but not SPY);
  `job.last_complete_session` cuts all market prices to the last complete session.

## Open items / ideas
- Gauge band cut-offs, tested 2026-11-28 (scratch `liq_cuts.py`, `econ_cuts.py`, not in the job). The cut-offs are
  round numbers, not taken from any paper. Liquidity: averaging 8 partly correlated factor scores gives the
  composite an sd of ~22, so at +/-35 it sat 7 / 91 / 2% tight / neutral / loose (2006-26; never LOOSE in the last
  5 years). Now +/-20 (~ its 20th / 80th percentile, -17 / +18; 18 / 67 / 16%). No cut-off, fixed, walk-forward
  percentile or rescaled composite predicts SPY: looser band -> higher next 1m / 3m return NW t 1.1 / 1.3 at +/-20,
  at most 1.6; rank IC +0.09-0.10 (238 months, ~+0.08 both halves). Tight months were followed by more vol (20 vs
  15%) and deeper 1-month drawdowns (-4 vs -2.4%), but beyond last month's vol the gauge adds nothing (t -1.0).
  Z-score window, tested 2026-12-03 (scratch `liq_windows.py`, 2005-11..2026-12, reading 5 sessions late): left at 3
  years. On 2026-12-02 the 3-year window put the real yield, dollar and HY spread at their 93-98th percentile (the
  last 3 years were calm), reading -40.7 vs -16.9 / -26.3 / -19.9 on 5-year / 10-year / expanding windows. None
  predicts SPY: NW t next 1m / 3m 1.3 / 1.4 (3y), 0.7 / 1.0 (5y), 0.4 / 0.8 (10y), 0.0 / 0.0 (expanding), weaker the
  longer the window; tight vs loose vol and drawdowns alike on every window, nothing beyond trailing vol (|t| < 0.7).
  An expanding window has sd 11 and is skewed (20th / 80th percentile -4 / +15, below -20 2% of sessions), so it would
  need new bands. The IG spread input (credit project) starts 2023-12, so that factor only began scoring in late 2026.
  Economic: sd 27, +/-35 gives 10 / 83 / 7% (1954-2026), so it was left at +/-35. Against French market returns
  1954-2026 (lag 1 month; stored history uses revised data and full-sample GDP weights): rank IC next 3m -0.03, 12m
  -0.10 (t -0.8), ~0 both halves. CONTRACTING was followed by lower 3m returns (1.0 vs 3.2%), higher vol (19 vs 13%)
  and deeper 3-month drawdowns (-8.5 vs -4.0%), but higher 12m returns before 1990 (17 vs 12%); EXPANDING did no
  better than MODERATE. Beyond trailing vol it adds little for next-3m vol (t -1.7).
- Earnings as an economic-gauge input, tested 2026-12-21 (scratch `eps/member_eps.py`, `eps/econ_eps_test.py`; not
  added): the gauge's own recipe (6 / 12-month change, 240-month z, weight = corr with GDP y/y 6 months later; the 16
  inputs score 0.31-0.62 except the curve -0.06 and real M2 0.15). NIPA corporate profits (FRED CP, CPATAX, 1952-), used
  from quarter start + 6 months (published 2-3 months after the quarter): weight 0.14 / 0.19 (12-month 0.09 / 0.15); dated
  at their own quarter they would score 0.44-0.46, so it is the publication lag that kills them (profits are coincident).
  Walk-forward composite (weights refit monthly on past data, 1975-2026) corr 0.679 -> 0.681; beyond it NW t 1.3 (1975-99
  2.3, 2000- 0.5), 12-month t 1.8 (2.8 / 0.9). S&P member reported net income (TickerLake `filings_facts`, first-reported
  quarters known before each month-end, point-in-time members, same-company TTM growth; ~200 members in 2011, ~470 now):
  weight 0.02 (6m) / -0.12 (12m) 2015-26, raw 2011-26 0.00 / -0.15; beyond the composite t -0.4 / -1.6. GAAP net income
  swings on one-offs (2026: +37% y/y on investment mark-ups). Side finding: against growth still to come (next 6 months
  only, not the y/y target) the composite's corr is 0.51 in 1975-99 but 0.14 since 2000; most of its fit is the present.
- Technical gauge, tested 2026-11-28 (scratch `tech_cuts.py`, not in the job; SPY 1993-08..2026-08, reading used a
  session late): bands left at 40/60 with labels at 20/80. Sessions split 9 / 20 / 25 / 36 / 10% oversold ..
  overbought (median 57: RSI and stochastic run high in a rising market), so the extremes are balanced; re-centering
  on percentiles (20th / 80th = 31 / 74) only hides the drift. Direction flips: 2010-26 low readings led (oversold
  +2.1% next month vs +1.1% neutral, NW t of higher band -> higher return -2.2..-2.5 for every cut-off), 1993-2010 the
  other way (t +0.3..+1.4); rank IC next month -0.05 (t -1.0). Low readings came before higher vol (26 vs 13%) and
  deeper 1-month drawdowns (-4.2 vs -2.0%); beyond 21-day vol alone t -3.9 both halves, but with VIX and 5-day vol
  added t -1.9 / -0.2, and ~0 with the 63-day drawdown. A longer ranking window does not stop pullbacks reading
  BEARISH (median 57 / 58 / 58 for 2 / 5 / 10 years; below 40 with SPY > 3% above its 200-day 10.9 / 9.7 / 9.2% of
  sessions): the short-term components (RSI, stochastic, MACD) cause it. More weight on the 200-day distance would.
- Fear / greed gauge, tested 2026-11-28 (scratch `fg_cuts.py`, not in the job): the stored history starts 2022-08, so
  it was rebuilt from 1993 with `ind.fear_greed` on long inputs (hub SPY / VIX, credit project HY / IG, a DGS10
  return proxy for IEF, Ken French 49-industry breadth); vs the stored gauge corr 0.94, mean abs gap 4.8. Corr with
  the technical gauge 0.87. Bands left at 40/60 with labels at 20/80 (rebuild 15 / 19 / 26 / 32 / 10%, stored
  8.5 / 16 / 30 / 34 / 11%). Next month by label: extreme fear +2.0%, fear +1.0, neutral +0.7, greed +0.8, extreme
  greed +0.8; NW t of greedier band -> higher return -1.6..-2.1 by cut-off (1993-2010 -0.7..-0.8, 2010-26
  -1.7..-2.4); rank IC next month -0.08 (t -1.6; -0.12 / -0.07 by half), 3 months ~0. Beyond the technical gauge
  t -2.4 / -0.3 by half. Fear came before more vol (25 vs 13%) and deeper drawdowns (-3.9 vs -2.0%), nothing beyond
  VIX and 5-day vol (t -0.8). The page caption says only the fear side has led; keep it that way if the recipe changes.
- Calibrate gauges against SimpleVisor readings during the trial (log both daily).
- FMP (checked 2026-11-07): no fund-flow endpoint; analyst estimates are current consensus only
  (Starter: annual, US); Starter has historical analyst grades for US stocks, which Yahoo also
  serves free (TickerLake `analyst_ratings`), so there is nothing to backtest before buying.
- Test whether gauges built on NYSE breadth track SimpleVisor better than S&P member breadth.
- Stock scores, research only (2026-11-13, scratch scripts `style/scores_*.py`, not a job): Piotroski F (9
  signals), Mohanram G (8, medians across all members), gross profit/assets, net share issuance, asset
  growth, 12-1 momentum, 1-yr volatility, a 7-check trend list (above 50/200-day, 50 > 200, RSI 40-70,
  volume ratio > 1, 1m and 3m up) and an equal-weight composite of the five literature ones; S&P members at
  167 month-ends 2012-12..2026-10, same point-in-time rules as style. Rank IC with next-month return, all
  |t| < 2: F -0.005, G +0.001, trend -0.013, gross prof +0.007, buybacks +0.019 (t 1.9; 3m +0.037, t 2.0,
  both halves positive: the only one in line with its paper, and one of nine), asset growth -0.006,
  momentum -0.004, low vol -0.027 (t -1.5, wrong sign), composite -0.009. F among the cheapest third
  (where Piotroski applied it): high minus low -0.76%/month (t -1.1). A first pass showed low-G stocks
  trailing 1%/month (t -10): that was the blank-sector look-ahead above, gone once fixed.
- Pairs trading, research only (2026-11-13, scratch `pairs/pairs_test.py`, not a job): each month-end, Engle-Granger
  on the trailing 252 sessions (log prices, ADF 1 lag, 5% = t < -3.34, 1% = t < -3.90); trade |z| > 2, hold 20
  sessions or until z crosses 0 (max 60); returns per gross dollar; costs 2 bp/side ETFs, 5 bp stocks. ETFs: 96
  sector/style/global/bond/commodity ETFs, 2001-2026, ~3,650 pairs/month: 8.3% pass at 5% (chance 5%), and passing
  one year barely raises the next year's pass rate (12.8% vs 9.7%). Stretched 5% pairs -0.2 bp per 20 days gross
  (t 0.4); 1% pairs +26 bp (t 1.7; since 2014 t 0.5; 37 of 945 trades IVV/SPY); stretched non-cointegrated pairs
  kept diverging (-17 bp, t -1.9). S&P 500 stocks within GICS sub-industry, 2011-2026, ~1,300 pairs/month (today's
  members only, which flatters reversion): 7.1% pass, persistence 8.6% vs 7.9%, 5% pairs -10 bp (t -0.6), 1% pairs
  -32 bp (t -1.0); exit-at-mean variants t < 0.7; negative after costs. Full grid (`pairs/pairs_grid.py`, Gatev-style
  monthly cohorts, committed capital, net of costs): methods EG 5% / 1%, distance (20 smallest SSD), Kalman beta (EG 5%
  selection) x formation 63/126/252 x entry 1-3 sd x execution at the signal close / next open / next close x trading
  period 21/63 sessions = 360 variants each. Stocks: 0 with t > 2, 60 with t < -2, 24% positive. ETFs: 41 with t > 2,
  45 with t < -2; every strong one is Kalman entering at the signal close (k = 1, t up to 4.5), which is mostly
  closing-print noise: per trade 52 bp net at the signal close, 20 bp at the next open, 8 bp at the next close (F 126,
  T 63). Best implementable variant chosen on 2001-13 (Kalman F 126, k 1, next open, T 63): 2014-26 t 1.4, ~3 bp/month
  on committed capital, spread over 2,600 pairs (largest in foreign-country and commodity ETFs, i.e. time-zone
  staleness); at 10 bp/side ~0. Intraday timing untestable (1-minute bars only since 2026-08-27). No page built.
- Growth/value timing, research only (2026-11-14, scratch `rot/improve.py`, not a job): Ken French large growth vs
  large value (BIG LoBM / BIG HiBM, daily 1926-2026-09), signal at the close, trade next close, 10 bp per switch, vs a
  50/50 blend and vs a constant mix with the same average growth share. Contrarian on the 50-day deviation of log G/V
  -0.65%/yr (t -0.9), timing ~0; trend did better before 2000 (ratio > 200-day avg +1.5, t 2.1; Kalman slope +1.8, t 2.5;
  variance-ratio switch +1.4, t 1.8) but ~0 since 2000 and on VUG/VTV, MGK/VTV. Walk-forward ML (logistic, boosted trees,
  random forest; price, rates, credit, inflation, + macro panel), retrained each January: rank IC 0.00-0.05, accuracy ~50%,
  best +1.1%/yr t 1.3; the macro panel made it worse. Credit spread widening 6m -> growth +1.2 (t 1.5). Nothing tradable.
  Fundamentals (`rot/improve_vs*.py`): the investment gap is the one signal that held up; built as the Growth vs
  Value page (see its section below).
- Market regimes, research only (2026-11-15, scratch `regime/regime_test.py`, `risk_test.py`, `regime_rules.py`,
  `daily_map.py`; not a job, no page): US market (French daily Mkt-RF + RF since 1926), daily / weekly / monthly, walk-forward
  from 1950 (expanding window, refit yearly, every 2 years daily), causal inference only (HMM forward-filtered probabilities,
  jump-model forward DP, Kalman filter not smoother). Gaussian HMM K 2-4 on returns, returns + log vol, and Kalman-filtered
  drift (local level, gain falls with vol) + log vol; GMM; statistical jump model (EWMA return / downside dev / Sortino at 3
  halflives, 3 jump penalties); rules: SMA (200d / 40w / 10m), Kalman drift sign and its z = m/sqrt(P) up/sideways/down,
  vol vs expanding median, trend x vol maps. State -> exposure from training (next-period mean > 0, or mean/var scaled),
  long/flat, 5 bp. Everything looks good before 1988 and fails after: market autocorrelation flipped (daily +0.20 in 1950-87,
  -0.06 since 1988; weekly +0.09 / -0.08), so short trend / regime rules caught stale-price momentum in the old index. Daily
  Kalman drift sign Sharpe 1.40 then 0.24 (B&H 0.56 / 0.54); daily jump model K3 0.91 then 0.32; weekly Kalman drift 0.97
  then 0.29; since 1988 no regime model beats buy-and-hold or vol targeting (0.58-0.60), timing alpha vs a same-exposure mix
  t < 1 everywhere, mostly negative. Only the 10-month SMA held up (Sharpe 0.62 / 0.63, max drawdown -32% vs -55%), and
  that is lower exposure, not timing (alpha t 0.03 since 1988). As risk descriptions (normal forecast of the next period
  from the state's past mean / sd, log score): no regime set beats a plain EWMA vol estimate; vs it, monthly SMA x vol +2.3
  (t 2.2) since 1988 but -4.2 (t -2.5) before, HMMs / jump models -0.4..-10 (several t < -2); daily trend x vol on the next
  21 days -0.4 (t -0.4). Weekly data and Kalman pre-filtering did not change any of this.
  Non-price inputs, same day (scratch `regime/macro_regimes.py`, `risk_managed.py`; monthly, OOS 1965-, halves 1965-94 /
  1995-): Baa-Aaa and Baa-10Y (level, z, 6m change), 10Y-3M curve, CPI y/y (lag 1) and its 12m change, the macro
  nowcaster's walk-forward panel (lag 2: recession prob, Sahm, factors), and since 1997 HY OAS, the credit project's
  walk-forward stress HMM, VIX. Breadth not tested (5 years of S&P member breadth, NYSE since 2016). Direction: risk inputs
  point the "wrong" way for risk-off rules, high spreads / recession odds / VIX were followed by higher 12-month returns
  (recession prob IC +0.34 t 3.1 in 1965-94, +0.10 t 0.8 since; spreads +0.23 / +0.07-0.13; 6m credit widening +0.31 t 3.1,
  then -0.16 t -1.7); inflation level -0.26 (t -2.0) since 1995. 14 risk-off rules: none beats buy-and-hold on timing in both
  halves (curve inverted t 1.7 / 0.3, inflation up 1 pt t 0.8 / 1.2; HY widening 3m since 1998 Sharpe 0.57 vs 0.46, t 1.4 /
  -0.9). HMM / GMM / jump model on macro vectors (with and without market trend / vol, and on the nowcaster factors), 56
  variants: nothing holds in both halves (best "all" t 2.1). Beyond realized vol, next-month risk: VIX +5.3 x100 log score
  (t 2.4, both halves positive), below 10-month average +1.1 (t 2.3), inflation level +1.0 (t 2.6); fitted regime states add
  nothing. Vol-managed long/flat with sd from vol + VIX + trend + inflation: since 2003 Sharpe 0.71 vs 0.60 buy-and-hold, max
  drawdown -33% vs -55%, alpha on the market +1.7%/yr (t 1.85); vol alone +0.8 (t 0.9); before 1995 vol management lost
  (-0.4..-0.6%/yr). Against augury's own SPY forecasts (which already pull toward VIX; track since 2016, scratch
  `regime/augury_check.py`), neither input helps: rescaling its std walk-forward from 2019 by below-200-day gives +0.09 (t 0.6)
  at 5 days and -1.6 (t -1.4) at 21; inflation -2.6 (t -2.6) and -16.9 (t -2.0) (its 21-day bands were too wide when CPI y/y
  > 3%, mean (y/std)^2 0.66). Below the 200-day its 1-5 day bands run slightly narrow ((y/std)^2 1.06-1.15, 90% band 85-86%),
  not enough to fix out of sample. So no risk dial was added to the Risk Forecasts page.
- Gauges in combination, research only (2026-11-15, scratch `combo/fetch_data.py`, `combo_test.py`, `combo_more.py`;
  not a job): weekly S&P 500 1991-2026-09 with long-history gauges: hub `technical` and `fear_greed` recipes on long
  inputs (VIX, Baa-10Y as the junk component, a 10Y return proxy, breadth from Ken French's 49 industries), -NFCI as
  liquidity, Baa-10Y level / 13-week change, % above 200-day, VIX, VIX - realized, 21-day realized vol, industries above
  200-day, nowcaster recession probability (2-month lag), 10Y-3M, CPI y/y. AAII refuses automated downloads (403); CBOE's
  put/call CSV ends 2019-10, so neither was used. Targets: next 4 / 13-week return, a 5% drawdown within 21 sessions.
  Pre-stated combinations (halves 1992-2008 / 2009-2026): oversold with credit NOT widening did not beat oversold with
  credit widening (2009+: +1.00% vs +2.22% next 4 weeks); fear + oversold beat oversold alone only in 2009+ (13 weeks
  +5.9% vs +3.0%, t 2.3; 1992-2008 +1.7 vs +2.1); risk-off (below 200-day, VIX above its 1-yr median, credit widening)
  raised 5% drawdown odds to 40% / 31% vs 13% in both halves, but below-200-day alone gives 32% / 29%; overbought + greed
  with narrow breadth occurred 2 weeks in 35 years (untestable). Walk-forward from 2000 (refit each January, expanding):
  all gauges in a ridge model, rank IC with next 4 weeks -0.04 (2000-12) / +0.14 (2013-26, t 2.2), next 13 weeks -0.14 /
  +0.21; boosted trees worse; single gauges mostly negative out of sample (relations learned in the 1990s reversed:
  trend -0.22, t -4.8). Drawdown odds: VIX + realized vol AUC 0.627 / 0.621; all gauges 0.448 / 0.624; vol + any one
  gauge at most +0.02 (technical, breadth, fear/greed); a rolling 10-year window was worse everywhere. So no combination
  adds reliably beyond volatility for risk, and no direction model holds in both halves.
- Sector / industry / factor rotation, research only (2026-11-16, scratch `rotf/rotation_signals.py`, `etf_check.py`,
  `why.py`; not a job). Ken French 49 industries (monthly since 1926), signals fixed up front, monthly rank IC with next month
  (NW t): 12-1 momentum +0.079 (t 7.0) 1930-63, +0.079 (4.7) 1964-94, +0.040 (3.0) 1995-2026, +0.037 (2.3) 2010-26; residual
  momentum (net of beta x market) similar (+0.043 / +0.037); 52-week-high fades (+0.021 t 1.2 since 2010); 1-month reversal,
  industry B/M and low vol ~0 since 1995. But since 2000 it is borderline: 49 industries IC +0.029 (t 2.1), top-minus-bottom
  quarter +3.8%/yr (t 1.3); 12 industries +0.040 (t 1.9); the 20 largest of the 49 +0.015 (t 0.8), so what remains sits in
  smaller industries. On tradable ETFs (top k equal-weight, 10 bp/turnover): 11 sector SPDRs 2000-26 IC +0.006, top 3 vs
  equal weight +0.07%/yr (t 0.0); 24 industry ETFs 2008-26 IC +0.013, top 5 +1.9%/yr (t 0.7; -1.0 then +4.6 by half);
  residual momentum no better. Factors (Mkt, SMB, HML, RMW, CMA, Mom, ST/LT reversal, 1963-): time-series factor momentum
  (hold a factor only after a positive 12 months) alpha over always-on +0.9 (t 2.1) / +0.8 (1.6) / +0.7 (1.3) for 1964-94 /
  1995-2026 / 2010-26; cross-sectional (top half) +1.0 / +1.3 / +1.7 (t 1.2-2.0); valuation-spread timing (Haddad-Kozak-
  Santosh, B/M of long minus short leg, price-updated) +1.4 / +0.2 / +1.2 (t < 1.7); vol-managed factors ~0 or worse except
  Mom. These are paper long-short factors; on long-only factor ETFs (MTUM, VLUE, QUAL, USMV, SIZE, IWF, IWD, IWM, 2014-26)
  12-1 ranking IC -0.015, top 3 vs equal weight -0.2%/yr. Net: nothing tradable beyond the growth/value investment gap.
  Follow-ups the same day (scratch `rotf/ratings_sector.py`, `size_gaps.py`, `macro_rotation.py`). Broker rating and
  price-target changes by sector (TickerLake `analyst_ratings`, current members' GICS sectors, 10 sector SPDRs, 2012-26):
  net upgrades and net target raises over 1 / 3 months, raw and net of the sector's past 3-month return, rank IC with next
  month -0.02..+0.02 (|t| < 1), top 3 vs equal weight -0.3..-2.2%/yr. Small vs large with the growth/value machinery
  (French 2x3, small = mean of the three small portfolios): investment gap (small - big) one reading per July t 2.6
  (-1999 t 2.3, 2000- t 1.5, rank corr +0.28), but the monthly rule earns +0.7%/yr over 50/50 (t 1.1; 2000- +0.2);
  profitability gap and value spread nothing since 2000. Macro-conditional rules on French 12 industries (excess over
  the market) and factors, 1977-99 / 2000-26: curve steepening with falling real yields -> financials, industrials, HML;
  flattening -> defensives, RMW; credit widening -> SMB, cyclicals minus defensives: all |t| <= 1.4 and most signs flip
  between halves. Growth x inflation quadrants (nowcaster real-activity factor lagged 2 months, CPI y/y trend), ranking
  industries by their mean in the current quadrant over earlier months only: IC +0.03 in both halves (t 1.5 / 1.6), top 3
  vs equal weight +1.0%/yr (t 1.0) before costs; factors held when their conditional mean is positive -0.35%/yr (t -2.1).
  Per-industry HMMs (scratch `rotf/hmm_sectors.py`; Gaussian HMM K 2/3 on each industry's return over the equal-weight
  group, alone or with log 6-month vol, refit each January on earlier months, forward-filtered probabilities; forecast =
  (p_t A) . state means): French 12 industries K2 rank IC -0.017 (t -1.0) 1965-94, +0.026 (1.5) 1995-2026, +0.034 (1.4)
  2010-26; 49 industries -0.024 (-2.2) / +0.016 (1.9) / +0.013 (1.3); every variant flips sign between 1965-94 and later,
  and none beats plain 12-1 momentum on the same months (+0.049 / +0.053 / +0.034 on 12; +0.076 / +0.040 / +0.037 on 49).
  The states mostly separate calm from volatile spells; their mean returns are small and noisy.
- Bear markets vs corrections, research only (2026-12-23, scratch `bear/episodes.py`, `evaluate.py`, `robust.py`; not a job,
  no page). Episode: ^GSPC (TickerLake) closes 10% below its 252-session high; ends at a new 252-session high. 35 completed
  since 1950: 11 reached -20% (six more stopped at -18.9..-19.9%, so depth and time underwater were checked too), 10 stayed
  below the old peak >= 18 months, 12 came with an NBER recession. 24 signals read at the -10% close with publication lags
  (FRED, Fed excess bond premium, French Banks industry, BIS credit / GDP, nowcaster p_recession). AUC for "became a bear":
  3-year change in private credit / GDP (QUSPAM770A, 9-month lag) 0.75 (permutation p 0.02; 0.74 before 1988, 0.81 after;
  2 / 3 / 5-year windows and 6-12 month lags 0.73-0.80; leaving out any decade 0.70-0.80); fastest third 7 of 11 bears
  (median -22%), slowest third 2 of 12 (-14%); top three 1987, 2007, 2000. Nothing else held: HY 6m change 0.75 but 14
  episodes (p 0.19), 3-yr real run-up 0.66, Fed funds 12m change 0.63 (0.64 / 0.41 by half), EBP 0.60, banks vs market
  0.56-0.59, Baa spreads 0.38-0.57, curve inverted in prior 18 months 0.57. Visible weakness pointed the other way (Sahm
  0.26, p 0.03; unemployment change 0.31, p_recession 0.32, profits falling 0.36): big bears began while the economy looked
  fine. Curve (0.80), SLOOS (0.86), NFCI (0.84), Fed hikes (0.70) did flag which declines came with a recession, and those
  went deeper (median -24% vs -14%, 20 vs 7 months underwater), but 4 bears had no recession (1962, 1966, 1987, 2022) and 5
  recession declines stayed shallow, so none of them tracked depth. 72 tests, so a few p < 0.05 are chance; credit growth
  stands out for being in the literature (Jorda-Schularick-Taylor, Greenwood et al.) and stable. BIS credit / GDP is revised
  and jumps when GDP falls (2010); EBP and NFCI are fit on full samples. Forward EPS history does not exist to test.
  The decline under way (peak 2026-10-06, -10% on 11-20, -11.8% low so far 12-15) read like a correction on every signal
  (credit / GDP -10 pts over 3 years, Fed cutting, no inversion in 18 months, EBP -0.26, Sahm 0.0).
- Possible additions: put/call ratio component, 52-week high/low
  history panel, sector/factor relative-strength analysis page, alerts when a gauge
  crosses a band.

## GitHub
- Public at github.com/AndrewFSee/market-compass. The README is written for visitors: it explains
  cloning the four companion repos next to this one, and embeds `docs/screenshots/*.png`.
- Screenshots were taken from the running hub (real data, dark theme) with headless Chrome via Playwright in a
  throwaway venv, then cropped to the main column. Retake them if a page's layout changes a lot.
- `.env.example` lists the keys; `.env` stays git-ignored. Never commit data/ or keys.
