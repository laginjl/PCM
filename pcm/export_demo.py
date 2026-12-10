"""Write a static, clickable copy of the command view (no server needed).

    python -m pcm.seed_network          # realistic 49-hospital network
    # or: python -m pcm.seed --hospitals 120
    python -m pcm.export_demo out/demo

The folder holds index.html, the view's CSS and JS, and feed.json (the group
CEO's scope). Open it from any static web host to show the product.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from . import api
from . import db as dbm
from .models import Unit, User

HERE = Path(__file__).parent

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PrecisionCare OS demo</title>
<meta name="claude:search" content="A clickable demo of PrecisionCare OS, hospital performance and safety software, showing a made-up hospital network (49 hospitals across India, 49 departments, NABH quality indicators). One big group score sits on top; click to drill into each hospital, its departments and every KPI. Coloured tiles, a dot strip of all hospitals, bullet graphs and a slide-out KPI panel, like an executive dashboard.">
<link rel="icon" type="image/svg+xml" href="brand/favicon.svg"><link rel="stylesheet" href="style.css"><link rel="stylesheet" href="command.css">
</head><body class="cv-page">
<header class="top"><span class="brand"><img src="brand/symbol-white.svg" alt="" width="26" height="26"><span>PrecisionCare<b>OS</b></span> <span class="tag">demo · made-up data</span></span>
<nav><a href="#">Command view</a></nav><div class="who">Viewing as: Group CEO</div></header>
<main><div id="pcm" class="cv" data-feed="feed.json" data-static="1"><div class="cv-loading">Loading scores…</div></div></main>
<footer>Every hospital, number and event here is invented for demonstration. Scoring follows the PCM v2.0 proposal.</footer>
<script src="command.js"></script></body></html>
"""


def export(out: Path, role: str = "ceo") -> None:
    out.mkdir(parents=True, exist_ok=True)
    s = dbm.session()
    try:
        user = s.query(User).filter_by(role=role).order_by(User.id).first()
        data = api.tree(s, user)
    finally:
        s.close()
    (out / "feed.json").write_text(json.dumps(data, separators=(",", ":")))
    for f in ("style.css", "command.css", "command.js"):
        shutil.copy(HERE / "static" / f, out / f)
    shutil.copytree(HERE / "static" / "brand", out / "brand", dirs_exist_ok=True)
    # weekly KPI series, one file per hospital, loaded when a KPI is opened
    (out / "series").mkdir(exist_ok=True)
    s = dbm.session()
    try:
        for h in s.query(Unit).filter(Unit.level == "hospital").all():
            (out / "series" / f"h{h.id}.json").write_text(json.dumps(api.series(s, h), separators=(",", ":")))
    finally:
        s.close()
    (out / "index.html").write_text(PAGE)


if __name__ == "__main__":
    export(Path(sys.argv[1] if len(sys.argv) > 1 else "demo"))
    print("Static demo written.")
