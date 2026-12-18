# RKE2 Homelab — Documentação de Arquitetura

> Cluster Kubernetes hardened para homelab, gerenciado por GitOps via ArgoCD. Migrado de K3s para RKE2 para simular um ambiente corporativo real.

---

## Topologia

```
Internet
    │
    └── Rede Local: 192.168.50.0/24
            │
            ├── rke2-cp-01      192.168.50.20  (Control Plane / RKE2 server)
            │     ├── OS: Rocky Linux 9.8 (Blue Onyx)
            │     ├── RKE2: v1.35.10+rke2r1
            │     ├── Kernel: 5.14.0-741.24.1.el9_9.x86_64
            │     └── Runtime: containerd
            │
            ├── rke2-worker-01  192.168.50.21  (Worker / RKE2 agent)
            │     ├── OS: Rocky Linux 9.8 (Blue Onyx)
            │     ├── RKE2: v1.35.10+rke2r1
            │     ├── Kernel: 5.14.0-741.24.1.el9_9.x86_64
            │     └── Runtime: containerd
            │
            └── rke2-pgdb       192.168.50.30  (VM dedicada de banco de dados)
                  ├── OS: Rocky Linux 9.8 (Blue Onyx)
                  └── PostgreSQL 16
```

> **Histórico:** este cluster foi migrado de K3s (Ubuntu 24.04, IPs `192.168.159.128/129`) para RKE2. Ver `RKE2_MIGRATION.md` (plano) e `RKE2_MIGRATION_STATUS.md` (status real).

---

## Stack de Infraestrutura

| Componente | Tecnologia | Função |
|---|---|---|
| Container Orchestration | RKE2 v1.35.10+rke2r1 | Kubernetes hardened para homelab/enterprise |
| CNI | Canal (Flannel + Calico) | Rede com suporte nativo a NetworkPolicy |
| GitOps | ArgoCD v3.5.3 | Reconciliação contínua via Git |
| Ingress Controller | NGINX Ingress Controller (RKE2 hardened) | Roteamento HTTP/HTTPS |
| Storage | Longhorn v1.12.1 | Block storage distribuído com replicação |
| DNS Interno | AdGuard Home no Proxmox | Resolução DNS e rewrites para `*.wcrpc.lan` (ver `ADGUARD_DNS.md`) |
| Certificados | cert-manager v1.21.2 + Let's Encrypt (Azure DNS) | TLS interno |
| Secrets | Sealed Secrets chart 2.18.5 (controller v0.26.3) | Secrets cifrados no Git |
| Secrets externos | External Secrets v0.20.4 | Integração com providers externos |
| Vault | Vault 2.0.4 (chart 0.34.1) | Cofre de secrets — **re-sela a cada restart** (ver `DISASTER_RECOVERY.md` Cenário 17) |

---

## Aplicações

| App | URL | Namespace | Storage |
|---|---|---|---|
| ArgoCD | https://argocd.wccosta.com.br | `platform-argocd` | — |
| Grafana | https://grafana.wccosta.com.br | `monitoring` | PostgreSQL 16 em `rke2-pgdb`; sem persistência local (PVC legado de 5Gi decomissionado) |
| Prometheus | https://prometheus.wccosta.com.br | `monitoring` | Longhorn 20Gi (TSDB) |
| Zabbix | https://zabbix.wccosta.com.br | `zabbix` | PostgreSQL 16 em `rke2-pgdb` (sem PVC Longhorn) |
| Longhorn UI | https://longhorn.wccosta.com.br | `longhorn-system` | — |
| Kubernetes Dashboard | https://dashboard.wccosta.com.br | `kubernetes-dashboard` | — |
| Vault | https://vault.wccosta.com.br | `vault` | Longhorn 10Gi (raft) |
| deye-exporter | — (métricas p/ Prometheus) | `monitoring` | — |
| lg-thinq-exporter | — (métricas p/ Prometheus) | `monitoring` | — (4 instâncias: principal, quarto-bebe, sala, suite) |
| Loki | https://loki.wccosta.com.br (gateway p/ push externo) | `monitoring` | Longhorn 20Gi (`longhorn-single`, 1 réplica) |
| Alloy | — (coleta pods + syslog UDP NodePort **30514** p/ pfSense) | `monitoring` | DaemonSet nos 2 nodes |
| [Wazuh 4.14.11](docs/wazuh.md) | https://192.168.50.31 | VM externa no VMware Workstation | NVMe virtual de 80 GiB, 50 GiB para `/var` |
| PowerDNS | — | `dns` | Longhorn 2Gi (SQLite) — **desativado** |
| Ollama / Open WebUI | https://ai.wccosta.com.br | `ollama` | Longhorn 20Gi+ — **desativado** |

