#!/usr/bin/env python3
"""Refresh for the Irish rivers page (run every 15 minutes to hourly).

Reads OPW's latest level and flow at every gauge plus Met Éireann rainfall and warnings,
keeps a rolling 10-day hourly history and writes data.json for the page.
Baselines come from baseline.py (run once).

Usage: python3 refresh.py <site dir>
Stops without writing anything if the history or baseline file can't be read.
"""
import json, sys, os, time, urllib.request, datetime as dt, zipfile, io, csv, re, html
import xml.etree.ElementTree as ET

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

def met_forecast():
    """Rain forecast for the next 24 and 48 hours on a ~33 km grid over the gauges.
    Fetched at most hourly (Met Éireann's model runs every few hours); otherwise the
    previous forecast.json is reused."""
    path = os.path.join(SITE, 'forecast.json')
    old = None
    try:
        old = json.load(open(path))
        if (now - dt.datetime.fromisoformat(old['fetched'])).total_seconds() < 55 * 60:
            return old
    except Exception:
        pass
    S = 0.3
    cells = {}
    for no, b in base.items():
        k = f"{round(b['lat'] / S)}_{round(b['lon'] / (S * 1.6))}"
        cells.setdefault(k, (round(round(b['lat'] / S) * S, 3), round(round(b['lon'] / (S * 1.6)) * S * 1.6, 3)))
    out, run, fails = {}, None, 0
    for k, (lat, lon) in sorted(cells.items()):
        url = f'http://openaccess.pf.api.met.ie/metno-wdb2ts/locationforecast?lat={lat};long={lon}'
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                root = ET.parse(r).getroot()
        except Exception:
            fails += 1
            if old and k in old.get('cells', {}):
                out[k] = old['cells'][k]
            continue
        m = root.find('meta/model')
        run = run or (m.get('termin') if m is not None else None)
        r24 = r48 = 0.0
        for t in root.iter('time'):
            pr = t.find('location/precipitation')
            if pr is None:
                continue
            f = dt.datetime.fromisoformat(t.get('from').replace('Z', '+00:00'))
            e = dt.datetime.fromisoformat(t.get('to').replace('Z', '+00:00'))
            if (e - f).total_seconds() != 3600 or e <= now:
                continue  # hourly steps only, so nothing is counted twice
            h = (e - now).total_seconds() / 3600
            v = float(pr.get('value') or 0)
            if h <= 24: r24 += v
            if h <= 48: r48 += v
        out[k] = [lat, lon, round(r24, 1), round(r48, 1)]
        time.sleep(0.3)
    if fails > len(cells) / 2:
        raise RuntimeError(f'{fails} of {len(cells)} forecast requests failed')
    fc = {'fetched': now.isoformat(timespec='minutes'), 'run': run, 'cells': out}
    save('forecast.json', fc)
    return fc

extra = {}
for key, fn in (('rain', met_rain), ('warnings', met_warnings)):
    try:
        extra[key] = fn()
    except Exception as e:
        print(f'{key} unavailable: {e}')
        extra[key] = None

try:
    fc = met_forecast()
    for o in out:
        b = base[o['no']]
        c = fc['cells'].get(f"{round(b['lat'] / 0.3)}_{round(b['lon'] / 0.48)}")
        if c:
            o['f24'], o['f48'] = c[2], c[3]
    extra['forecast'] = {'run': fc.get('run'), 'fetched': fc['fetched'], 'cells': list(fc['cells'].values())}
except Exception as e:
    print(f'forecast unavailable: {e}')
    extra['forecast'] = None

# ---- alerts: a feed item when a gauge rises into High or beyond, and when it's back to normal ----
BANDN = ['Low', 'Normal', 'Above normal', 'High', 'Very high', 'Exceptional', 'Record level']
SITE_URL = os.environ.get('SITE_URL', '').rstrip('/')
try:
    A = json.load(open(os.path.join(SITE, 'alerts.json')))
except Exception:
    A = {'ep': {}, 'items': []}  # first run: no history, so no items until levels change
