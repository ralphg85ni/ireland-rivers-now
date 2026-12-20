#!/usr/bin/env python3
"""One-off: national flood-day history from OPW daily peaks.

For every day since 1990, counts how many gauges peaked in their own top 10%, 5% and 1%
(using each gauge's thresholds in baseline.json, which are built from daily peaks), and how
many gauges reported that day. The share of reporting gauges that were high is the
"flood-day score", which lets the page rank today against every day on record.

Usage: python3 floodhistory.py <baseline.json> <out floodhistory.json>
"""
import json, sys, time, urllib.request, datetime as dt

B = 'https://waterlevel.ie/hydro-data/data/internet'
UA = {'User-Agent': 'ireland-rivers-now (open data page; CC BY 4.0 attribution to OPW)'}
START = '1990-01-01'
base = json.load(open(sys.argv[1]))['stations']
meta = {}

def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return json.load(r)
        except Exception as e:
            if i == 2:
                print('  fail', url, e, flush=True)
            time.sleep(3)

for s in get(B + '/stations/stations.json'):
    meta[s['station_no']] = s

days = {}  # date -> [reporting, top10, top5, top1]
for i, (no, b) in enumerate(sorted(base.items())):
    rec = get(f"{B}/stations/{b['site']}/{no}/S/year.json")
    time.sleep(0.4)
    m = meta.get(no, {})
    dfrom = m.get('station_gauge_datum_from')
    cutoff = dt.datetime.fromtimestamp(int(dfrom) / 1000, dt.timezone.utc).strftime('%Y-%m-%d') if dfrom else '1900'
    cutoff = max(cutoff, START)
    series = next((x['data'] for x in rec or [] if x.get('ts_shortname') == 'WEB.Day.Max'), [])
    p = b['p']
    for d in series:
        if d[1] is None or d[0][:10] < cutoff or (len(d) > 2 and d[2] is not None and not 0 <= d[2] < 255):
            continue
        r = days.setdefault(d[0][:10], [0, 0, 0, 0])
        r[0] += 1
        r[1] += d[1] >= p[4]
        r[2] += d[1] >= p[5]
        r[3] += d[1] >= p[6]
    if i % 25 == 0:
        print(i, no, b['name'], len(series), flush=True)

keys = sorted(days)
json.dump({'built': dt.datetime.now(dt.timezone.utc).isoformat(timespec='minutes'),
           'fields': ['reporting', 'top10', 'top5', 'top1'], 'start': keys[0],
           'days': {k: days[k] for k in keys}},
          open(sys.argv[2], 'w'), separators=(',', ':'))
print('done', len(keys), 'days', keys[0], keys[-1], flush=True)
