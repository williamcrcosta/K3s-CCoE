# DEYE — geração diária no PostgreSQL

O [CronJob deye-history](../../apps/deye-exporter/history.yaml) roda às 00h15, 06h15, 12h15 e 18h15 de São Paulo. Está **ativo** no namespace monitoring. Em outro ambiente, prepare o banco e o Secret antes da sincronização. A coleta Modbus continua independente. O [programa](../../apps/deye-exporter/history.py) consulta o Prometheus e grava em `solar_monitoring.public.solar_daily_production`, a tabela usada pelo Grafana.

Para o único inversor monitorado, `DEVICE_SN=2405054309` corresponde à chave nos painéis. Se houver outro inversor, separe as séries por dispositivo antes de habilitar a rotina. O contador diário pode manter o valor anterior de madrugada. Por isso o programa usa o maior valor observado entre 18h e 23h59min59s de cada um dos sete dias encerrados.

A rotina preserva zeros válidos, ignora valores inválidos e deixa dias sem amostras em aberto. Se ontem estiver ausente, o Job sinaliza falha após salvar os outros dias válidos. Reexecuções só aumentam valores da origem `deye_modbus`. Registros importados, inclusive de origem nula, permanecem intactos. Após sete dias, a recuperação exige uma carga retroativa ou importação externa.

## Como ler as comparações

A variação semanal compara cada um dos sete dias encerrados com a mesma data sete dias antes. Entram no percentual apenas pares com duas medições. O cartão de dias comparáveis mostra a cobertura. Se o total de referência for zero ou faltar, a variação fica sem base. O total semanal usa todas as leituras disponíveis da semana atual, mesmo sem par anterior.

O mapa horário mostra as últimas 24 horas na primeira linha. Cada linha seguinte recua um dia. Use o intervalo relativo padrão, pois períodos absolutos podem substituir o intervalo do painel. Cada célula resume os 60 minutos anteriores ao horário indicado e exige ao menos 45 amostras válidas de um minuto. Espaços vazios representam falta de cobertura.

O cockpit usa somente a PV1, com oito módulos N-TYPE de 570 Wp e inversor DEYE de 5 kW. A PV2 não está conectada. O exporter continua expondo os registradores das duas entradas para diagnóstico. O cartão de comunicação diferencia ausência de sinal entre 20h e 5h (UTC−3) pelo horário, sem atribuir uma causa à interrupção.

A curva diária usa a média dos 30 dias anteriores a cada data, exigindo ao menos sete dias medidos. A projeção usa a média dos dias encerrados com leitura no mês corrente multiplicada pelo número de dias do mês. Só aparece após sete dias medidos. Lacunas e mudanças de clima afetam essa estimativa.

A tarifa padrão de R$ 0,96526450/kWh corresponde à soma de TUSD e TE de consumo com tributos de novembro de 2026. O campo **Tarifa** aceita vírgula ou ponto e até oito casas decimais. Atualize a referência quando a tarifa mudar. O valor bruto multiplica a energia medida pela tarifa informada. Não calcula economia, créditos ou compensação na fatura. O campo vazio ou inválido deixa o valor sem estimativa.

## Como interpretar a ausência de leituras à noite

Nesta instalação, o inversor costuma parar de responder quando a geração solar termina. Se houver uma leitura válida na janela de fim de dia, o silêncio durante a madrugada é esperado. Se o inversor desligar antes das 18h, a rotina pode deixar o dia sem registro mesmo que tenha havido geração. Uma interrupção durante a geração pode resultar em um total parcial. Compare o contador diário no Prometheus com o SOLARMAN antes de corrigir o histórico.

**Melhoria pendente.** Detectar o reinício do contador diário e aproveitar a última leitura válida após esse reinício, mesmo antes das 18h. Antes de ativar essa lógica, validar dias com desligamento antecipado e dias sem evidência de reinício. Em 15/12/2026, por exemplo, o máximo das 24 horas foi 21,4 kWh por incluir o valor do dia anterior. A janela de fim de dia registrou 15,9 kWh.

