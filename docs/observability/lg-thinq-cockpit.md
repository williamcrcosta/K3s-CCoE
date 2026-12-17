# LG ThinQ · Cockpit de Climatização

O [ConfigMap do dashboard](../../infra/monitoring-dashboards/grafana-dashboard-lg-thinq.yaml) segue o provisionamento do Cockpit Deye. O seletor **Aparelho** lista os dispositivos com histórico no PostgreSQL e usa um nome fixo por dispositivo. Mantenha esse mesmo nome no Prometheus e no PostgreSQL.

## Como ler as comparações

A variação semanal compara cada um dos sete dias encerrados com a mesma data sete dias antes. Entram no percentual apenas pares com duas medições. O cartão de dias comparáveis mostra a cobertura. Se o total de referência for zero ou faltar, a variação fica sem base. O total semanal usa todas as leituras disponíveis da semana atual, mesmo sem par anterior.

O mapa horário mostra as últimas 24 horas na primeira linha. Cada linha seguinte recua um dia. Use o intervalo relativo padrão, pois períodos absolutos podem substituir o intervalo do painel. Cada célula resume os 60 minutos anteriores ao horário indicado e exige ao menos 45 amostras válidas de um minuto. Espaços vazios representam falta de cobertura.

O mapa mostra minutos em estado ligado para o aparelho selecionado. O gráfico diário soma minutos ligados por ambiente e divide por 60. Só inclui dias encerrados em São Paulo com pelo menos 1.368 minutos observados (95%). A leitura de estado deve ter menos de dois minutos. Esses tempos medem o aparelho ligado, inclusive em espera do compressor.

O ranking compara a energia dos últimos sete dias encerrados. Confira a coluna de cobertura. A tendência de 12 meses agrega apenas leituras diárias e pode ser parcial. Consulte também o resumo mensal para totais importados do aplicativo.

A tarifa padrão de R$ 0,96526450/kWh corresponde à soma de TUSD e TE de consumo com tributos de novembro de 2026. O campo **Tarifa** aceita vírgula ou ponto e até oito casas decimais. Atualize a referência quando a tarifa mudar. O custo do aparelho é a energia medida multiplicada pela tarifa informada. O campo vazio ou inválido deixa os custos sem estimativa.

## Contrato do exporter

Todas as métricas abaixo usam o rótulo `device`. Inicialize os indicadores de sucesso em zero por aparelho configurado até a primeira consulta bem-sucedida. Use o endpoint de leitura do ThinQ e um Secret para a credencial.

| Métrica | Valor |
|---|---|
| `lg_thinq_power_on` | `POWER_ON` = 1, `POWER_OFF` = 0 |
| `lg_thinq_room_temperature_celsius` | Temperatura atual em °C |
| `lg_thinq_target_temperature_celsius` | Temperatura programada em °C |
| `lg_thinq_device_state_info` | 1, com rótulos `mode`, `fan`, `fan_detail`, `swing`, `display`, `run_state`, `start_timer`, `stop_timer` e `sleep_timer` quando disponíveis |
| `lg_thinq_state_last_success_timestamp_seconds` | Timestamp Unix da última consulta bem-sucedida de estado |
| `lg_thinq_state_collection_success` | Resultado da última consulta de estado, 1 para sucesso, 0 para falha |
| `lg_thinq_energy_collection_success` | Resultado da última consulta de energia, 1 para sucesso, 0 para falha |
| `lg_thinq_filter_used_time_raw` | `filterInfo.usedTime`, na unidade original |
| `lg_thinq_filter_lifetime_raw` | `filterInfo.filterLifetime`, na unidade original |

Os painéis ocultam leituras de estado com cinco minutos ou mais. O modo configurado e o estado interno são exibidos como reportados pela LG. O campo `NORMAL` ainda não foi validado como indicador do compressor.

## Consumo diário

