#!/usr/bin/env python3
"""Refresh for the Irish rivers page (run every 15 minutes to hourly).

Reads OPW's latest level and flow at every gauge plus Met Éireann rainfall and warnings,
keeps a rolling 10-day hourly history and writes data.json for the page.
Baselines come from baseline.py (run once).

Usage: python3 refresh.py <site dir>
Stops without writing anything if the history or baseline file can't be read.
"""
import json, sys, os, urllib.request, datetime as dt, zipfile, io, csv, re, html

SITE = sys.argv[1]
URL = 'https://waterlevel.ie/hydro-data/data/internet/layers/10/index.json'
QURL = 'https://waterlevel.ie/hydro-data/data/internet/layers/30/index.json'
UA = {'User-Agent': 'ireland-rivers-now (open data page; CC BY 4.0 attribution to OPW)'}
KEEP_H = 240  # hours of history kept per gauge

def load(name):
    p = os.path.join(SITE, name)
    try:
        return json.load(open(p))
    except Exception as e:
        sys.exit(f'STOP: could not read {name} ({e}); nothing written')

def save(name, obj):
    p = os.path.join(SITE, name)
    with open(p + '.tmp', 'w') as f:
        json.dump(obj, f, separators=(',', ':'))
    json.load(open(p + '.tmp'))
    os.replace(p + '.tmp', p)

base = load('baseline.json')['stations']
H = load('history.json')
hist = H['h']
log = load('daily.json') if os.path.exists(os.path.join(SITE, 'daily.json')) else {}

with urllib.request.urlopen(urllib.request.Request(URL, headers=UA), timeout=60) as r:
    layer = json.load(r)
try:
    with urllib.request.urlopen(urllib.request.Request(QURL, headers=UA), timeout=60) as r:
        flows = {x['station_no']: x for x in json.load(r) if x.get('ts_value') is not None and x.get('timestamp')}
except Exception as e:
    print('flow feed unavailable:', e)
    flows = {}
if len(layer) < 100:
    sys.exit(f'STOP: feed returned only {len(layer)} gauges; nothing written')

now = dt.datetime.now(dt.timezone.utc)
cut = (now - dt.timedelta(hours=KEEP_H)).strftime('%Y-%m-%dT%H:%M')

def band(v, b):
    p = b['p']  # p5 p25 p50 p75 p90 p95 p99
    if v > b['max'][0]: return 6
    if v >= p[6]: return 5
    if v >= p[5]: return 4
    if v >= p[4]: return 3
    if v >= p[3]: return 2
    if v >= p[1]: return 1
    return 0

def rank(v, cdf):
    # share of days on record with a lower daily mean
    lo = sum(1 for c in cdf if c is not None and c < v)
    return min(100, max(0, lo - 0.5 if lo else 0))

def ago(series, hours, t):
    target = (t - dt.timedelta(hours=hours)).strftime('%Y-%m-%dT%H:%M')
    best = None
    for ts, v in series:
        if ts <= target:
            best = v
        else:
            break
    if best is None and series and series[0][0] <= (t - dt.timedelta(hours=hours * 0.8)).strftime('%Y-%m-%dT%H:%M'):
        best = series[0][1]
    return best

out = []
for x in layer:
    no = x['station_no']
    b = base.get(no)
    if not b or x.get('ts_value') is None:
        continue
    ts = x['timestamp'][:16]
    v = round(float(x['ts_value']), 3)
    s = hist.setdefault(no, [])
    if s and s[-1][0][:13] == ts[:13]:
        if s[-1][0] < ts:
            s[-1] = [ts, v]  # one point per hour, always the latest reading
    elif not s or s[-1][0] < ts:
        s.append([ts, v])
    s[:] = [r for r in s if r[0] >= cut]
    t = dt.datetime.fromisoformat(ts + '+00:00')
    age_h = (now - t).total_seconds() / 3600
    rng = (b['p'][5] - b['p'][0]) or 0.01
    v3, v24 = ago(s, 3, t), ago(s, 24, t)
    mon = b['mon'].get(str(now.month))
    out.append({
        'no': no, 'name': b['name'], 'river': b['river'], 'catch': b['catch'],
        'lat': b['lat'], 'lon': b['lon'], 'from': b['from'], 'p': b['p'], 'max': b['max'], 'mon': mon,
        't': ts, 'v': v, 'stale': age_h > 6,
        'band': band(v, b), 'rank': round(rank(v, b['cdf']), 1),
        'd3': None if v3 is None else round(v - v3, 3),
        'd24': None if v24 is None else round(v - v24, 3),
        'r24': None if v24 is None else round((v - v24) / rng * 100),
        'vsMon': round(v - mon[1], 3) if mon else None,
    })
    fq, bq = flows.get(no), b.get('q')
    if fq and bq and (now - dt.datetime.fromisoformat(fq['timestamp'][:16] + '+00:00')).total_seconds() < 6 * 3600:
        q = float(fq['ts_value'])
        qm = bq['mon'].get(str(now.month))
        out[-1]['q'] = {'v': round(q, 2), 'rank': round(rank(q, bq['cdf']), 1), 'x': round(q / qm, 1) if qm else None,
                        'mon': qm, 'max': bq['max'], 'from': bq['from']}