## Implantação de 16/12/2026

A carga de 60 dias gravou 27 dias (446,2 kWh) de 15/11 a 15/12. A repetição alterou zero linhas. O banco manteve os 636 registros SOLARMAN até 21/10.

O CronJob e o ConfigMap foram aplicados diretamente no cluster. O Kustomize gera o ConfigMap com `history.py` e `weather.py` para os dois CronJobs. A imagem do LG ThinQ fixada por digest fornece Python, tzdata e psycopg. O comando executa apenas o script do DEYE. Não usa tokens, banco ou processos do LG. Ao trocar a imagem, valide essas dependências. O workflow DEYE testa a geração e o UPSERT com PostgreSQL 16.

### Recuperação por gráficos do SOLARMAN

Em 16/12/2026, a importação complementar inseriu 28 estimativas de produção diária lidas pela altura das barras dos gráficos do SOLARMAN. A transação usou `ON CONFLICT (device_sn, production_date) DO NOTHING` e preservou todos os registros anteriores. A coluna `source` identifica essas estimativas como `SOLARMAN_IMAGEM_ESTIMADA`.

| Período de 2026 | Dias inseridos | Energia estimada |
|---|---:|---:|
| 22 a 31 de outubro | 10 | 144,2 kWh |
| 1 a 14 de novembro | 14 | 259,5 kWh |
| 8 a 11 de dezembro | 4 | 64,6 kWh |
| **Total** | **28** | **468,3 kWh** |

A API do Grafana confirmou **6.173,6 kWh** de 01/01 a 15/12/2026, incluindo **5.705,3 kWh registrados pelas demais fontes** e **468,3 kWh estimados**. O atingimento de 107,18% da meta anual e o acumulado de dezembro de 230,6 kWh incluem essas estimativas. O painel de cobertura conta as datas estimadas como preenchidas.

Para conferir a composição dos totais no banco `solar_monitoring`, agrupe as leituras por origem.

```sql
SELECT source, count(*) AS dias, sum(production_kwh) AS kwh
FROM public.solar_daily_production
WHERE device_sn = '2405054309'
  AND production_date BETWEEN DATE '2026-01-01' AND DATE '2026-12-15'
GROUP BY source
ORDER BY source;
```

O coletor automático preserva as estimativas. Se houver uma exportação oficial, compare por dispositivo e data antes de substituir apenas as linhas dessa origem. Atualize o valor e a origem na mesma transação.

## 1. Preparar a VM rke2-pgdb

No PostgreSQL 16, confira a estrutura e as restrições da tabela existente. O campo `source` deve aceitar `deye_modbus` e as demais colunas obrigatórias fora do INSERT precisam ter valores padrão. Execute o [SQL](../../infra/monitoring-dashboards/sql/deye-history.sql) a partir da raiz do repositório com uma conta administrativa. Ele verifica a restrição existente uq_solar_device_date e cria o papel de escrita. Não redefine a senha de um papel existente. Use o comando de senha apenas na criação ou em uma rotação coordenada com o Secret.

```bash
sudo -u postgres psql -d solar_monitoring -c '\d+ public.solar_daily_production'
sudo -u postgres psql -d solar_monitoring -v ON_ERROR_STOP=1 < infra/monitoring-dashboards/sql/deye-history.sql
sudo -u postgres psql -d solar_monitoring -c '\password deye_writer'
```

Autorize o papel apenas nas origens usadas pelo Job. Confira o TLS da VM e mantenha a política existente. A VM estava com TLS desligado na implantação. Regras aplicadas em `pg_hba.conf` com backup prévio:

```conf
host solar_monitoring deye_writer 192.168.50.20/32 scram-sha-256
host solar_monitoring deye_writer 192.168.50.21/32 scram-sha-256
```