---

## Arquitetura de Storage

```
Longhorn (distribuído entre os 2 nodes)
├── prometheus-db            20Gi  (Prometheus TSDB)
├── ollama-models            20Gi  (Modelos Ollama)
└── ollama-webui-data         5Gi  (Open WebUI)

Replicação observada em 21/11/2026: as duas réplicas de cada volume ativo estavam no mesmo disco da worker.
StorageClass default: longhorn
```

## Arquitetura de Banco de Dados

```
rke2-pgdb (192.168.50.30)
├── PostgreSQL 16
│     ├── grafana    ← Grafana 12.3.3 (migrado de SQLite/Longhorn)
│     ├── zabbix     ← Zabbix 7.0.29 (migrado do pod PostgreSQL/Longhorn)
│     └── keycloak   ← reservado (futuro)
│
└── Backup diário em /opt/postgres-backup/ (pg_dump + cron)
```

### Banco compartilhado

> **Evolução:** 2026-09-15. Em resposta ao incidente de Grafana em CrashLoopBackOff por volume Longhorn read-only, foi criada uma VM dedicada (`rke2-pgdb`) com PostgreSQL 16 para centralizar os bancos de dados de aplicações stateful. Cada app usa database e usuário separados.

### PostgreSQL na VM vs pod

| Aspecto | Antes | Depois |
|---|---|---|
| Grafana | SQLite em PVC Longhorn (`monitoring-grafana`) | PostgreSQL em `rke2-pgdb` |
| Zabbix | PostgreSQL em pod + PVC Longhorn | PostgreSQL em `rke2-pgdb` |
| Prometheus | TSDB em PVC Longhorn | continua em PVC Longhorn |
| Resiliência | depende do estado do volume/pod | persistência fora do ciclo de vida dos pods |

### Acesso

```bash
psql -h 192.168.50.30 -U grafana -d grafana
psql -h 192.168.50.30 -U zabbix -d zabbix
psql -h 192.168.50.30 -U keycloak -d keycloak
```

---

## Arquitetura de Rede

```
Cliente → 192.168.50.21:443 (hostPort do Ingress NGINX)
        → NGINX Ingress Controller (RKE2 hardened)
        → Service ClusterIP
        → Pod

DNS: domínios atendidos pelo ingress → 192.168.50.21 (AdGuard Home no Proxmox)
     Fallback: 1.1.1.1, 8.8.8.8

Portas expostas:
  - 80/443: NGINX HTTP/HTTPS
  - 30081: Zabbix Server (active checks)
  - 30082: Zabbix Web (NodePort direto)
```

> **Histórico:** no K3s o ingress era Traefik (NodePorts 30080/30443). No RKE2 usamos NGINX Ingress Controller hardened.

---

## Arquitetura GitOps

```
GitHub (williamcrcosta/K3s-CCoE)
    │
    └── ArgoCD (App of Apps pattern)
            │
            ├── clusters/homelab/root.yml       ← Root App
            ├── clusters/homelab/kustomization.yaml
            └── clusters/homelab/apps/
                    ├── argocd.yaml
                    ├── cert-manager.yaml
                    ├── monitoring.yaml
                    ├── deye-exporter.yaml
                    ├── lg-thinq-exporter.yaml
                    ├── zabbix.yaml
                    ├── kubernetes-dashboard.yaml
                    ├── sealed-secrets.yaml
                    ├── vault.yaml
                    ├── external-secrets.yaml
                    ├── longhorn.yaml          (vazio — Longhorn vai via infra/longhorn)
                    ├── observability.yaml     (vazio)
                    ├── alloy.yaml / loki.yaml (reativados 2026-12-04)
                    └── ollama.yaml / powerdns.yaml / technitium.yaml (desativados)
```

> **Nota:** o app `root-homelab` no cluster aponta para `clusters/homelab`. A estrutura `clusters/rke2/` usada durante a migração foi consolidada em `clusters/homelab/` e removida em 2026-09-17.

### Fluxo de Deploy

1. Push no branch `main`
2. ArgoCD detecta mudança (polling a cada 3min ou webhook)
3. ArgoCD reconcilia o estado do cluster com o Git
4. Helm/Kustomize aplicam os manifests

---

## Estrutura do Repositório