O Grafana consulta a fonte PostgreSQL dedicada **Postgresql-LG-ThinQ**. A tabela abaixo é o contrato para o coletor de consumo. Execute a criação da tabela com o papel responsável pela ingestão e dê ao usuário da fonte de dados do Grafana acesso de leitura.

```sql
CREATE TABLE public.lg_thinq_daily_energy (
    device text NOT NULL,
    day date NOT NULL,
    energy_wh bigint NOT NULL CHECK (energy_wh >= 0),
    PRIMARY KEY (device, day)
);
```

Busque `energyUsage` diário no ThinQ, use `usedDate` como a coluna `day` e faça upsert pela chave `(device, day)`. Preserve as lacunas quando a LG não devolver uma leitura. O painel converte Wh em kWh. A média divide o total somente pelos dias com leitura e a visão mensal respeita o intervalo selecionado.

O piloto confirmou sete dias de consumo retrospectivo. O histórico de estado e temperatura começa com o scrape do exporter. Para testar após o provisionamento, selecione um aparelho e um período com registros e confira se as barras usam a data do consumo e se aparelho desligado aparece como **Desligado**.

## Importar o histórico do AR - Office

1. No Windows, mantenha o CSV diário `ar-office-consumo-completo.csv`. Crie `ar-office-consumo-mensal.csv` em UTF-8 com cabeçalho `aparelho;mes;consumo_wh` e 12 linhas, de novembro de 2024 a outubro de 2025. Use `AR - Office` na primeira coluna, o primeiro dia do mês em `AAAA-MM-01` na segunda e o total em Wh inteiro na terceira. Multiplique kWh por 1000. Guarde os CSVs fora do Git.
2. Envie os dois CSVs ao seu usuário SSH na VM `rke2-pgdb`. No Windows, a partir da pasta dos arquivos, use:

   ```powershell
   scp .\ar-office-consumo-completo.csv .\ar-office-consumo-mensal.csv USUARIO@192.168.50.30:~/
   ```

3. Na VM, abra a pasta onde estão os dois CSVs. Use o [SQL de importação](../../infra/monitoring-dashboards/sql/lg-thinq-history.sql) da branch do PR. Use o banco dedicado **lg_thinq** e um usuário autorizado a criar e atualizar essas tabelas.

   ```bash
   psql -X -h 127.0.0.1 -U USUARIO_POSTGRES -d lg_thinq -f /caminho/lg-thinq-history.sql
   ```

   A transação valida as 389 datas diárias e os 12 meses antes de gravar. É possível repetir a carga sem duplicar registros.

4. Dê ao papel que o Grafana usa acesso de leitura às tabelas novas, a partir de uma sessão conectada ao banco `lg_thinq`:

   ```sql
   GRANT CONNECT ON DATABASE lg_thinq TO lg_thinq_grafana;
   GRANT USAGE ON SCHEMA public TO lg_thinq_grafana;
   GRANT SELECT ON public.lg_thinq_daily_energy, public.lg_thinq_monthly_energy TO lg_thinq_grafana;
   ```

   Confira os períodos importados antes de ativar o dashboard:

   ```sql
   SELECT count(*), min(day), max(day)
   FROM public.lg_thinq_daily_energy WHERE device = 'AR - Office';

   SELECT count(*), min(month), max(month)
   FROM public.lg_thinq_monthly_energy WHERE device = 'AR - Office';
   ```

   A carga inicial deve mostrar 389 dias, de 2025-11-01 a 2026-11-24, e 12 meses, de 2024-11-01 a 2025-10-01. Compare os totais de novembro de 2025 e outubro de 2026 com os valores mensais já conferidos no ThinQ.

Para ver os totais do app no Grafana, selecione um período que inclua os meses inteiros. A tabela mensal usa uma única fonte por mês. Com cobertura diária completa usa a soma diária. Caso contrário, usa o total mensal importado quando disponível. Os cards de total e média diária continuam baseados nas leituras diárias.