first = not A['ep'] and not A['items']
for o in live:
    no, bd = o['no'], o['band']
    ep = A['ep'].get(no)  # peak band of the gauge's current high-water episode, or None
    item = None
    if first:
        if bd >= 3:
            A['ep'][no] = bd
        continue
    if bd >= 3 and (ep is None or bd > ep):
        A['ep'][no] = bd
        what = f"{o['name']} ({o['river']}) is now {BANDN[bd].lower()}"
        why = ('above its highest recorded level' if bd == 6 else
               f"higher than its peak on {int(o['rank'])}% of days since {o['from']}")
        rise = '' if o['d24'] is None else f", {'up' if o['d24'] >= 0 else 'down'} {abs(o['d24']):.2f} m in 24 hours"
        item = {'title': what, 'text': f"{what}: {why}. Level {o['v']:.2f} m{rise}."}
    elif ep is not None and bd <= 1:
        del A['ep'][no]
        what = f"{o['name']} ({o['river']}) is back to normal"
        item = {'title': what, 'text': f"{what} after peaking at {BANDN[ep].lower()}."}
    if item:
        item.update({'id': f"{no}-{o['t']}-{bd}", 'no': no, 'catch': o['catch'], 't': o['t'], 'band': bd})
        A['items'].insert(0, item)
keep = (now - dt.timedelta(days=30)).strftime('%Y-%m-%dT%H:%M')
A['items'] = [i for i in A['items'] if i['t'] >= keep][:500]
save('alerts.json', A)

def slug(x):
    return re.sub(r'[^a-z0-9]+', '-', x.lower()).strip('-')

def rss(path, title, desc, items):
    def e(x):
        return html.escape(str(x), quote=True)
    rows = ''.join(
        f"<item><title>{e(i['title'])}</title><link>{e(SITE_URL + '/#g-' + i['no'])}</link>"
        f"<guid isPermaLink=\"false\">{e(i['id'])}</guid>"
        f"<pubDate>{dt.datetime.fromisoformat(i['t'] + '+00:00').strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate>"
        f"<description>{e(i['text'])}</description></item>" for i in items[:50])
    x = (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{e(title)}</title>'
         f'<link>{e(SITE_URL + "/")}</link><description>{e(desc)}</description>'
         f'<lastBuildDate>{now.strftime("%a, %d %b %Y %H:%M:%S +0000")}</lastBuildDate>{rows}</channel></rss>')
    fp = os.path.join(SITE, 'feeds', path)
    with open(fp + '.tmp', 'w') as f:
        f.write(x)
    os.replace(fp + '.tmp', fp)

os.makedirs(os.path.join(SITE, 'feeds'), exist_ok=True)
SRC = 'Ireland\'s rivers now. River levels from OPW waterlevel.ie (CC BY 4.0). Not a flood warning service.'
rss('all.xml', 'Irish rivers: gauges running high', 'Every OPW gauge that rises into high or beyond, and when it is back to normal. ' + SRC, A['items'])
basins = {}
for o in out:
    basins.setdefault(o['catch'], []).append(o['no'])
    rss(f"g-{o['no']}.xml", f"{o['name']} ({o['river']}) river level alerts",
        f"Alerts when {o['name']} rises into high or beyond. " + SRC, [i for i in A['items'] if i['no'] == o['no']])
for c in basins:
    rss(f"basin-{slug(c)}.xml", f"{c} basin river level alerts", f"Alerts for gauges in the {c} basin. " + SRC,
        [i for i in A['items'] if i['catch'] == c])
extra['feeds'] = {'base': SITE_URL, 'basins': {c: slug(c) for c in sorted(basins)},
                  'latest': A['items'][:20]}

save('spark.json', {'start': grid0.strftime('%Y-%m-%dT%H:%M'), 's': spark})
save('data.json', {'updated': now.isoformat(timespec='minutes'), 'month': now.month, 'gauges': out, **extra})
print(f"OK {now:%Y-%m-%d %H:%M} forecast={len((extra.get('forecast') or {}).get('cells', []))} rain={len(extra['rain'] or [])} warnings={len(extra['warnings'] or [])} gauges={len(out)} live={len(live)} high={cnt[3]} vhigh={cnt[4]} exc={cnt[5]} rec={cnt[6]}")
