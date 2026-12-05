"""The one place to register projects with the hub.

PAGES  - what appears in the sidebar, grouped by section. "path" is a page script,
         relative to this folder or absolute (e.g. an existing project's app file).
LINKS  - dashboards you'd rather keep running on their own; shown as sidebar links. With an
         "app" entry ({"cmd", "cwd"}), clicking the link starts it on the link's port if it's
         down (views/launch.py), and `python start_apps.py` starts them all.
JOBS   - data refresh run by `python run_jobs.py`. Either
           "module.path:function"  - imported and called in the hub's own Python as
                                     fn(demo=bool, log=callable), or
           {"cmd": [python, script, ...], "cwd": folder}
                                   - another project's publish script, run with that
                                     project's own venv. It gets HUB_DATA_DIR and the hub
                                     folder on PYTHONPATH (so `from core import store`
                                     works), plus `--demo` when the hub runs with --demo.
"""

import json
import os
from pathlib import Path

# my other projects sit next to this one, unless HUB_PROJECTS_DIR says otherwise
PROJECTS = Path(os.environ.get("HUB_PROJECTS_DIR") or Path(__file__).resolve().parent.parent)


def project(name: str) -> Path:
    """A project's folder: PROJECTS/<name>, or PROJECTS/<name>/<name> when it was cloned
    into a folder of the same name. A repo whose package shares its name (augury/augury/)
    has its .git in the outer folder, so that one is the project."""
    outer = PROJECTS / name
    nested = outer / name
    return nested if nested.is_dir() and not (outer / ".git").exists() else outer


def venv_python(project: Path) -> str:
    """The project's own venv interpreter (Windows or macOS/Linux layout)."""
    if os.name == "nt":
        return str(project / ".venv" / "Scripts" / "python.exe")
    return str(project / ".venv" / "bin" / "python")


def streamlit_app(project: Path, script: str, port: int) -> dict:
    """Launch spec for a project's own Streamlit app, run with that project's venv."""
    return {"cmd": [venv_python(project), "-m", "streamlit", "run", script, "--server.port", str(port),
                    "--server.headless", "true"], "cwd": str(project)}


CREDIT = project("credit-spread-analyzer")
MACRO = project("macro-regime-nowcaster")
VOL = project("stochastic-vol-surface")
TAILRISK = project("tail-risk-scenario-engine")
TICKERLAKE = project("TickerLake")
AUGURY = project("augury")
SENTIQ = project("SentIQ")

PAGES = {
    "Hub": [
        {"path": "views/home.py", "title": "Home", "icon": ":material/home:", "default": True},
    ],
    "Markets": [
        {"path": "modules/market/page.py", "title": "Market Environment", "icon": ":material/monitoring:"},
        {"path": "modules/credit/page.py", "title": "Credit", "icon": ":material/account_balance:"},
        {"path": "modules/macro/page.py", "title": "Macro Regime", "icon": ":material/public:"},
        {"path": "modules/vol/page.py", "title": "Volatility", "icon": ":material/ssid_chart:"},
        {"path": "modules/augury/page.py", "title": "Risk Forecasts", "icon": ":material/query_stats:"},
        {"path": "modules/events/page.py", "title": "Events & Odds", "icon": ":material/event:"},
        {"path": "modules/style/page.py", "title": "Value & Growth", "icon": ":material/scatter_plot:"},
        {"path": "modules/buybacks/page.py", "title": "Buybacks", "icon": ":material/currency_exchange:"},
        {"path": "modules/sentiq/page.py", "title": "Filings & Calls", "icon": ":material/article:"},
    ],
    "Research": [
        {"path": "modules/analogs/page.py", "title": "Look-alikes", "icon": ":material/history:"},
        {"path": "modules/growth_value/page.py", "title": "Growth vs Value", "icon": ":material/swap_horiz:"},
        {"path": "modules/analyst/page.py", "title": "Analyst", "icon": ":material/psychology:"},
    ],
    "Portfolio": [
        {"path": "modules/risk/page.py", "title": "Stock & Portfolio Risk", "icon": ":material/balance:"},
        {"path": "modules/tailrisk/page.py", "title": "Tail Risk", "icon": ":material/warning:"},
    ],
    # Example - add your existing Streamlit projects like this:
    # "Credit": [
    #     {"path": "/Users/you/projects/credit_spreads/app.py", "title": "Credit Spreads",
    #      "icon": ":material/trending_up:"},
    # ],
}