## Fonte de dados do Grafana

Se o seletor **Aparelho** ficar vazio, confira o [diagnóstico de acesso ao PostgreSQL por nó do RKE2](../incidentes/2026-12-16-grafana-postgresql.md).

Em **Connections → Data sources**, adicione uma fonte **PostgreSQL** com o nome exato **Postgresql-LG-ThinQ**. O dashboard resolve a fonte pelo nome, então o UID pode ser gerado pelo Grafana.

| Campo | Valor |
|---|---|
| Host URL | `192.168.50.30:5432` |
| Database name | `lg_thinq` |
| Username | `lg_thinq_grafana` |
| Password | Senha definida para esse papel, inserida na interface do Grafana |
| TLS/SSL | Use a configuração compatível com o servidor, preferindo a validação do certificado quando configurada |

Use **Save & test** e, depois da importação, confira se o seletor **Aparelho** mostra **AR - Office**. Os painéis de estado e temperatura começam a receber dados quando o exporter estiver em operação.

## Implantar o exporter no RKE2

O app `lg-thinq-exporter` publica métricas no namespace `monitoring` e consulta o estado a cada minuto. O piloto está configurado com o nome `AR - Office`. A imagem é publicada no GHCR após o merge. Confirme que o cluster consegue lê-la antes de diagnosticar um eventual `ImagePullBackOff`. Quando a imagem for atualizada no mesmo tag, reinicie somente o Deployment do exporter para puxar a versão nova.

1. No script de teste ThinQ que já lista os aparelhos, imprima `device_id` logo depois de selecionar **Ar-office**. Guarde esse valor localmente para a configuração. O índice da lista pode mudar.
2. No control plane, crie o Secret com o ID e o token ThinQ. O token precisa das permissões de lista, estado e consumo. Confira o contexto do kubectl antes de gravar.

   ```bash
   (
     set -euo pipefail
     umask 077
     secret_dir=$(mktemp -d)
     trap 'rm -r -- "$secret_dir"' EXIT
     read -rp 'ID do AR - Office: ' device_id
     read -rsp 'Token ThinQ: ' token
     printf '\n'
     [ -n "$device_id" ] && [ -n "$token" ] || exit 1
     printf '%s' "$device_id" > "$secret_dir/device-id"
     printf '%s' "$token" > "$secret_dir/token"
     kubectl -n monitoring create secret generic lg-thinq-credentials \
       --from-file=device-id="$secret_dir/device-id" \
       --from-file=token="$secret_dir/token" --dry-run=client -o yaml | kubectl apply --server-side -f -
   )
   ```

3. Sincronize o app pelo Argo CD e confira o Deployment e o alvo do Prometheus:

   ```bash
   kubectl -n monitoring rollout status deployment/lg-thinq-exporter
   kubectl -n monitoring logs deployment/lg-thinq-exporter --tail=30
   ```

   No Grafana Explore, selecione Prometheus e consulte `lg_thinq_state_collection_success{device="AR - Office"}`. O valor `1` confirma uma consulta de estado bem-sucedida.

### Habilitar a atualização automática do consumo

A coleta de consumo é opcional. Ela consulta os sete últimos dias completos a cada hora, para recuperar leituras que demoram a aparecer, e grava por `(device, day)`. As tabelas diárias e mensais permanecem separadas.

No banco `lg_thinq`, crie um papel de escrita separado do usuário do Grafana:

```sql
CREATE ROLE lg_thinq_writer LOGIN;
\password lg_thinq_writer
GRANT CONNECT ON DATABASE lg_thinq TO lg_thinq_writer;
GRANT USAGE ON SCHEMA public TO lg_thinq_writer;
GRANT SELECT, INSERT, UPDATE ON public.lg_thinq_daily_energy TO lg_thinq_writer;
```

