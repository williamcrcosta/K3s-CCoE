-- One plant per database. Run as administrator with psql -v ON_ERROR_STOP=1.
BEGIN;
DO $$
BEGIN
  IF current_database() <> 'solar_monitoring' THEN
    RAISE EXCEPTION 'Expected solar_monitoring';
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS public.solar_weather (
  day date PRIMARY KEY,
  tilted_kwh_m2 numeric(8,5) NOT NULL CHECK (tilted_kwh_m2 BETWEEN 0 AND 20),
  temp_c numeric(5,2) NOT NULL,
  rain_mm numeric(7,2) NOT NULL CHECK (rain_mm >= 0),
  cloud_pct numeric(5,2) NOT NULL CHECK (cloud_pct BETWEEN 0 AND 100),
  source text NOT NULL CHECK (source IN ('archive','forecast')),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS public.solar_plant (
  device_sn text PRIMARY KEY,
  installed_month date NOT NULL,
  kwp numeric NOT NULL CHECK (kwp > 0),
  annual_kwh numeric NOT NULL CHECK (annual_kwh > 0),
  investment_brl numeric(12,2) CHECK (investment_brl > 0)
);
INSERT INTO public.solar_plant (device_sn, installed_month, kwp, annual_kwh)
VALUES ('2405054309','2025-01-01',4.56,5760)
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS public.solar_service (
  device_sn text NOT NULL REFERENCES public.solar_plant,
  day date NOT NULL,
  kind text NOT NULL CHECK (kind IN ('limpeza completa','limpeza parcial','inspeção','reparo')),
  notes text,
  cost_brl numeric(12,2) CHECK (cost_brl >= 0),
  PRIMARY KEY(device_sn,day,kind)
);
CREATE TABLE IF NOT EXISTS public.solar_savings (
  device_sn text NOT NULL REFERENCES public.solar_plant,
  month date NOT NULL CHECK (extract(day FROM month)=1),
  savings_brl numeric(12,2) NOT NULL,
  PRIMARY KEY(device_sn,month)
);

-- Weight each month by the mean of its five complete irradiation totals.
CREATE OR REPLACE VIEW public.solar_targets AS
WITH periods AS (
  SELECT date_trunc('month',day::timestamp)::date AS m,
         sum(tilted_kwh_m2) AS g
  FROM public.solar_weather
  WHERE day >= '2020-01-01' AND day < '2025-01-01' AND source='archive'
  GROUP BY 1
  HAVING count(*)=extract(day FROM date_trunc('month',min(day)::timestamp)+interval '1 month - 1 day')
), weights AS (
  SELECT extract(month FROM m)::int AS mo, avg(g) AS g
  FROM periods GROUP BY 1 HAVING count(*)=5
), season AS (
  SELECT mo, g/nullif(sum(g) OVER (),0) AS share, count(*) OVER () AS coverage FROM weights
)
SELECT device_sn, mo, annual_kwh*share AS target_kwh
FROM public.solar_plant CROSS JOIN season WHERE coverage=12 AND share IS NOT NULL;

-- Pair dates at equal distance from the latest complete cleaning.
CREATE OR REPLACE VIEW public.solar_cleaning_pairs AS
WITH event AS (
 SELECT device_sn, max(day) AS cleaned
 FROM public.solar_service
 WHERE kind='limpeza completa' AND day <= (now() AT TIME ZONE 'America/Sao_Paulo')::date
 GROUP BY device_sn
)
SELECT e.device_sn,e.cleaned,n AS distance,
 a.production_kwh AS before_kwh,b.production_kwh AS after_kwh,
 x.tilted_kwh_m2 AS before_sun,y.tilted_kwh_m2 AS after_sun
FROM event e CROSS JOIN generate_series(1,30) n
JOIN public.solar_daily_production a ON a.device_sn=e.device_sn AND a.production_date=e.cleaned-n
JOIN public.solar_daily_production b ON b.device_sn=e.device_sn AND b.production_date=e.cleaned+n
LEFT JOIN public.solar_weather x ON x.day=a.production_date
LEFT JOIN public.solar_weather y ON y.day=b.production_date
WHERE e.cleaned+n < (now() AT TIME ZONE 'America/Sao_Paulo')::date;

GRANT SELECT, INSERT, UPDATE ON public.solar_weather TO deye_writer;
GRANT SELECT ON public.solar_weather, public.solar_plant, public.solar_targets,
 public.solar_service, public.solar_cleaning_pairs, public.solar_savings TO solar_grafana;
GRANT SELECT, INSERT, UPDATE ON public.solar_service, public.solar_savings TO solar_ingest;
GRANT SELECT ON public.solar_plant TO solar_ingest;
COMMIT;