```
K3s-CCoE/
├── README.md                        ← Este arquivo
├── MIGRATION_PLAN.md                ← Histórico de migrações GitOps
├── RKE2_MIGRATION.md                ← Plano original de migração K3s → RKE2
├── RKE2_MIGRATION_STATUS.md         ← Status real da migração
├── DISASTER_RECOVERY.md             ← Plano de recuperação (RKE2)
├── apps/
│   ├── kubernetes-dashboard/        ← Manifests K8s Dashboard
│   ├── ollama/                      ← Manifests Ollama + Open WebUI
│   ├── powerdns/                    ← Manifests PowerDNS (desativado)
│   └── technitium/                  ← Manifests Technitium DNS (desativado)
├── ADGUARD_DNS.md                   ← Decisão e configuração DNS no Proxmox
├── infra/
│   ├── argocd/                      ← Patches ArgoCD
│   ├── cert-manager/                ← ClusterIssuers
│   ├── limitranges/                 ← LimitRanges p/ namespaces
│   ├── longhorn/                    ← App Longhorn + ingress
│   ├── monitoring/                  ← App kube-prometheus-stack
│   ├── monitoring-dashboards/       ← Dashboards Grafana provisionados
│   ├── monitoring-secrets/          ← Secrets do stack de monitoring
│   ├── rke2-cp-metrics/             ← Métricas do control plane RKE2
│   ├── sealed-secrets/              ← App Sealed Secrets
│   ├── vault/                       ← Ingress + SealedSecret vault-init
│   └── zabbix/                      ← Ingress + values Zabbix
├── clusters/
│   └── homelab/                     ← GitOps ativo (root app `root-homelab`)
│       ├── kustomization.yaml
│       ├── projects/
│       │   └── platform.yaml
│       └── apps/
├── scripts/                         ← Scripts operacionais (rodam nos hosts, não no cluster)
│   ├── sealed-secrets-key-backup.sh   ← Export das chaves p/ NFS pve
│   └── sealed-secrets-key-backup.cron ← Entrada em /etc/cron.d (semanal)
└── secrets/                         ← Sealed Secrets (cifrados)
```

---

## Monitoração

> **Nota (2026-11-10):** lacunas diárias ~00:43–07:33 nos dashboards de Proxmox/Windows são **esperadas** — o desktop (192.168.50.9) dorme, o share CIFS de backup do PVE some, e o `pve-exporter` trava consultando a API. Detalhes no item 18 do IMPROVEMENTS.md.


- **Prometheus** — coleta métricas de todos os nodes e pods via kube-prometheus-stack 82.2.0
- **Grafana** — dashboards automáticos: Kubernetes, Nodes, Pods, Storage
- **Zabbix** — monitoração tradicional dos nodes (CPU, RAM, disco, rede)
  - Agent instalado em `rke2-cp-01`, `rke2-worker-01` e `rke2-pgdb`
  - 439 hosts monitorados, 21.980+ items ativos

### Monitoramento da VM de banco (`rke2-pgdb`)

| Agente | Porta | Função |
|---|---|---|
| `qemu-guest-agent` | — | Integração com Proxmox |
| `zabbix-agent2` | 10050 | Sistema operacional + PostgreSQL (template `PostgreSQL by Zabbix agent 2`) |
| `node_exporter` | 9100 | Métricas de SO para Prometheus |
| `postgres_exporter` | 9187 | Métricas detalhadas do PostgreSQL para Prometheus |

Scrapes no Prometheus (em `clusters/homelab/apps/monitoring.yaml`):
- `node-rke2-pgdb` → `192.168.50.30:9100`
- `postgres-rke2-pgdb` → `192.168.50.30:9187`

### Dashboards provisionados via GitOps

Local: `infra/monitoring-dashboards/`

