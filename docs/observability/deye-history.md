# DEYE — geração diária no PostgreSQL

O [CronJob deye-history](../../apps/deye-exporter/history.yaml) roda às 00h15, 06h15, 12h15 e 18h15 de São Paulo. Está **ativo** no namespace monitoring. Em outro ambiente, prepare o banco e o Secret antes da sincronização. A coleta Modbus continua independente. O [programa](../../apps/deye-exporter/history.py) consulta o Prometheus e grava em `solar_monitoring.public.solar_daily_production`, a tabela usada pelo Grafana.

Para o único inversor monitorado, `DEVICE_SN=2405054309` corresponde à chave nos painéis. Se houver outro inversor, separe as séries por dispositivo antes de habilitar a rotina. O contador diário pode manter o valor anterior de madrugada. Por isso o programa usa o maior valor observado entre 18h e 23h59min59s de cada um dos sete dias encerrados.

A rotina preserva zeros válidos, ignora valores inválidos e deixa dias sem amostras em aberto. Se ontem estiver ausente, o Job sinaliza falha após salvar os outros dias válidos. Reexecuções só aumentam valores da origem `deye_modbus`. Registros importados, inclusive de origem nula, permanecem intactos. Após sete dias, a recuperação exige uma carga retroativa ou importação externa.

## Como ler as comparações

A variação semanal compara cada um dos sete dias encerrados com a mesma data sete dias antes. Entram no percentual apenas pares com duas medições. O cartão de dias comparáveis mostra a cobertura. Se o total de referência for zero ou faltar, a variação fica sem base. O total semanal usa todas as leituras disponíveis da semana atual, mesmo sem par anterior.

O mapa horário mostra as últimas 24 horas na primeira linha. Cada linha seguinte recua um dia. Use o intervalo relativo padrão, pois períodos absolutos podem substituir o intervalo do painel. Cada célula resume os 60 minutos anteriores ao horário indicado e exige ao menos 45 amostras válidas de um minuto. Espaços vazios representam falta de cobertura.

O mapa mostra a potência média em watts com as duas entradas somadas. A divisão entre PV1 e PV2 usa apenas instantes com potência total positiva. Uma entrada sem produção pode estar sem uso. O cartão de comunicação diferencia ausência de sinal entre 20h e 5h (UTC−3) pelo horário, sem atribuir uma causa à interrupção.

A curva diária usa a média dos 30 dias anteriores a cada data, exigindo ao menos sete dias medidos. A projeção usa a média dos dias encerrados com leitura no mês corrente multiplicada pelo número de dias do mês. Só aparece após sete dias medidos. Lacunas e mudanças de clima afetam essa estimativa.

A tarifa padrão de R$ 0,96526450/kWh corresponde à soma de TUSD e TE de consumo com tributos de novembro de 2026. O campo **Tarifa** aceita vírgula ou ponto e até oito casas decimais. Atualize a referência quando a tarifa mudar. O valor bruto multiplica a energia medida pela tarifa informada. Não calcula economia, créditos ou compensação na fatura. O campo vazio ou inválido deixa o valor sem estimativa.

## Como interpretar a ausência de leituras à noite

Nesta instalação, o inversor costuma parar de responder quando a geração solar termina. Se houver uma leitura válida na janela de fim de dia, o silêncio durante a madrugada é esperado. Se o inversor desligar antes das 18h, a rotina pode deixar o dia sem registro mesmo que tenha havido geração. Uma interrupção durante a geração pode resultar em um total parcial. Compare o contador diário no Prometheus com o SOLARMAN antes de corrigir o histórico.

**Melhoria pendente.** Detectar o reinício do contador diário e aproveitar a última leitura válida após esse reinício, mesmo antes das 18h. Antes de ativar essa lógica, validar dias com desligamento antecipado e dias sem evidência de reinício. Em 15/12/2026, por exemplo, o máximo das 24 horas foi 21,4 kWh por incluir o valor do dia anterior. A janela de fim de dia registrou 15,9 kWh.

## Implantação de 16/12/2026

A carga de 60 dias gravou 27 dias (446,2 kWh) de 15/11 a 15/12. A repetição alterou zero linhas. O banco manteve os 636 registros SOLARMAN até 21/10. Após a última importação, faltam 22/10 a 14/11 e 08/12 a 11/12. Recupere esses 28 dias do SOLARMAN se disponíveis. Não preencha lacunas com zero.

O CronJob e o ConfigMap foram aplicados diretamente no cluster. O Kustomize gera o mesmo ConfigMap a partir de history.py. A imagem do LG ThinQ fixada por digest fornece Python, tzdata e psycopg. O comando executa apenas o script do DEYE. Não usa tokens, banco ou processos do LG. Ao trocar a imagem, valide essas dependências. O workflow DEYE testa a geração e o UPSERT com PostgreSQL 16.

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
