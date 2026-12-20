#!/usr/bin/env python3
"""One-off: build per-gauge baselines from the OPW Hydro-Data archive.

For every live water-level gauge (station no <= 41000, per OPW republication terms),
download its full daily-mean record once and compute where today's level sits.
Also seeds 7 days of 15-minute history so 'rising fastest' works from the first run.

Usage: python3 baseline.py <out dir>
"""
import json, sys, time, os, urllib.request, datetime as dt, re, statistics

B = 'https://waterlevel.ie/hydro-data/data/internet'
UA = {'User-Agent': 'ireland-rivers-now (open data page; CC BY 4.0 attribution to OPW)'}
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)

def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r)
        except Exception as e:
            if i == tries - 1:
                print('  fail', url, e, flush=True)
                return None
            time.sleep(3)

def series(rec, name, cutoff='1900'):
    """Pick one daily series (mean, max or min) by name; the file's order varies by gauge."""
    for x in rec or []:
        if x.get('ts_shortname') == name and x.get('data'):
            return [(d[0][:10], d[1]) for d in x['data']
                    if d[1] is not None and d[0][:10] >= cutoff and (len(d) < 3 or d[2] is None or 0 <= d[2] < 255)]
    return []

def pct(sorted_vals, p):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * p
    f = int(k); c = min(f + 1, len(sorted_vals) - 1)
    return round(sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f), 3)

SKIP = re.compile(r'\bESTY\b|ESTUARY|HARBOUR|TIDAL|\bSEA\b|CANAL|\bDOCK|\bQUAY\b', re.I)

layer = get(B + '/layers/10/index.json')
meta = {s['station_no']: s for s in get(B + '/stations/stations.json')}
now = dt.datetime.now(dt.timezone.utc)
stations, hist = {}, {}
live = [x for x in layer if int(x['station_no']) <= 41000
        and (now - dt.datetime.fromisoformat(x['timestamp'].replace('Z', '+00:00'))).days < 3]
print(len(live), 'live gauges', flush=True)

for i, x in enumerate(sorted(live, key=lambda r: r['station_no'])):
    no = x['station_no']
    m = meta.get(no, {})
    river = re.sub(r'\s+', ' ', (x.get('WTO_OBJECT') or '').strip()).title()
    name = x['station_name'].strip()
    if SKIP.search(river) or SKIP.search(name):
        continue
    site = m.get('site_no') or '0'
    rec = get(f'{B}/stations/{site}/{no}/S/year.json')
    time.sleep(0.4)
    wk = get(f'{B}/stations/{site}/{no}/S/week.json')
    time.sleep(0.4)
    dfrom = m.get('station_gauge_datum_from')
    cutoff = dt.datetime.fromtimestamp(int(dfrom) / 1000, dt.timezone.utc).strftime('%Y-%m-%d') if dfrom else '1900'
    rows = series(rec, 'WEB.Day.Mean', cutoff)
    peaks = series(rec, 'WEB.Day.Max', cutoff)
    if len(rows) < 3 * 365:
        continue
    vals = sorted(v for _, v in rows)
    # live readings are compared with each day's PEAK, like for like; daily averages give the monthly normal
    pk = sorted(v for _, v in peaks) if len(peaks) >= 3 * 365 else vals
    months = {}
    for d, v in rows:
        months.setdefault(int(d[5:7]), []).append(v)
    mon = {}
    for k, vs in months.items():
        vs.sort()
        mon[k] = [pct(vs, .1), pct(vs, .5), pct(vs, .9)]
    top = max(peaks or rows, key=lambda r: r[1])
    stations[no] = {
        'name': name, 'river': river, 'catch': (x.get('catchment_name') or '').strip().title(),
        'lat': round(x['station_latitude'], 5), 'lon': round(x['station_longitude'], 5),
        'site': site, 'from': rows[0][0][:4], 'n': len(rows),
        'p': [pct(pk, q) for q in (.05, .25, .5, .75, .9, .95, .99)],
        'pm': [pct(vals, q) for q in (.05, .95)],  # daily-average range, used for the tidal check
        'max': [round(top[1], 3), top[0]], 'min': round(vals[0], 3), 'mon': mon,
        # sorted sample of the distribution (101 points) so the page can place today's level
        'cdf': [pct(pk, q / 100) for q in range(101)],
        'basis': 'peaks' if pk is not vals else 'means',
    }
    if wk and wk[0].get('data'):
        hist[no] = [[d[0][:16], d[1]] for d in wk[0]['data'][::4] if d[1] is not None]  # hourly
        # tidal gauges swing far more within a day than their daily averages ever do: leave them out
        days = {}
        for t, v in hist[no]:
            days.setdefault(t[:10], []).append(v)
        r = [max(v) - min(v) for v in days.values() if len(v) >= 18]
        p = stations[no]['pm']
        if r and statistics.median(r) / ((p[1] - p[0]) or .01) > 1.4:
            del stations[no]; hist.pop(no)
    if i % 25 == 0:
        print(i, no, name, len(rows), flush=True)

# river flow (m3/s) where OPW publishes it: normal range from daily means, record from daily peaks
flows = get(B + '/layers/30/index.json') or []
for x in flows:
    no = x['station_no']
    if no not in stations or int(no) > 41000:
        continue
    rec = get(f"{B}/stations/{stations[no]['site']}/{no}/Q/year.json")
    time.sleep(0.4)
    rows = series(rec, 'WEB.Day.Mean')
    peaks = series(rec, 'WEB.Day.Max')
    if len(rows) < 3 * 365:
        continue
    vals = sorted(v for _, v in rows)
    mon = {}
    for d, v in rows:
        mon.setdefault(int(d[5:7]), []).append(v)
    top = max(peaks or rows, key=lambda r: r[1])
    stations[no]['q'] = {'p': [pct(vals, q) for q in (.05, .25, .5, .75, .9, .95, .99)],
                         'mon': {k: pct(sorted(v), .5) for k, v in mon.items()},
                         'max': [round(top[1], 2), top[0]], 'from': rows[0][0][:4],
                         'cdf': [pct(vals, q / 100) for q in range(101)]}
print(sum('q' in v for v in stations.values()), 'gauges with flow', flush=True)

json.dump({'built': now.isoformat(timespec='minutes'), 'stations': stations},
          open(os.path.join(OUT, 'baseline.json'), 'w'), separators=(',', ':'))
if not os.path.exists(os.path.join(OUT, 'history.json')):  # never overwrite accumulated history
    json.dump({'updated': now.isoformat(timespec='minutes'), 'h': hist},
              open(os.path.join(OUT, 'history.json'), 'w'), separators=(',', ':'))
print('done', len(stations), 'stations with baselines', flush=True)