[Valide e recarregue as regras](../incidentes/2026-12-16-grafana-postgresql.md). Não reutilize o usuário de leitura do Grafana.

## 2. Provisionar no cluster

Em uma nova implantação, sincronize o aplicativo deye-exporter no Argo CD após provisionar a credencial. O Secret fica fora do Git.

Crie o Secret no control plane. Informe a DSN completa no prompt, por exemplo `host=192.168.50.30 port=5432 dbname=solar_monitoring user=deye_writer password=... sslmode=disable` na LAN atual. O tráfego não é criptografado. Ao habilitar TLS, use hostssl e prefira verify-full com certificado e CA configurados no pod.

```bash
(
  set -euo pipefail
  read -rsp 'DSN PostgreSQL do DEYE: ' dsn
  printf '\n'
  test -n "$dsn"
  printf '%s' "$dsn" | kubectl -n monitoring create secret generic deye-postgres \
    --from-file=dsn=/dev/stdin --dry-run=client -o yaml | kubectl apply --server-side -f -
)
```

## 3. Validar e recuperar o histórico

O comando abaixo cria um Job avulso a partir do CronJob. Primeiro revise a simulação. Para a carga inicial, use a mesma função com o argumento `gravar`. Ajuste os 60 dias à retenção disponível (máximo de 365). Em 16/12/2026 o Prometheus retornou 27 dias válidos entre 15/11 e 15/12. Dados expirados exigem outra fonte.

```bash
executar_historico_deye() (
  set -euo pipefail
  case "${1:-}" in simular|gravar) ;; *) return 2 ;; esac
  job="deye-historico-$(date +%s)"
  kubectl -n monitoring create job "$job" --from=cronjob/deye-history --dry-run=client -o json |
    python3 -c 'import json,sys
job=json.load(sys.stdin)
c=job["spec"]["template"]["spec"]["containers"][0]
c["env"].append({"name":"HISTORY_DAYS","value":"60"})
if sys.argv[1]=="simular":
    c["args"]=["--dry-run"]
json.dump(job,sys.stdout)' "$1" | kubectl -n monitoring create -f -
  kubectl -n monitoring wait --for=condition=complete "job/$job" --timeout=310s ||
    { kubectl -n monitoring logs "job/$job"; exit 1; }
  kubectl -n monitoring logs "job/$job"
)
executar_historico_deye simular
# Após revisar os valores
# executar_historico_deye gravar
```

Confira a tabela e o painel de últimos registros no cockpit DEYE. Repetir a mesma carga sem novas leituras deve alterar zero linhas.

```sql
SELECT production_date, production_kwh, source, imported_at
FROM public.solar_daily_production
WHERE device_sn = '2405054309'
ORDER BY production_date DESC LIMIT 30;
```

Acompanhe com `kubectl -n monitoring get jobs` ou `kubectl -n monitoring get cronjob deye-history`. Para interromper novas execuções, restaure `suspend: true` no Git. Isso preserva os registros e não cancela Jobs em execução.

## Gestão da usina de Hortolândia

Aplique [deye-management.sql](../../infra/monitoring-dashboards/sql/deye-management.sql) com uma conta administrativa em `solar_monitoring`, após a preparação do papel de escrita. O script é repetível, pressupõe os papéis `solar_ingest`, `solar_grafana` e `deye_writer` e preserva registros existentes. Esta implantação usa uma única usina. O valor da instalação fica em `solar_plant.investment_brl`, visível a quem tem acesso ao painel financeiro. O SOLARMAN informa início de operação em 17/01/2025. O campo `installed_month` armazena apenas o mês para os cálculos do painel.

### Clima e metas

