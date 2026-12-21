#!/usr/bin/env python3
"""Builds the retired site: every old address points to Ireland Now.

- index.html and 404.html redirect to https://irelandnow.org/tiles/rivers-now/, keeping
  any #g-<gauge> link so shared gauge links still open the right gauge.
- Every old RSS feed (all, per gauge, per basin) gets one final item saying where it moved,
  because feed readers don't follow page redirects.

Usage: python3 retire.py out
"""
import datetime as dt
import html
import json
import os
import re
import sys

NEW = "https://irelandnow.org/tiles/rivers-now"
OUT = sys.argv[1]
now = dt.datetime.now(dt.timezone.utc)
stamp = now.strftime("%a, %d %b %Y %H:%M:%S +0000")
slug = lambda x: re.sub(r"[^a-z0-9]+", "-", x.lower()).strip("-")
e = lambda x: html.escape(str(x), quote=True)

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rivers Now has moved</title>
<link rel="canonical" href="{new}/">
<meta name="robots" content="noindex">
<meta http-equiv="refresh" content="0; url={new}/">
<script>location.replace("{new}/" + location.hash);</script>
<style>body{{font:17px/1.6 system-ui,sans-serif;max-width:36em;margin:15vh auto;padding:0 16px;color:#1c1f1d;background:#f7f6f2}}
@media(prefers-color-scheme:dark){{body{{color:#ecebe6;background:#141615}}a{{color:#6ea6ea}}}}</style>
</head><body>
<h1>Rivers Now has moved</h1>
<p>Ireland's rivers now is part of <a href="{new}/">Ireland Now</a>, alongside live wind, trains and air quality for the whole island.</p>
<p>If you follow river alerts in a feed reader, update the address to start with <a href="{new}/feeds/all.xml">{new}/feeds/</a>.</p>
</body></html>
"""


def feed(path, title):
    new_url = f"{NEW}/feeds/{path}"
    item = (f"<item><title>This feed has moved to Ireland Now</title><link>{e(new_url)}</link>"
            f"<guid isPermaLink=\"false\">moved-to-irelandnow-{e(path)}</guid><pubDate>{stamp}</pubDate>"
            f"<description>{e(title)} now lives at {e(new_url)}. Please update the address in your feed reader "
            f"or automation; this old address will not get new alerts.</description></item>")
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{e(title)} (moved)</title>'
           f"<link>{e(NEW)}/</link><description>This feed has moved to {e(new_url)}</description>"
           f"<lastBuildDate>{stamp}</lastBuildDate>{item}</channel></rss>")
    with open(os.path.join(OUT, "feeds", path), "w") as f:
        f.write(xml)


os.makedirs(os.path.join(OUT, "feeds"), exist_ok=True)
for name in ("index.html", "404.html"):
    with open(os.path.join(OUT, name), "w") as f:
        f.write(PAGE.format(new=NEW))

stations = json.load(open("baseline.json"))["stations"]
feed("all.xml", "Irish rivers: gauges running high")
for no, s in stations.items():
    feed(f"g-{no}.xml", f"{s['name']} ({s['river']}) river level alerts")
for c in sorted({s["catch"] for s in stations.values()}):
    feed(f"basin-{slug(c)}.xml", f"{c} basin river level alerts")
print(f"OK redirect pages and {len(os.listdir(os.path.join(OUT, 'feeds')))} moved feeds written to {OUT}")