# last 7 days on an hourly grid for the page's charts
grid0 = (now - dt.timedelta(hours=168)).replace(minute=0, second=0, microsecond=0)
spark = {}
for o in out:
    s = hist.get(o['no'], [])
    vals, j = [], 0
    for k in range(169):
        g = (grid0 + dt.timedelta(hours=k)).strftime('%Y-%m-%dT%H:%M')
        g2 = (grid0 + dt.timedelta(hours=k + 1)).strftime('%Y-%m-%dT%H:%M')
        last = None
        while j < len(s) and s[j][0] < g2:
            if s[j][0] >= g:
                last = s[j][1]
            j += 1
        vals.append(last)
    spark[o['no']] = vals

# drop gauges that have vanished from history for over 10 days
hist = {k: v for k, v in hist.items() if v}
live = [o for o in out if not o['stale']]
# daily log: how many gauges reached each band at some point that day (rebuilt for days still in history)
cnt = {k: sum(1 for o in live if o['band'] >= k) for k in (3, 4, 5, 6)}
peaks = {}
for no, s in hist.items():
    b = base.get(no)
    if not b:
        continue
    for ts, v in s:
        d = ts[:10]
        if v is not None and v > peaks.setdefault(d, {}).get(no, -1e9):
            peaks[d][no] = v
today = now.strftime('%Y-%m-%d')
first = min(peaks) if peaks else today
for d, pk in peaks.items():
    if d == first and len(peaks) > 1:
        continue  # first day in the window is usually partial
    bands = [band(v, base[no]) for no, v in pk.items()]
    log[d] = {'n': len(bands), 'high': sum(x >= 3 for x in bands), 'vhigh': sum(x >= 4 for x in bands),
              'exc': sum(x >= 5 for x in bands), 'rec': sum(x >= 6 for x in bands)}
save('history.json', {'updated': now.isoformat(timespec='minutes'), 'h': hist})
save('daily.json', log)
# ---- Met Éireann (CC BY 4.0; warnings must be shown unaltered and kept current) ----
def met_rain():
    stns = {s['no']: s for s in json.load(open(os.path.join(SITE, 'metstations.json')))}
    with urllib.request.urlopen(urllib.request.Request('https://opendata2.met.ie/opendata2/campstn/pluvA.zip', headers=UA), timeout=180) as r:
        z = zipfile.ZipFile(io.BytesIO(r.read()))
    mins = {}
    for nm in z.namelist():
        inner = zipfile.ZipFile(io.BytesIO(z.read(nm)))
        for f in inner.namelist():
            st = str(int(f.split('_')[4]))
            rows = list(csv.reader(io.StringIO(inner.read(f).decode('latin1'))))
            if len(rows) < 5 or 'PluvioAccNRT' not in rows[1]:
                continue
            i = rows[1].index('PluvioAccNRT')
            d = mins.setdefault(st, {})
            for row in rows[4:]:
                try:
                    v = float(row[i])
                except (ValueError, IndexError):
                    continue
                if 0 <= v <= 5:  # mm per minute; negatives and spikes are logger glitches
                    d[row[0]] = v
    out = []
    for st, d in mins.items():
        if st not in stns or not d:
            continue
        last = max(d)
        t = dt.datetime.strptime(last, '%Y-%m-%d %H:%M:%S').replace(tzinfo=dt.timezone.utc)
        if (now - t).total_seconds() > 6 * 3600:
            continue
        c24 = (t - dt.timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
        c3 = (t - dt.timedelta(hours=3)).strftime('%Y-%m-%d %H:%M:%S')
        w24 = [v for k, v in d.items() if k > c24]
        if len(w24) < 1150:  # need about 80% of the day's minutes
            continue
        s = stns[st]
        out.append({'no': st, 'name': s['name'], 'county': s['county'], 'lat': s['lat'], 'lon': s['lon'],
                    't': t.strftime('%Y-%m-%dT%H:%M'), 'mm24': round(sum(w24), 1),
                    'mm3': round(sum(v for k, v in d.items() if k > c3), 1)})
    return out

def met_warnings():
    with urllib.request.urlopen(urllib.request.Request('https://www.met.ie/Open_Data/json/warning_IRELAND.json', headers=UA), timeout=60) as r:
        w = json.load(r)
    out = []
    for x in w:
        exp = dt.datetime.fromisoformat(x['expiry'])
        if exp < now:
            continue
        text = html.unescape(re.sub(r'<[^>]+>', '\n', x.get('description') or ''))
        text = '\n'.join(l.strip() for l in text.split('\n') if l.strip())
        out.append({k: x.get(k) for k in ('type', 'level', 'headline', 'onset', 'expiry', 'updated', 'regions')} | {'text': text})
    return out

extra = {}
for key, fn in (('rain', met_rain), ('warnings', met_warnings)):
    try:
        extra[key] = fn()
    except Exception as e:
        print(f'{key} unavailable: {e}')
        extra[key] = None

save('spark.json', {'start': grid0.strftime('%Y-%m-%dT%H:%M'), 's': spark})
save('data.json', {'updated': now.isoformat(timespec='minutes'), 'month': now.month, 'gauges': out, **extra})
print(f"OK {now:%Y-%m-%d %H:%M} rain={len(extra['rain'] or [])} warnings={len(extra['warnings'] or [])} gauges={len(out)} live={len(live)} high={cnt[3]} vhigh={cnt[4]} exc={cnt[5]} rec={cnt[6]}")
