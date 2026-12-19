# Ireland's rivers now

Every OPW river gauge in the Republic of Ireland, compared with its own history, with river flow, Met Éireann rainfall and weather warnings. Refreshed every 15 minutes by GitHub Actions and served free on GitHub Pages.

## What's in here

| Path | What it is |
|---|---|
| `site/index.html` | The page (no build step) |
| `site/island.json` | Outline of the island for the map (Natural Earth, public domain) |
| `site/metstations.json` | Met Éireann rain gauge locations |
| `data/baseline.json` | Each gauge's history: percentiles, monthly ranges, records, flow. Built once by `scripts/baseline.py` |
| `data/daily.json` | Storm log: gauges reaching high, very high, exceptional or record each day. Committed by the workflow |
| `data/history-seed.json` | Starting 7-day history, used only on the very first run |
| `scripts/refresh.py` | The refresh (Python standard library only) |
| `scripts/baseline.py` | Rebuilds `data/baseline.json` from the OPW archive (rarely needed) |
| `.github/workflows/refresh.yml` | Runs the refresh and deploys the site |

## How it works

1. Every 15 minutes the workflow copies `site/` and `data/` into a working folder.
2. It downloads the rolling 10-day history (`history.json`) from the live site itself. That keeps a 2 MB file that changes every run out of the git history.
3. `refresh.py` reads OPW's latest level and flow files, Met Éireann's rain gauges and warnings, and writes `data.json`, `spark.json`, `daily.json` and `history.json`.
4. The storm log is committed back to `data/daily.json`, and the working folder is deployed to Pages.

Safety: if the history can't be read, or OPW returns fewer than 100 gauges, the run stops and the live site is left as it was. The site is only deployed after a successful refresh.

## Setup

See the steps in the conversation, or in short: create a public repo, upload these files, set Pages source to "GitHub Actions", then run the workflow once by hand with "First run" ticked.

## Running locally

```
mkdir out && cp site/* data/baseline.json data/daily.json out/ && cp data/history-seed.json out/history.json
python3 scripts/refresh.py out
cd out && python3 -m http.server 8000
```

## Rebuilding the baselines

Only needed every year or so, or if OPW adds gauges. It downloads each gauge's full daily record (about 500 files) politely, so it takes about 30 minutes.

```
python3 scripts/baseline.py data
```

## Data and terms

- **OPW** water levels and flow: [waterlevel.ie](https://waterlevel.ie) and Hydro-Data, CC BY 4.0. Only gauges numbered 00001 to 41000 are used, per OPW's republication terms. OPW asks automated users, as a courtesy, to email waterlevel@opw.ie with the intended use and site URL. Bulk downloads should be no more often than every 15 minutes.
- **Met Éireann** rainfall (CC BY 4.0) and warnings (Met Éireann open data licence: warnings must be shown unaltered and kept up to date).
- Tidal, estuary and canal gauges are excluded. Data is provisional. This is not a flood warning service.

## Caveats

- "Normal" and percentages use daily average levels; records use each day's peak.
- Northern Ireland's DfI Rivers gauges have no open feed, so NI is blank.
- GitHub may pause scheduled workflows in a repository with no activity for 60 days. The daily storm log commits should keep it active.