LINKS = [
    # each project's full app; its sidebar link starts it if it isn't running
    {"title": "Credit Spread Analyzer (full)", "url": "http://localhost:8502",
     "app": streamlit_app(CREDIT, "src/dashboard/app.py", 8502)},
    {"title": "Macro Regime Nowcaster (full)", "url": "http://localhost:8503",
     "app": streamlit_app(MACRO, "src/dashboard/app.py", 8503)},
    {"title": "Vol Surface (full)", "url": "http://localhost:8504",
     "app": streamlit_app(VOL, "src/dashboard/app.py", 8504)},
    {"title": "Tail Risk Engine (full)", "url": "http://localhost:8505",
     "app": streamlit_app(TAILRISK, "app/streamlit_app.py", 8505)},
    {"title": "Augury Risk Monitor (full)", "url": "http://localhost:8506",
     "app": streamlit_app(AUGURY, "dashboard/app.py", 8506)},
]

JOBS = {
    # credit runs first so the market gauges pick up its spliced HY spread history
    "credit": {"cmd": [venv_python(CREDIT), "scripts/publish_to_hub.py"], "cwd": str(CREDIT)},
    # NYSE-wide breadth from TickerLake's listed-stock bars; before market so the page and gauges can use it
    "breadth": {"cmd": [venv_python(TICKERLAKE), "scripts/publish_breadth_to_hub.py"], "cwd": str(TICKERLAKE)},
    "market": "modules.market.job:run",
    "analogs": "modules.analogs.job:run",  # reads market + credit output, so after both
    # betas, volatility, tails, factor loadings from the market job's price panels (+ saved holdings it lacks)
    "risk": "modules.risk.job:run",
    "macro": {"cmd": [venv_python(MACRO), "scripts/publish_to_hub.py"], "cwd": str(MACRO), "timeout": 1800},
    "vol": {"cmd": [venv_python(VOL), "scripts/publish_to_hub.py"], "cwd": str(VOL)},
    "tailrisk": {"cmd": [venv_python(TAILRISK), "scripts/publish_to_hub.py"],
                 "cwd": str(TAILRISK)},
    # 1/5/21-day forecast distributions + daily VaR track record; first run builds the record (~6 min)
    "augury": {"cmd": [venv_python(AUGURY), "scripts/publish_to_hub.py"], "cwd": str(AUGURY), "timeout": 1800},
    # sector EPS revisions and analyst actions from the lake (TickerLake's daily analyst stage fetches)
    "revisions": {"cmd": [venv_python(TICKERLAKE), "scripts/publish_to_hub.py"], "cwd": str(TICKERLAKE)},
    # release calendar + Kalshi/Polymarket odds collected by TickerLake's econ_calendar / prediction_markets stages
    "events": {"cmd": [venv_python(TICKERLAKE), "scripts/publish_events_to_hub.py"], "cwd": str(TICKERLAKE)},
    # value / growth scores of S&P 500 members from SEC filings in the lake, plus their backtest (~3 min)
    "style": {"cmd": [venv_python(TICKERLAKE), "scripts/publish_style_to_hub.py"], "cwd": str(TICKERLAKE)},
    # growth vs value timing: Ken French's portfolios (download) + the style job's SEC-based gaps, so after "style"
    "growth_value": "modules.growth_value.job:run",
    # repurchases from SEC filings + estimated blackout windows (release dates: TickerLake backfill_earnings_releases.py)
    "buybacks": {"cmd": [venv_python(TICKERLAKE), "scripts/publish_buybacks_to_hub.py"], "cwd": str(TICKERLAKE)},
    # buyback announcements: SentIQ finds candidate 8-K passages in what it already collected (no SEC calls),
    # then Claude classifies each new filing once (modules/buybacks/news.py; ~$0.01 a filing)
    "buyback_news": {"cmd": [venv_python(SENTIQ), "scripts/publish_buyback_candidates_to_hub.py"], "cwd": str(SENTIQ)},
    "buyback_news_classify": "modules.buybacks.news:run",
    # scored 8-Ks / earnings calls, collector health, research status: read from SentIQ's store (no SEC or
    # model calls; ~1.5 min). No returns are published (SentIQ's holdout stays unseen until its looks)
    "sentiq": {"cmd": [venv_python(SENTIQ), "scripts/publish_news_to_hub.py"], "cwd": str(SENTIQ), "timeout": 1800},
    "analyst": "modules.analyst.job:run",  # last: reads everything the others published
}


def local_jobs(path: Path | None = None) -> dict:
    """Private jobs kept out of the repo: <data dir>/local_jobs.json (git-ignored), same shape as JOBS.
    They run after the registered ones."""
    path = path or Path(os.environ.get("HUB_DATA_DIR") or Path(__file__).resolve().parent / "data") / "local_jobs.json"
    if not path.exists():
        return {}
    return {name: job for name, job in json.loads(path.read_text(encoding="utf-8")).items() if name not in JOBS}


JOBS.update(local_jobs())
