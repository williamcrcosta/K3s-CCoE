-- Execute como administrador no banco solar_monitoring.
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'solar_monitoring' THEN
        RAISE EXCEPTION 'Banco incorreto';
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'public.solar_daily_production'::regclass
          AND conname = 'uq_solar_device_date' AND contype = 'u'
    ) THEN
        RAISE EXCEPTION 'Verifique a chave única uq_solar_device_date';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'deye_writer') THEN
        CREATE ROLE deye_writer LOGIN;
    END IF;
END $$;
GRANT CONNECT ON DATABASE solar_monitoring TO deye_writer;
GRANT USAGE ON SCHEMA public TO deye_writer;
GRANT SELECT (device_sn, production_date, production_kwh, source),
      INSERT (device_sn, production_date, production_kwh, source, imported_at),
      UPDATE (production_kwh, imported_at)
    ON public.solar_daily_production TO deye_writer;
COMMIT;
