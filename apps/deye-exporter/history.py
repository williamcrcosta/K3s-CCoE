"""Persist closed local days for the single inverter monitored by deye-exporter."""
import json
import os
import sys
from datetime import datetime, time, timedelta
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("America/Sao_Paulo")
# The inverter can go offline after sunset. Require an evening observation.
QUERY = 'max(max_over_time(deye_energy_today_kwh{job="deye-exporter",namespace="monitoring"}[6h]))'
UPSERT = """
INSERT INTO public.solar_daily_production AS existing
    (device_sn, production_date, production_kwh, source, imported_at)
VALUES (%s, %s, %s, 'deye_modbus', CURRENT_TIMESTAMP)
ON CONFLICT (device_sn, production_date) DO UPDATE
SET production_kwh = EXCLUDED.production_kwh, imported_at = CURRENT_TIMESTAMP
WHERE existing.source = 'deye_modbus'
  AND existing.production_kwh < EXCLUDED.production_kwh
"""


def parameters(today, days):
    if not 1 <= days <= 365:
        raise ValueError("Expected 1 to 365 days")
    end = datetime.combine(today, time.min, LOCAL) - timedelta(seconds=1)
    return dict(query=QUERY, start=int((end - timedelta(days=days-1)).timestamp()),
                end=int(end.timestamp()), step=86400)


def readings(payload, params):
    if payload["status"] != "success" or payload.get("warnings"):
        raise RuntimeError("Incomplete Prometheus response")
    rows = {}
    for series in payload["data"]["result"]:
        for stamp, raw in series["values"]:
            day = datetime.fromtimestamp(stamp, LOCAL)
            if not params["start"] <= stamp <= params["end"] or day.time() != time(23, 59, 59):
                raise ValueError("Unexpected sample timestamp")
            value = Decimal(raw)
            if value.is_finite() and value >= 0:
                rows[day.date()] = value
    return rows


def main():
    days = int(os.environ.get("HISTORY_DAYS", "7"))
    params = parameters(datetime.now(LOCAL).date(), days)
    url = os.environ["PROMETHEUS_URL"].rstrip("/") + "/api/v1/query_range?"
    with urlopen(url + urlencode(params), timeout=30) as response:
        rows = readings(json.load(response), params)
    for day, kwh in sorted(rows.items()):
        print(day, kwh, "kWh")
    if not rows:
        raise RuntimeError("No valid evening readings")
    if "--dry-run" not in sys.argv:
        import psycopg
        with psycopg.connect(os.environ["DEYE_PG_DSN"], connect_timeout=10,
                             options="-c statement_timeout=15000") as db:
            with db.cursor() as cur:
                cur.executemany(UPSERT, [(os.environ["DEVICE_SN"], d, v) for d, v in rows.items()])
                changed = cur.rowcount
        print("Rows inserted or updated:", changed)
    if len(rows) < days:
        print("Days without a valid observation:", days - len(rows), file=sys.stderr)
    yesterday = datetime.fromtimestamp(params["end"], LOCAL).date()
    if yesterday not in rows:
        raise RuntimeError("Missing yesterday's generation")


if __name__ == "__main__":
    main()