O [coletor](../../apps/deye-exporter/weather.py) consulta o [Open-Meteo Histórico](https://open-meteo.com/en/docs/historical-weather-api) e a [API de previsão](https://open-meteo.com/en/docs) com o centro aproximado de Hortolândia. Dados modelados do Open-Meteo sob [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), agregados por dia de São Paulo. Inclinação estimada de 20° e azimute de 15° a leste do norte (−165° na convenção da API). Não são medições no telhado.

O [CronJob](../../apps/deye-exporter/weather.yaml) roda às 06h35 e 18h35. Reprocessa os últimos 15 dias encerrados, substituindo estimativas provisórias dos últimos sete dias pelo arquivo histórico assim que passam para a janela anterior. Exige o dia completo e preserva dados de arquivo em reexecuções. O Job falha se algum dia ficar incompleto. Acompanhe os logs e repita a carga se a interrupção durar mais de uma semana. A carga histórica de 2020 até ontem é idempotente. Após sincronizar o aplicativo deye-exporter, execute no control plane quando necessário.

```bash
job="deye-weather-initial-$(date +%s)"
kubectl -n monitoring create job "$job" --from=cronjob/deye-weather --dry-run=client -o json |
  python3 -c 'import json,sys
job=json.load(sys.stdin)
job["spec"]["template"]["spec"]["containers"][0]["args"]=["--backfill"]
json.dump(job,sys.stdout)' | kubectl -n monitoring create -f -
kubectl -n monitoring wait --for=condition=complete "job/$job" --timeout=1200s
kubectl -n monitoring logs "job/$job"
```

A meta anual de 5.760 kWh é distribuída proporcionalmente à irradiação no plano dos módulos, usando médias de totais mensais completos de 2020 a 2024. Se faltar algum mês, a visão de metas fica vazia. A referência diária pelo clima usa a irradiação do dia dividida pela média anual de irradiação e multiplicada pela meta anual. Mudanças de orientação exigem recalcular toda a série. Meses sem telemetria completa ficam parciais, sem imputação de energia.

### Manutenção e investimento

Expanda **Manutenção e limpeza** para consultar o histórico. Após um serviço, rode `psql -X -U solar_ingest -d solar_monitoring -f infra/monitoring-dashboards/sql/deye-log-service.sql` na VM com os arquivos disponíveis e autenticação configurada. O [formulário de terminal](../../infra/monitoring-dashboards/sql/deye-log-service.sql) pede data, tipo, custo e observações. Não inclua informações pessoais. Registros duplicados são recusados. Não foi cadastrada limpeza fictícia.

O comparativo usa até 30 pares de dias equidistantes da última limpeza completa, excluindo o dia da intervenção. Com no mínimo sete pares, mostra a diferença média diária, a diferença acumulada valorizada pela tarifa e a variação percentual entre as razões de produção total por irradiação total de cada janela. O cálculo ajustado só aceita pares com irradiação positiva disponível nos dois dias. Não demonstra causalidade.

Expanda **Investimento e retorno**. O prazo teórico usa investimento dividido pela meta anual vezes a tarifa, sem deduzir perdas financeiras, impostos adicionais ou gastos. O saldo real usa apenas economias mensais informadas, menos custos registrados. Para lançar a economia efetivamente apurada de um mês encerrado, antes das despesas de manutenção, use as instruções abaixo em uma sessão interativa do psql como solar_ingest. Não use o valor bruto da geração como economia. O primeiro dia identifica o mês. Não preencha meses desconhecidos com zero.

```sql
\prompt 'Primeiro dia do mês (AAAA-MM-01): ' mes
\prompt 'Economia verificada em reais: ' valor
INSERT INTO public.solar_savings(device_sn, month, savings_brl)
SELECT device_sn, :'mes'::date, replace(:'valor',',','.')::numeric
FROM public.solar_plant
WHERE device_sn='2405054309' AND :'mes'::date >= installed_month
  AND :'mes'::date < date_trunc('month',now() AT TIME ZONE 'America/Sao_Paulo')::date
RETURNING month, savings_brl;
```
