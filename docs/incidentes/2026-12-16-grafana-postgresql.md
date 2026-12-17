# Grafana sem acesso ao PostgreSQL nos painéis LG ThinQ e DEYE

Em 16/12/2026, o PostgreSQL 16 da VM `rke2-pgdb` (`192.168.50.30:5432`) recusou consultas das duas fontes do Grafana. **Incidente encerrado.** Os logs confirmaram a recuperação das consultas do LG ThinQ e o operador confirmou o acesso ao DEYE no Grafana após a correção. Horários de Brasília (UTC−3).

| Fonte e UID | Banco e papel | Evidência |
|---|---|---|
| Postgresql-LG-ThinQ · `fg5e80xoeoi68d` | `lg_thinq` · `lg_thinq_grafana` | 36 registros de recusa na hora consultada. Às 21h35, quatro consultas com `status=ok` após a recarga. |
| PostgreSQL-Solar · `cg1y9v0o3durkf` | `solar_monitoring` · `solar_grafana` | 59 registros de recusa nos logs disponíveis do pod, com o último às 19h44. Às 21h49, o PostgreSQL solicitou SCRAM-SHA-256 ao receber uma conexão do 192.168.50.20 para solar_grafana em solar_monitoring. O teste terminou antes do envio de senha e não executou SQL. Em seguida, o operador testou o acesso pelo Grafana e confirmou o funcionamento. |

## Causa e impacto

O pod do Grafana (`10.42.0.8`) rodava no `rke2-cp-01`. O PostgreSQL via a conexão sair de `192.168.50.20`, IP desse nó. As regras de leitura das duas fontes em `pg_hba.conf` autorizavam apenas `192.168.50.21/32`, o `rke2-worker-01`. O erro registrado foi `FATAL: no pg_hba.conf entry for host "192.168.50.20"` (SQLSTATE 28000, `no encryption`). Não foi possível determinar quando ou se houve realocação do Grafana.

- No [cockpit LG](../../infra/monitoring-dashboards/grafana-dashboard-lg-thinq.yaml), o seletor **Aparelho** consulta as tabelas diária e mensal do PostgreSQL. A falha deixou `var-device=` vazio e afetou também as consultas do Prometheus que usam esse filtro. Os quatro cartões com nomes fixos independem do seletor.
- Os quatro exporters LG estavam no worker. No momento da consulta, as métricas de sucesso de estado e energia valiam 1 para Office, Sala, Quarto do bebê e Suíte. O papel `lg_thinq_writer` continuou restrito ao worker.
- No [cockpit DEYE](../../infra/monitoring-dashboards/grafana-dashboard-deye-solar-cockpit.yaml), a recusa afeta o histórico SOLARMAN. A telemetria ao vivo vem do Prometheus.
- As regras de `grafana`, `zabbix` e `keycloak` para a rede /24 se aplicam a outros bancos e papéis. Nenhuma delas cobre essas fontes.

## Diagnóstico em caso de recorrência

No cluster, compare o nó atual com o endereço de origem registrado no erro da fonte.

```bash
kubectl get nodes -o wide
kubectl -n monitoring get pods -o wide | grep -E 'monitoring-grafana|lg-thinq-exporter'
kubectl -n monitoring logs deployment/monitoring-grafana -c grafana --since=1h |
  grep -E 'fg5e80xoeoi68d|cg1y9v0o3durkf'
```

No Grafana Explore, selecione Prometheus e consulte separadamente
`lg_thinq_state_collection_success` e `lg_thinq_energy_collection_success`. Confira cada aparelho.

## Correção na VM rke2-pgdb

Como root, confirme o caminho ativo e faça backup antes de editar. O caminho abaixo foi confirmado nesta VM.

```bash
sudo -u postgres psql -c "SHOW hba_file;"
hba=/var/lib/pgsql/16/data/pg_hba.conf
grep -nE 'lg_thinq|solar_monitoring' "$hba"
cp -p "$hba" "$hba.bak-$(date +%F-%H%M%S)"
vi "$hba"
```

Preserve as linhas existentes e acrescente somente as que faltam junto às regras correspondentes. O PostgreSQL usa a primeira regra aplicável. Confira a ordem e a política de TLS antes de repetir a alteração em outro ambiente. As regras `host` existentes aceitam conexões com ou sem TLS.

**LG ThinQ — aplicado e validado nos logs**

```conf
host    lg_thinq    lg_thinq_grafana    192.168.50.20/32    scram-sha-256
host    lg_thinq    lg_thinq_grafana    192.168.50.21/32    scram-sha-256
host    lg_thinq    lg_thinq_writer     192.168.50.21/32    scram-sha-256
```

**DEYE — regra .20 aplicada e acesso confirmado pelo operador**

```conf
host    solar_monitoring    solar_grafana    192.168.50.20/32    scram-sha-256
host    solar_monitoring    solar_grafana    192.168.50.21/32    scram-sha-256
```

Valide o arquivo antes da recarga.

```bash
sudo -u postgres psql -c "SELECT line_number, error FROM pg_hba_file_rules WHERE error IS NOT NULL;"
```

Se houver erros, corrija as linhas indicadas e valide novamente. Com zero linhas, recarregue sem reiniciar os serviços.

```bash
sudo -u postgres psql -c "SELECT pg_reload_conf();"
```

Na correção do LG, a validação retornou zero linhas e a recarga retornou `t`. Esse valor confirma o envio do pedido de recarga. Para confirmar o acesso, execute uma consulta real.

## Verificação e reversão

1. Em **Connections → Data sources**, execute **Save & test** na fonte alterada. Abra o painel e repita a consulta de logs acima procurando novas falhas ou `status=ok` para o UID correto.
2. No [LG ThinQ](https://grafana.wccosta.com.br/d/lg-thinq-climatizacao/lg-thinq-c2b7-cockpit-de-climatizacao?from=now-7d%2Fd&to=now&var-device=AR%20-%20Office), recarregue a página e confirme o seletor, a temperatura e o consumo. Use sete dias porque o coletor de energia só busca dias completos até ontem. Os últimos 30 minutos podem ficar sem consumo mesmo com o banco acessível.
3. No [DEYE](https://grafana.wccosta.com.br/d/deye-solar-cockpit-noc/), confirme os dados históricos do SOLARMAN. A telemetria ao vivo sozinha não valida o acesso ao banco.
4. Para reverter, compare o arquivo com o backup e remova somente a regra adicionada na intervenção. Repita a validação e a recarga. A reversão volta a bloquear essa origem se não houver outra regra aplicável.

## Prevenção

Ao adicionar nós ou mudar onde o Grafana pode rodar, revise os IPs de saída autorizados por banco e papel. Mantenha regras /32 para as origens necessárias. Se os exporters LG puderem executar no control plane, avalie a necessidade de autorizar a escrita desse nó ou restringir o agendamento aos nós autorizados. Nenhuma permissão adicional de escrita foi aplicada.
