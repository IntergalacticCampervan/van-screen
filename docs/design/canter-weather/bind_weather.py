"""Prepare the fixed 800 x 480 weather template from a normalised snapshot."""
from math import isfinite
from copy import deepcopy

ICONS = {'sun','rain','cloud','broken','fog','snow','clear-night','none'}
DASH = '—'

def valid(n):
    return type(n) in (int,float) and isfinite(n)

def number(n,unit):
    return (f'{round(n)}'+unit).replace('-', '−') if valid(n) else DASH

def clean(value,cap):
    return value if isinstance(value,str) and 0 < len(value) <= cap else DASH

def icon(value):
    return value if value in ICONS else 'none'

def prepare(snapshot):
    s = deepcopy(snapshot)
    w = s['weather']
    w['mock_opacity'] = int(bool(s['mock_text']))
    w['place_text'] = clean(w.get('place_text'),16)
    w['condition_text'] = clean(w.get('condition_text'),16)
    w['icon'] = icon(w.get('icon'))
    w['temp_text'] = number(w.get('temp_c'),'°')
    w['temp_size'] = 64 if len(w['temp_text']) <= 3 else 49
    w['dew_text'] = number(w.get('dew_c'),'°C')
    w['visibility_text'] = clean(w.get('visibility_text'),9)
    w['base_text'] = clean(w.get('base_text'),9)
    w['pressure_text'] = number(w.get('mslp_hpa'),' hPa')
    for name in ['sunrise_text','sunset_text']:
        w[name] = clean(w.get(name),5)
    wind, speed, gust = (w.get(key) for key in ('from_deg','speed_kt','gust_kt'))
    speed = speed if valid(speed) and 0 <= speed < 999 else None
    w['speed_text'] = number(speed,' kt')
    w['wind_size'] = 39 if len(w['speed_text'])<=5 else 33
    w['gust_text'] = 'GUST '+(number(gust,' kt') if valid(gust) and 0 <= gust < 999 else DASH)
    direction = valid(wind) and 0 <= wind <= 360 and speed != 0 and not w.get('variable')
    w['wind_opacity'] = int(direction)
    w['wind_deg'] = round(wind) % 360 if direction else 0
    if direction:
        d = w['wind_deg']
        compass = ('N','NE','E','SE','S','SW','W','NW')[int((d+22.5)//45)%8]
        w['from_text'] = f'{compass} {d:03}°'
    else:
        w['from_text'] = 'CALM' if speed == 0 else 'VARIABLE' if w.get('variable') else DASH
    hours = [w.setdefault('hour_'+str(i),{}) for i in range(1,7)]
    temps = [h.get('temp_c') for h in hours if valid(h.get('temp_c'))]
    top = max(temps or [0])
    span = max(4,top-min(temps or [0]))
    path, joined = [],False
    for i,h in enumerate(hours):
        temp, rain = h.get('temp_c'), h.get('rain_pct')
        h['time_text'] = clean(h.get('time_text'),5)
        h['temp_text'] = number(temp,'°')
        y = 230+round(27*(top-temp)/span) if valid(temp) else 244
        h.update(dot_y=y,dot_r=5 if valid(temp) else 0,label_y=y-10)
        if valid(temp):
            path.append(('L' if joined else 'M')+f'{164+i*113} {y}')
        joined = valid(temp)
        known = valid(rain) and 0 <= rain <= 100
        height = max(2,round(.43*rain)) if known and round(rain)>0 else 0
        h.update(rain_y=332-height,rain_height=height,rain_label_y=325-height,
                 rain_text=number(rain,'%') if known else DASH)
    w['trend_path'] = ' '.join(path) or 'M0 0'
    for i in range(1,4):
        day = w.setdefault('day_'+str(i),{})
        day['icon'] = icon(day.get('icon'))
        day['name_text'] = clean(day.get('name_text'),3)
        day['range_text'] = clean(day.get('range_text'),11)
    status = w.get('status_text') or ''
    w['status_opacity'] = int(bool(status))
    w['status_text'] = 'WEATHER   '+clean(status,26)+('   MOCK DATA' if s['mock_text'] else '') if status else ''
    if status or w.get('projection_issue'):
        w['soc_at_sunrise_text'] = DASH
        w['full_by_text'] = 'Weather stale' if status.startswith('STALE') else clean(w.get('projection_issue') or 'No forecast',18)
    else:
        w['soc_at_sunrise_text'] = clean(w.get('soc_at_sunrise_text'),9)
        w['full_by_text'] = clean(w.get('full_by_text'),18)
    return s
