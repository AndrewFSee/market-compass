"""Hub entry point:  streamlit run app.py"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


HUB_PREFIXES = ("core", "modules", "registry")


def _hub_modules(prefixes=HUB_PREFIXES):
    """(name, module, source mtime) of the hub's own loaded modules."""
    for name, mod in list(sys.modules.items()):
        path = getattr(mod, "__file__", None)
        if not path or name.split(".")[0] not in prefixes or not path.startswith(str(ROOT)):
            continue
        try:
            yield name, mod, os.path.getmtime(path)
        except OSError:
            continue


def stamp_loaded_modules() -> None:
    """Record the source mtime of modules imported during this run, right after the run.

    Stamping only at the next run's check (as before) took the *edited* file's mtime as the
    baseline when a module was imported in one run and edited before the next, so that edit
    was never picked up (AttributeError on a new config constant until a server restart)."""
    for _, mod, mtime in _hub_modules():
        mod.__dict__.setdefault("__hub_mtime__", mtime)


def forget_changed_modules(prefixes=HUB_PREFIXES) -> list[str]:
    """Drop the hub's own modules whose source changed since they were imported.

    Streamlit re-reads page scripts on every run but keeps imported modules, so editing
    e.g. modules/credit/config.py while the server runs leaves pages on the old config
    (AttributeError on anything new). Dropped modules are imported fresh by the pages."""
    dropped = []
    for name, mod, mtime in _hub_modules(prefixes):
        loaded = mod.__dict__.setdefault("__hub_mtime__", mtime)
        if mtime > loaded:
            del sys.modules[name]
            # `from core import apps` takes the package attribute if it's there, so drop that too
            parent, _, child = name.rpartition(".")
            if parent in sys.modules and getattr(sys.modules[parent], child, None) is mod:
                delattr(sys.modules[parent], child)
            dropped.append(name)
    return dropped


forget_changed_modules()
from core import apps, env, faults, store  # noqa: E402
from registry import LINKS, PAGES  # noqa: E402

stamp_loaded_modules()

# a native crash (access violation, as on 2026-12-10) leaves no Python error: log its stacks
faults.enable(store.data_dir() / "logs" / "apps" / "hub_faults.log")

env.load()  # .env secrets (FRED_API_KEY, ANTHROPIC_API_KEY) for pages that need them

st.set_page_config(page_title="Dashboard Hub", page_icon=":material/dashboard:", layout="wide")

nav = {}
for section, pages in PAGES.items():
    entries = []
    for p in pages:
        path = Path(p["path"])
        if not path.is_absolute():
            path = ROOT / path
        if not path.exists():
            st.sidebar.warning(f"Page not found: {p['path']}")
            continue
        if str(path.parent) not in sys.path:  # lets another project's page import its own modules
            sys.path.append(str(path.parent))
        # every page gets a readable, unique URL (many projects name their script app.py)
        slug = p.get("url_path") or re.sub(r"[^a-z0-9]+", "-", p["title"].lower()).strip("-")
        default = p.get("default", False)
        entries.append(st.Page(str(path), title=p["title"], icon=p.get("icon"), default=default,
                               url_path=None if default else slug))
    if entries:
        nav[section] = entries
# not in the menu: the "Other dashboards" links go through it to start their app if it's down
nav.setdefault("Hub", []).append(st.Page(str(ROOT / "views" / "launch.py"), title="Launching",
                                         url_path="launch", visibility="hidden"))

page = st.navigation(nav)

if LINKS:
    with st.sidebar:
        st.caption("Other dashboards")
        for link in LINKS:
            if link.get("app"):
                up = apps.is_up(apps.port_of(link["url"]), timeout=0.05)  # icon only; runs every rerun
                st.link_button(link["title"], apps.launch_url(link["url"]), type="tertiary",
                               icon=":material/open_in_new:" if up else ":material/play_arrow:",
                               help="Running: opens it" if up else "Not running: starts it, then opens it")
            else:
                st.markdown(f"[{link['title']}]({link['url']})")

try:
    page.run()
finally:  # also after st.stop() / st.rerun() / an exception inside the page
    stamp_loaded_modules()
