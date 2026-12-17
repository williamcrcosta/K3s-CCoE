"""Daily municipal estimates for Hortolândia. Open-Meteo, CC BY 4.0."""
import argparse
import json
import math
import os
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("America/Sao_Paulo")
DAY = timedelta(days=1)
FIELDS = {"global_tilted_irradiance": "W/m²", "temperature_2m": "°C",
          "precipitation": "mm", "cloud_cover": "%"}
INSERT = """
INSERT INTO public.solar_weather AS w
    (day, tilted_kwh_m2, temp_c, rain_mm, cloud_pct, source)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (day) DO UPDATE SET
    tilted_kwh_m2=excluded.tilted_kwh_m2, temp_c=excluded.temp_c,
    rain_mm=excluded.rain_mm, cloud_pct=excluded.cloud_pct,
    source=excluded.source, updated_at=now()
WHERE (w.source != 'archive' OR excluded.source='archive')
  AND (w.tilted_kwh_m2,w.temp_c,w.rain_mm,w.cloud_pct,w.source)
  IS DISTINCT FROM (excluded.tilted_kwh_m2,excluded.temp_c,excluded.rain_mm,
                    excluded.cloud_pct,excluded.source)
"""


def aggregate(data, first, last, source):
    if any(data['hourly_units'][key] != unit for key, unit in FIELDS.items()):
        raise ValueError("Unexpected weather units")
    hourly = data['hourly']
    values = dict(zip(hourly['time'], zip(*(hourly[key] for key in FIELDS))))
    day = first
    while day <= last:
        hours = [values.get((datetime.combine(day, datetime.min.time()) +
                             timedelta(hours=h)).isoformat(timespec='minutes'))
                 for h in range(25)]
        if all(row and all(x is not None and math.isfinite(x) for x in row)
               for row in hours):
            # Radiation and precipitation refer to the preceding hour.
            yield (day, round(sum(r[0] for r in hours[1:])/1000, 5),
                   round(sum(r[1] for r in hours[:-1])/24, 2),
                   round(sum(r[2] for r in hours[1:]), 2),
                   round(sum(r[3] for r in hours[:-1])/24, 2), source)
        day += DAY


def request(first, last, source):
    base = ("https://archive-api.open-meteo.com/v1/archive" if source == "archive"
            else "https://api.open-meteo.com/v1/forecast")
    # In Open-Meteo coordinates, east is -90 and north is -180.
    params = dict(latitude=-22.86, longitude=-47.22, tilt=20, azimuth=-165,
                  timezone=str(LOCAL), hourly=','.join(FIELDS),
                  start_date=first, end_date=last+DAY)
    with urlopen(base+'?'+urlencode(params), timeout=45) as response:
        return list(aggregate(json.load(response), first, last, source))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--backfill', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    today = datetime.now(LOCAL).date()
    first = date(2020, 1, 1) if args.backfill else today-15*DAY
    failed = False
    while first < today:
        source = "archive" if first <= today-8*DAY else "forecast"
        last = (min(first+180*DAY, today-8*DAY) if source == "archive" else today-DAY)
        try:
            rows = request(first, last, source)
        except (OSError, ValueError, KeyError) as error:
            print(source, first, last, type(error).__name__, str(error)[:120])
            rows = []
        print(source, first, last, len(rows), "complete days")
        if rows and not args.dry_run:
            import psycopg
            with psycopg.connect(os.environ['DEYE_PG_DSN'], connect_timeout=10,
                                 options="-c statement_timeout=15000") as db:
                with db.cursor() as cur:
                    cur.executemany(INSERT, rows)
        failed |= len(rows) != (last-first).days+1
        first = last+DAY
    if failed:
        raise SystemExit("Incomplete weather series. Valid days preserved.")


if __name__ == '__main__':
    main()