No `pg_hba.conf`, libere somente esse banco e papel para o IP de origem real do pod. A regra do Grafana pertence ao papel de leitura. Valide e recarregue o arquivo com `pg_reload_conf()`. Use uma DSN compatível com o TLS do servidor. Por exemplo, num ambiente com TLS habilitado, a DSN pode usar `host=192.168.50.30 port=5432 dbname=lg_thinq user=lg_thinq_writer password='SENHA' sslmode=require`. Use `sslmode=disable` somente se a VM estiver configurada para conexões sem TLS na LAN. Aplique o valor ao Secret `lg-thinq-postgres`, chave `dsn`, sem gravá-lo no Git:

```bash
(
  set -euo pipefail
  read -rsp 'DSN PostgreSQL do exporter: ' dsn
  printf '\n'
  [ -n "$dsn" ] || exit 1
  printf '%s' "$dsn" | kubectl -n monitoring create secret generic lg-thinq-postgres \
    --from-file=dsn=/dev/stdin --dry-run=client -o yaml |
    kubectl apply --server-side -f -
)
kubectl -n monitoring rollout restart deployment/lg-thinq-exporter
```

Confira `lg_thinq_energy_collection_success{device="AR - Office"}` no Prometheus e a última data em `public.lg_thinq_daily_energy`. Um retorno vazio válido da LG mantém a lacuna, e uma leitura de zero é gravada normalmente.

## Adicionar Sala, Quarto do bebê e Suíte

Cada unidade tem seu próprio ID ThinQ. No script de teste, selecione **Ar-Sala**, **Baby's bedroom** e **Suite-ar** e anote os IDs localmente. Os três Deployments reutilizam o token do Secret `lg-thinq-credentials` e a conexão de escrita do Secret `lg-thinq-postgres`. O Office mantém seu Deployment e seu ID.

Antes de sincronizar os Deployments adicionais, crie no control plane o Secret com os três IDs:

```bash
(
  set -euo pipefail
  k() {
    /var/lib/rancher/rke2/bin/kubectl --kubeconfig /etc/rancher/rke2/rke2.yaml "$@"
  }
  umask 077
  ids_dir=$(mktemp -d)
  trap 'rm -f -- "$ids_dir/sala" "$ids_dir/quarto-bebe" "$ids_dir/suite"; rmdir -- "$ids_dir"' EXIT

  read -rsp 'ID do Ar-Sala: ' sala
  printf '\n'
  read -rsp "ID do Baby's bedroom: " quarto
  printf '\n'
  read -rsp 'ID do Suite-ar: ' suite
  printf '\n'

  if [[ -z "$sala" || -z "$quarto" || -z "$suite" ||
        "$sala" == "$quarto" || "$sala" == "$suite" || "$quarto" == "$suite" ]]; then
    printf '%s\n' 'Informe três IDs diferentes.' >&2
    exit 1
  fi

  printf '%s' "$sala" > "$ids_dir/sala"
  printf '%s' "$quarto" > "$ids_dir/quarto-bebe"
  printf '%s' "$suite" > "$ids_dir/suite"

  k -n monitoring create secret generic lg-thinq-extra-devices \
    --from-file="sala=$ids_dir/sala" --from-file="quarto-bebe=$ids_dir/quarto-bebe" \
    --from-file="suite=$ids_dir/suite" --dry-run=client -o yaml |
    k apply --server-side -f -
)
```

No Argo CD, sincronize o app `lg-thinq-exporter`. O seletor do Cockpit mostra **AR - Sala**, **AR - Quarto do bebê** e **AR - Suíte** após a primeira leitura de consumo de cada aparelho ser gravada. Para acompanhar o estado antes disso, consulte `lg_thinq_state_collection_success{job="lg-thinq-extra"}` no Explore, com a fonte Prometheus. Se houver falha de conexão ao banco, confira em qual nó o novo pod está rodando e o endereço de origem registrado pelo PostgreSQL.