| Dashboard | ConfigMap | UID | Origem |
|---|---|---|---|
| Proxmox PVE Exporter | `grafana-dashboard-proxmox-pve-exporter` | — | Customizado |
| [pfSense FW01](https://grafana.wccosta.com.br/d/pfsense-fw01/pfsense-fw01) | `grafana-dashboard-pfsense-fw01` | `pfsense-fw01` | [Loki e Proxmox](docs/logstack.md#painel-pfsense-fw01) |
| Node Exporter Full | `grafana-dashboard-node-exporter` | `node-exporter` | Grafana.com ID 1860 |
| PostgreSQL - rke2-pgdb | `grafana-dashboard-postgresql-rke2-pgdb` | `postgresql-rke2-pgdb` | Customizado para a VM |
| Windows Server Status | `grafana-dashboard-windows-server-status` | `windows-server-status` | [PC e servidor](docs/observability/windows.md) · base Grafana.com 16523 |
| Windows Server - Advanced | `grafana-dashboard-windows-server-advanced` | `windows-server-advanced` | [AD e Entra Connect](docs/observability/windows.md) |
| SRVAD2025 - Zabbix | `grafana-dashboard-srvad2025-zabbix` | `srvad2025-zabbix` | Customizado |

Os ConfigMaps carregam automaticamente no Grafana via sidecar (`grafana_dashboard: "1"`).

---

## Evoluções Futuras

### Curto Prazo
- **TLS no PostgreSQL** — conexões cifradas entre apps e `rke2-pgdb`
- **AlertManager** — notificações via Telegram para alertas críticos
- **Backup externo Longhorn** — snapshots para S3/NFS fora do cluster
- **Backup externo PostgreSQL** — dumps periódicos para fora da VM

### Concluído
- **Let's Encrypt** — certificados públicos via Azure DNS
- **Banco de dados compartilhado (Grafana/Zabbix)** — Grafana e Zabbix migrados para PostgreSQL 16 em `rke2-pgdb`

### Médio Prazo
- **Resource limits** — definir `requests` e `limits` para todos os pods
- **Network Policies** — isolar namespaces (zabbix, monitoring, dns, etc.)
- **Zabbix templates RKE2** — monitorar pods, PVCs e nodes via Zabbix


### Longo Prazo
- **Segundo cluster** — expandir para multi-cluster com ArgoCD gerenciando ambos
- **Velero** — backup completo do cluster (namespaces, secrets, PVCs)
- **CI/CD pipeline** — GitHub Actions para validar manifests antes do merge

---

## Manutenção

- [LG ThinQ — cockpit e coleta automática de consumo](docs/observability/lg-thinq-cockpit.md)
- [DEYE — gravação automática da geração diária no PostgreSQL](docs/observability/deye-history.md)
- [Grafana e PostgreSQL — diagnóstico e recuperação de LG ThinQ e DEYE](docs/incidentes/2026-12-16-grafana-postgresql.md)
- [Wazuh — roadmap e checklist operacional](docs/wazuh-roadmap.md)
- [Wazuh — instalação, agentes e operação](docs/wazuh.md) · [Avaliação CIS e triagem do Windows](docs/wazuh-avaliacoes.md)
- [Incidente de IPv4 duplicado no Wazuh e recuperação da rede](docs/incidentes/2026-12-15-wazuh-conflito-ipv4.md)
- [Log stack — Loki + Alloy (pfSense, Windows Server, AD/DNS)](docs/logstack.md)
- [Atualizações Rocky Linux e monitoramento no Zabbix](docs/observability/rocky-patching-zabbix.md)
- [Incidente de ingress após atualização do RKE2](docs/incidentes/2026-11-21-ingress-apos-upgrade-rke2.md)

### Configurar kubectl no RKE2

```bash
export PATH=$PATH:/var/lib/rancher/rke2/bin
export KUBECONFIG=/etc/rancher/rke2/rke2.yaml
```

### Health Check rápido
```bash
~/cluster-health.sh
```

### Ver status ArgoCD
```bash
kubectl get applications -n platform-argocd
```

### Ver volumes Longhorn
```bash
kubectl get volumes.longhorn.io -n longhorn-system
```

### Forçar sync de um app
```bash
kubectl annotate application <app> -n platform-argocd argocd.argoproj.io/refresh=hard --overwrite
```

### Snapshot etcd
```bash
rke2 etcd-snapshot save --name "manual-$(date +%Y%m%d-%H%M%S)"
```

---

## Troubleshooting

### ArgoCD v3.x — StatefulSet `OutOfSync` loop infinito

**Sintoma:** App ArgoCD com `OutOfSync` em loop (`autoHealAttemptsCount` crescendo continuamente) mesmo após sync bem-sucedido. Apenas StatefulSets com `volumeClaimTemplates` afetados.

**Causa:** O ArgoCD v3.0.0 tornou `serverSideDiff=true` o **default** (breaking change). Com essa configuração, o diff é calculado via SSA dry-run, que sempre retorna campos injetados pelo Kubernetes como drift — e o `ignoreDifferences` **não é honrado** nesse fluxo.

Campos injetados pelo Kubernetes que causam o drift (não presentes no Helm chart):
- `spec.persistentVolumeClaimRetentionPolicy`
- `spec.podManagementPolicy`
- `spec.revisionHistoryLimit`
- `spec.updateStrategy`

**Fix 1 — desabilitar serverSideDiff globalmente em `infra/argocd/argocd-cm-patch.yaml`:**
```yaml
data:
  server.side.diff.enabled: "false"
```

**Fix 2 — ignorar campos k8s-injected no app em `clusters/homelab/apps/zabbix.yaml`:**
```yaml
ignoreDifferences:
  - group: apps
    kind: StatefulSet
    jsonPointers:
      - /spec/persistentVolumeClaimRetentionPolicy
      - /spec/podManagementPolicy
      - /spec/revisionHistoryLimit
      - /spec/updateStrategy
    jqPathExpressions:
      - .spec.volumeClaimTemplates[]?.status
      - .spec.volumeClaimTemplates[]?.metadata.annotations
      - .spec.volumeClaimTemplates[]?.metadata.labels
      - .spec.volumeClaimTemplates[]?.spec.storageClassName
      - .spec.volumeClaimTemplates[]?.spec.volumeMode
syncPolicy:
  syncOptions:
    - RespectIgnoreDifferences=true
```

> **Nota:** A chave `controller.diff.server.side` no `argocd-cmd-params-cm` **não funciona** no ArgoCD v3.x para este propósito. O controle correto é via `server.side.diff.enabled` no `argocd-cm`.

### Root cause definitivo — `managedFields` com ownership do argocd-controller

Se o loop persistir mesmo com `ignoreDifferences` correto, o problema pode estar no `managedFields` do StatefulSet.
O ArgoCD não ignora diferenças de campos que ele mesmo **possui ownership** via Server-Side Apply.

**Diagnóstico:**
```bash
kubectl get statefulset zabbix-postgresql -n zabbix --show-managed-fields -o json | \
  python3 -c "
import json,sys
d=json.load(sys.stdin)
for mf in d['metadata']['managedFields']:
    spec = mf.get('fieldsV1',{}).get('f:spec',{})
    print(f'manager={mf.get('manager')} op={mf.get('operation')} spec={[k[2:] for k in spec.keys()]}')
"
```

Se `manager=argocd-controller op=Apply` aparecer com campos como `persistentVolumeClaimRetentionPolicy`, `podManagementPolicy`, etc., o `ignoreDifferences` será ignorado.

**Solução — recriar o StatefulSet sem perda de dados:**
```bash
# 1. Pausar selfHeal
kubectl patch application zabbix -n platform-argocd --type=merge \
  -p '{"spec":{"syncPolicy":{"automated":{"selfHeal":false}}}}'

# 2. Deletar StatefulSet preservando pod e PVC
kubectl delete statefulset zabbix-postgresql -n zabbix --cascade=orphan

# 3. Reativar selfHeal — ArgoCD recria o StatefulSet limpo
kubectl patch application zabbix -n platform-argocd --type=merge \
  -p '{"spec":{"syncPolicy":{"automated":{"selfHeal":true}}}}'
kubectl annotate application zabbix -n platform-argocd argocd.argoproj.io/refresh=hard --overwrite
```

> O pod e o PVC (`postgresql-data-zabbix-postgresql-0`) são preservados. Sem perda de dados.

---

## IA / LLM no Cluster

Opções para rodar modelos de IA localmente:

### 1. Ollama (recomendado para iniciar)
```yaml
# Helm chart disponível: ollama/ollama
deploy:
  image: ollama/ollama:latest
  resources:
    requests:
      memory: "4Gi"
      cpu: "2"
    limits:
      memory: "8Gi"
      cpu: "4"
  nodeSelector:
    kubernetes.io/hostname: rke2-worker-01  # GPU node preferencial
```
**Modelos suportados:** llama3, mistral, codellama, etc.
**Persistência:** PVC para ~/.ollama/models

### 2. LocalAI (API OpenAI-compatible)
- Drop-in replacement para API da OpenAI
- Suporta gguf, onnx, outros formatos
- Ideal para integrar com aplicativos existentes

### 3. vLLM (alta performance)
- Otimizado para throughput
- Suporta múltiplos GPUs
- Batching eficiente

### Requisitos de Hardware
| Config | Mínimo | Recomendado |
|---|---|---|
| CPU | 4 cores | 8+ cores |
| RAM | 8 GB | 16+ GB |
| GPU | Opcional | NVIDIA RTX 3060+ (12GB VRAM) |
| Storage | 20 GB | 100+ GB SSD |

### Passos para Implementar
1. **Verificar GPU:** `lspci | grep -i nvidia`
2. **Instalar NVIDIA Operator:** via Helm
3. **Deploy Ollama:** com nodeSelector para node com GPU
4. **Expor via Ingress:** ai.wccosta.com.br
5. **Integrar com apps:** via service `ollama:11434`
