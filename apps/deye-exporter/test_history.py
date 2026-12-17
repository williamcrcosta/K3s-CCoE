import os
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import history


class History(unittest.TestCase):
    def test_exclude_previous_day_counter(self):
        params = history.parameters(date(2026, 12, 16), 1)
        self.assertIn("[6h]", params["query"])
        self.assertEqual(params["start"], params["end"])
        self.assertEqual(datetime.fromtimestamp(params["end"] - 6*3600 + 1, history.LOCAL).hour, 18)

    def test_local_days(self):
        params = history.parameters(date(2026, 12, 16), 7)
        self.assertEqual(datetime.fromtimestamp(params["end"], history.LOCAL).isoformat(),
                         "2026-12-15T23:59:59-03:00")
        samples = [[params["start"] + n*86400, v]
                   for n, v in enumerate(["NaN", "0", "-1", "Inf", "21.4"])]
        data = {"status": "success", "data": {"result": [{"values": samples}]}}
        self.assertEqual(history.readings(data, params),
                         {date(2026, 12, 10): Decimal("0"), date(2026, 12, 13): Decimal("21.4")})
        data["warnings"] = ["partial"]
        with self.assertRaises(RuntimeError):
            history.readings(data, params)

    @unittest.skipUnless(os.getenv("DEYE_TEST_DSN"), "Requires empty disposable PostgreSQL")
    def test_postgres(self):
        import psycopg
        migration = Path(__file__).resolve().parents[2] / "infra/monitoring-dashboards/sql/deye-history.sql"
        with psycopg.connect(os.environ["DEYE_TEST_DSN"], autocommit=True) as db:
            db.execute("""CREATE TABLE public.solar_daily_production (
                id bigint generated always as identity PRIMARY KEY, device_sn text, production_date date,
                production_kwh numeric, source text, imported_at timestamptz,
                CONSTRAINT uq_solar_device_date UNIQUE(device_sn, production_date))""")
            for _ in range(2):
                db.execute(migration.read_text())
            db.execute("""INSERT INTO public.solar_daily_production
                (device_sn,production_date,production_kwh,source)
                VALUES ('a','2026-12-14',5,'solarman')""")
            db.execute("SET ROLE deye_writer")
            for day, kwh, changed in [(14, 9, 0), (15, 4, 1), (15, 4, 0), (15, 3, 0), (15, 7, 1)]:
                result = db.execute(history.UPSERT, ("a", date(2026, 12, day), Decimal(kwh)))
                self.assertEqual(result.rowcount, changed)
            self.assertEqual(db.execute("SELECT production_kwh FROM public.solar_daily_production ORDER BY production_date").fetchall(),
                             [(5,), (7,)])
