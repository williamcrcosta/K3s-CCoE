# Log Stack — Loki + Alloy

Stack de logs do homelab: **Grafana Loki** (armazenamento/consulta) + **Grafana Alloy**
(coleta). Reativada em 2026-12-04 — estava desativada desde 2026-09.

```
┌─────────────┐  stdout (/var/log/pods)   ┌────────┐  push HTTP  ┌──────────────┐
│ pods (2 nós)│ ────────────────────────▶ │ Alloy  │ ──────────▶ │ loki-gateway │
└─────────────┘                           │ (DS)   │             │ (nginx :80)  │
┌─────────────┐  syslog UDP :30514        │        │             └──────┬───────┘
│   pfSense   │ ────────────────────────▶ │        │                    │
└─────────────┘                           └────────┘              ┌─────▼─────┐
┌─────────────┐  push HTTPS                                       │  loki-0   │
│ Win Server  │ ─────────────────────▶ loki.wccosta.com.br ─────▶ │ (CP)      │
│ (Alloy svc) │      ingress-nginx + wccosta-tls                  │ PVC 20Gi  │
└─────────────┘                                                   └───────────┘
```

## Componentes

| Peça | Onde | Detalhe |
|---|---|---|
| `loki` | App ArgoCD → ns `monitoring` | chart 7.6.0, `deploymentMode: SingleBinary`, retention 30d (`compactor`) |
| `loki-0` | **rke2-cp-01** (nodeSelector + toleration) | worker estava com 98% CPU requests; CP tem folga. Volume via iSCSI pro worker |
| `storage-loki-0` | PVC 20Gi em SC `longhorn-single` | 1 réplica — SC `longhorn` padrão faria 2 réplicas **no mesmo node** (redundância falsa, dobra disco) |
| `loki-gateway` | Deployment no worker | nginx proxy; exposto em `https://loki.wccosta.com.br` (ingress nginx + `wccosta-tls`) p/ push externo |
| `alloy` | DaemonSet nos **2 nós** | chart 1.15.0; coleta `/var/log/pods` (incl. static pods do CP: etcd, apiserver, scheduler, controller-manager) |
| `alloy-syslog` | Service NodePort **30514/UDP** | `externalTrafficPolicy: Local` — preserva IP de origem; cada nó responde com o alloy local |

Datasource `Loki` no Grafana: provisionado via ConfigMap `grafana-datasource-loki`
(label `grafana_datasource: "1"`, em `infra/monitoring-dashboards/`).
URL interna `http://loki-gateway.monitoring.svc.cluster.local`.

## pfSense → syslog

Configuração (Status → System Logs → Settings):

| Opção | Valor |
|---|---|
| Remote Log Servers | `192.168.50.21:30514` (pode adicionar `192.168.50.20:30514`) |
| Log Message Format | **BSD (RFC3164)** — o listener está em `syslog_format = "rfc3164"` |
| Remote Syslog Contents | everything (ou a gosto) |

O Alloy parseia o BSD e gera labels: `job`, `host`, `app` (filterlog, dhcpd, unbound,
dpinger...), `level`, `facility`, `src_ip`. Como o pfSense **não preenche** o campo
hostname, o Alloy identifica pelo IP de origem: `192.168.50.16` → `host=pfsense`,
`job=pfsense` (demais remetentes ficam `job=syslog`).

**Drop de ruído** (`loki.process` no pipeline): linhas do filterlog com destino
multicast/link-local (`224.0.0.x`, `239.255.255.250` SSDP, `ff02::`) são descartadas
na ingestão — era ~99% do volume (mDNS etc.). Métrica `drop_counter_reason="multicast_noise"`.
Broadcast NetBIOS/ICMP unicast continuam entrando.

Também dropado: `GW_PFSENSE_ANTIGO.*sendto error` (dpinger ~4/s — monitor de gateway
morto; `drop_counter_reason="dead_gateway_monitor"`). **Fix real** = desativar o monitor
do gateway em System → Routing → Gateways no pfSense; depois a regra pode sair.

Pods (`loki.process "pods"`): `stage.match` `{container="deye-exporter"}` + `stage.drop`
do traceback python (`drop_counter_reason="deye_traceback"`) — sobra `ERROR Polling
failed` como marcador. Falhas noturnas do Deye são esperadas (stick Solarman morre
com o inversor desligado). **Nota:** usar `container` no selector — `service_name`
é derivado pelo source e não existe no label set do stage.match.

