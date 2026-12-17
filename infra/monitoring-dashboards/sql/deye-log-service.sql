-- Run interactively with psql -X -d solar_monitoring -f deye-log-service.sql
\set ON_ERROR_STOP on
\prompt 'Data do serviço (AAAA-MM-DD): ' day
\prompt 'Tipo (limpeza completa, limpeza parcial, inspeção, reparo): ' kind
\prompt 'Custo em reais (vazio se desconhecido): ' cost
\prompt 'Observações: ' notes
INSERT INTO public.solar_service(device_sn,day,kind,cost_brl,notes)
SELECT device_sn, :'day'::date, trim(:'kind'), NULLIF(replace(trim(:'cost'),',','.'),'')::numeric, NULLIF(:'notes','')
FROM public.solar_plant
WHERE device_sn='2405054309'
  AND :'day'::date BETWEEN installed_month AND (now() AT TIME ZONE 'America/Sao_Paulo')::date
RETURNING day,kind,cost_brl;
\if :ROW_COUNT
\echo Serviço registrado.
\else
\echo Nenhum registro criado. Confira a instalação e a data.
\endif