> Se um dia o pfSense for mudado pra **RFC5424**: trocar `syslog_format` pra
> `"rfc5424"` em `clusters/homelab/apps/alloy.yaml` (o parse fica ainda mais rico).
> Não use `raw` — exige `stabilityLevel: experimental`.

### Testar o caminho UDP

```bash
# do CP — envia mensagem BSD de teste pro NodePort
printf '<134>Dec  5 12:00:00 pfsense teste: hello\n' > /dev/udp/192.168.50.21/30514

# consulta no Loki
kubectl run tmp-c --rm -i --restart=Never --image=curlimages/curl -n monitoring -- \
  curl -sG "http://loki-gateway/loki/api/v1/query_range" \
    --data-urlencode 'query={job="pfsense"}' --data-urlencode "limit=5"
```

Erros `error parsing syslog stream` nos logs do alloy = mensagem fora do RFC3164
(ex: RFC5424 com listener em rfc3164).

## Windows Server → Alloy

O Alloy roda **no próprio Windows** como serviço e empurra Event Logs pro gateway via HTTPS.

1. **DNS**: criar rewrite no AdGuard — `loki.wccosta.com.br` → mesmo IP do
   `grafana.wccosta.com.br` (ingress-nginx).
2. **Instalar**: [Grafana Alloy Windows installer](https://grafana.com/docs/alloy/latest/set-up/install/windows/) — roda como serviço `Alloy`.
3. **`C:\Program Files\GrafanaLabs\Alloy\config.alloy`**:

```hcl
loki.source.windowsevent "system" {
  eventlog_name          = "System"
  use_incoming_timestamp = true
  labels                 = { job = "windows", channel = "System" }
  forward_to             = [loki.write.loki.receiver]
}

loki.source.windowsevent "application" {
  eventlog_name          = "Application"
  use_incoming_timestamp = true
  labels                 = { job = "windows", channel = "Application" }
  forward_to             = [loki.write.loki.receiver]
}

loki.source.windowsevent "security" {
  eventlog_name          = "Security"
  use_incoming_timestamp = true
  labels                 = { job = "windows", channel = "Security" }
  forward_to             = [loki.write.loki.receiver]
}

// Somente no DC (AD DS):
loki.source.windowsevent "directory_service" {
  eventlog_name = "Directory Service"
  labels        = { job = "windows", channel = "Directory Service" }
  forward_to    = [loki.write.loki.receiver]
}

loki.source.windowsevent "dfs_replication" {
  eventlog_name = "DFS Replication"
  labels        = { job = "windows", channel = "DFS Replication" }
  forward_to    = [loki.write.loki.receiver]
}

// Somente onde roda DNS Server:
loki.source.windowsevent "dns_server" {
  eventlog_name = "DNS Server"
  labels        = { job = "windows", channel = "DNS Server" }
  forward_to    = [loki.write.loki.receiver]
}

loki.write "loki" {
  endpoint {
    url = "https://loki.wccosta.com.br/loki/api/v1/push"
  }
}
```

4. Restart do serviço: `Restart-Service Alloy` (ou `alloy run` p/ debug).
5. Validar no Loki: `{job="windows"} | json | line_format "{{.Message}}"`.

Eventos vêm como JSON — extrair campos com `| json` (EventID, LevelText, SourceName,
Message). Útil: `use_incoming_timestamp` evita rejeição por timestamp.

## Dashboards (importar por ID)

| ID | Nome | Labels esperadas | Nota |
|---|---|---|---|
| **25640** | pfSense Firewall & Security — Loki/Alloy | `{job="pfsense"}`, `{app="filterlog"}` | block/pass, top IPs/portas, rule IDs; usa `approx_topk()` |
| **22722** | pfSense/OPNsense Filter | filterlog via syslog | drill-down regex dos campos do filterlog |
| **24578** | OPNsense/pfSense Firewall | syslog | alternativo |
| **20946** | Windows logs | `{job="windows"}` + `service_name` | parte da suíte Windows (Fleet Overview, CPU, Disks) — seguir o *Windows Integration Config* |
| — | AD/DNS | — | sem dashboard maduro; filtrar por `channel` no Windows Logs ou montar custom |

AD/DNS: queries úteis — logons `{job="windows",channel="Security"} | json | EventID="4624"`,
falhas `| EventID="4625"`, lockout `4740`, DNS queries por `channel="DNS Server"`.

## LogQL de referência

```logql
# pods de um namespace
{namespace="zabbix"} |= "error"

# erros do control-plane
{namespace="kube-system", pod=~"kube-apiserver.*"} |~ "(?i)error|panic"

# firewall: só blocks
{job="pfsense", app="filterlog"} |= "block"

# rate de erros por app (pfSense)
sum by (app) (rate({job="pfsense"} |= "error" [5m]))

# eventos Windows de um EventID
{job="windows", channel="Security"} | json | EventID="4625"
```

## Armazenamento / limites

- PVC `storage-loki-0`: 20Gi em `longhorn-single` (réplica real no sdb do worker;
  backup diário via recurringJob do Longhorn p/ NFS do pve — volume entra no job).
- `retention_period: 120h` (**5 dias**) aplicada pelo compactor.
- Chunks/index em `filesystem` dentro do PVC — sem S3/MinIO (escala homelab).
- `auth_enabled: false` — Loki confia na rede interna; gateway exposto só via
  ingress TLS na LAN.

## Troubleshooting

| Sintoma | Causa provável | Ação |
|---|---|---|
| `timestamp too old` / `entry too far behind` | backlog histórico de `/var/log/pods` no 1º boot do alloy | transitório — descarta e converge |
| `error parsing syslog stream ... Stamp timestamp` | mensagem não-RFC3164 (RFC5424/raw) | checar formato no pfSense |
| syslog não chega | pfSense apontando porta errada / formato errado | testar com printf → `/dev/udp/<node>:30514` |
| Windows não empurra | rewrite `loki.wccosta.com.br` ausente no AdGuard / TLS | testar `curl https://loki.wccosta.com.br/ready` do Windows |
| `loki-0` Pending | worker sem CPU requests | por isso roda no CP (nodeSelector) |
| `failed to create fsnotify watcher: too many open files` em VÁRIOS services | `fs.inotify.max_user_instances=128` (default) exaurido pelos watchers Go do cluster | resolvido 2026-12-05: `1024`/`524288` em `/etc/sysctl.d/99-inotify.conf` (CP e worker) — reaplicar se provisionar node novo |
| datasource sumiu após restart do Grafana | sidecar recarrega do ConfigMap `grafana-datasource-loki` | verificar CM + label `grafana_datasource: "1"` |

## Arquivos

```
clusters/homelab/apps/loki.yaml                  # Application Loki (values inline)
clusters/homelab/apps/alloy.yaml                 # Application Alloy (config.alloy inline)
infra/logging/storageclass-longhorn-single.yaml  # SC 1 réplica
infra/logging/service-alloy-syslog.yaml          # NodePort 30514/UDP
infra/monitoring-dashboards/grafana-datasource-loki.yaml
```

## Painel pfSense FW01

O [dashboard no Grafana](https://grafana.wccosta.com.br/d/pfsense-fw01/pfsense-fw01) usa Loki para os eventos e Prometheus para a VM 700 do nó pve. Período inicial de seis horas e atualização a cada minuto. O ConfigMap está em `infra/monitoring-dashboards/grafana-dashboard-pfsense-fw01.yaml`.

- Os cartões contam mensagens de filterlog após os filtros do Alloy. Permissões iguais a zero significam que nenhum evento pass foi registrado entre as mensagens recebidas. Sem filterlog no intervalo, os cartões indicam ausência de dados.
- As séries de ações e interfaces usam janelas móveis de cinco minutos. O ranking de regras usa a quarta coluna do formato CSV do filterlog (tracker). A quinta identifica a interface.
- O Proxmox informa os sentidos de tráfego de tap700i0 e tap700i1. Confirme a associação com WAN e LAN pelas atribuições de interfaces e MACs antes de renomear. Somar as interfaces pode contar tráfego encaminhado duas vezes.
- Estado da VM e idade do backup vêm do hipervisor. Para investigar lacunas, compare o histórico da VM, a coleta no cockpit Proxmox e as mensagens syslog. A VM ligada não confirma conectividade externa.
