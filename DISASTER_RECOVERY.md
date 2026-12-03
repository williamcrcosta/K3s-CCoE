# Disaster Recovery — RKE2 Homelab

Plano completo para reconstruir o cluster RKE2 do zero ou recuperar de falhas.

> **Histórico:** este DR foi atualizado para refletir a migração K3s → RKE2. O DR antigo do K3s permanece no histórico do Git (`git log`).

---

## Cenários

| Cenário | Tempo Estimado | Dificuldade |
|---|---|---|
| Pod/Deployment com problema | < 5 min | Baixa |
| Node reiniciado | < 10 min | Baixa |
| PVC corrompido | 15–30 min | Média |
| Perda do node worker | 20–40 min | Média |
| Perda do node control plane | 1–2h | Alta |
| Reconstrução completa do zero | 2–4h | Alta |

---

## Configuração base do kubectl

Em qualquer node RKE2:

```bash
export PATH=$PATH:/var/lib/rancher/rke2/bin
export KUBECONFIG=/etc/rancher/rke2/rke2.yaml
```

> Adicionar ao `~/.bashrc` para persistir.

---

## Cenário 1 — Node Reiniciado (mais comum)

Após ligar as VMs, o cluster sobe automaticamente. Aguarde ~3 minutos e verifique:

```bash
~/cluster-health.sh
```

Teste também as URLs de outra máquina usando o DNS normal. Se a porta 443 recusar conexão, compare o IP resolvido com o nó que executa o Ingress NGINX. Consulte o [incidente de 21/11/2026](docs/incidentes/2026-11-21-ingress-apos-upgrade-rke2.md).

Se algum app estiver `Degraded`, force o sync:

```bash
kubectl annotate application <app> -n platform-argocd argocd.argoproj.io/refresh=hard --overwrite
```

Se o Longhorn tiver volumes `degraded` (normal após reboot, aguarda réplicas):

```bash
kubectl get volumes.longhorn.io -n longhorn-system
# Aguarda todos ficarem "healthy" — pode levar 5-10 minutos
```

---

## Cenário 2 — Perda do Node Worker (rke2-worker-01 / 192.168.50.21)

### Impacto

- O único Ingress NGINX roda na worker. A perda da VM interrompe o acesso por esse ingress.
- O taint `NoSchedule` do control plane restringe o reagendamento de pods sem a tolerância correspondente.
- Em 21/11/2026, as réplicas dos dois volumes ativos Longhorn estavam no mesmo disco da worker. Confira a distribuição atual e a disponibilidade dos backups para definir a recuperação.

### Recuperação

1. **Reinstalar Rocky Linux 9.8** na VM
2. **Preparar a VM:**

```bash
# Desabilitar swap
swapoff -a
sed -i '/swap/d' /etc/fstab

# Instalar dependências (Longhorn requer iscsi)
dnf install -y curl wget iscsi-initiator-utils nfs-utils
systemctl enable iscsid --now

# Configurar hostname
hostnamectl set-hostname rke2-worker-01
```

3. **Obter token do control plane:**

```bash
cat /var/lib/rancher/rke2/server/node-token  # rodar no rke2-cp-01
```

4. **Instalar RKE2 agent no novo worker:**

```bash
mkdir -p /etc/rancher/rke2
cat > /etc/rancher/rke2/config.yaml << 'RKE2CONF'
server: https://192.168.50.20:9345
token: <TOKEN_DO_PASSO_ANTERIOR>
node-name: rke2-worker-01
node-label:
  - "node.longhorn.io/create-default-disk=true"
RKE2CONF

curl -sfL https://get.rke2.io | INSTALL_RKE2_TYPE="agent" sh -
systemctl enable rke2-agent --now
```

5. **Verificar que o node entrou no cluster:**

```bash
kubectl get nodes
```

6. **Reinstalar Zabbix Agent:**

```bash
# No novo worker (Rocky Linux 9 / RHEL 9)
rpm -Uvh https://repo.zabbix.com/zabbix/7.0/rhel/9/x86_64/zabbix-release-7.0-2.el9.noarch.rpm
dnf install -y zabbix-agent2

# Configurar
cat > /etc/zabbix/zabbix_agent2.conf << 'ZCONF'
Server=192.168.50.20,192.168.50.21,10.42.0.0/16
ServerActive=192.168.50.20:30081
Hostname=rke2-worker-01
ZCONF

systemctl enable --now zabbix-agent2
```

7. Longhorn vai replicar os volumes automaticamente para o novo node.

---

## Cenário 3 — Perda do Node Control Plane (rke2-cp-01 / 192.168.50.20)

> ⚠️ Este é o cenário mais crítico. O Git é a fonte da verdade — tudo é recuperável.

### Pré-requisitos para recuperação

- Acesso ao repositório Git: `https://github.com/williamcrcosta/K3s-CCoE`
- Backup do token RKE2 (se disponível): `/var/lib/rancher/rke2/server/node-token`
- Backup dos Sealed Secrets keys (se disponível): ver seção abaixo

### Passo a Passo — Reconstrução do Control Plane

#### 1. Preparar a VM

```bash
# Rocky Linux 9.8 limpo
# Configurar IP estático: 192.168.50.20
# Hostname: rke2-cp-01
hostnamectl set-hostname rke2-cp-01

# Desabilitar swap
swapoff -a
sed -i '/swap/d' /etc/fstab

# Instalar dependências
dnf install -y curl wget iscsi-initiator-utils nfs-utils
systemctl enable iscsid --now
```

#### 2. Instalar RKE2

```bash
mkdir -p /etc/rancher/rke2
cat > /etc/rancher/rke2/config.yaml << 'RKE2CONF'
node-name: rke2-cp-01
cni: canal
tls-san:
  - 192.168.50.20
  - rke2-cp-01
  - rke2-cp-01.wcrpc.lan
disable:
  - rke2-ingress-nginx
cluster-cidr: 10.42.0.0/16
service-cidr: 10.43.0.0/16
RKE2CONF

curl -sfL https://get.rke2.io | sh -
systemctl enable rke2-server --now

# Aguardar node ficar Ready
export PATH=$PATH:/var/lib/rancher/rke2/bin
export KUBECONFIG=/etc/rancher/rke2/rke2.yaml
kubectl get nodes
```

> **Nota:** O NGINX Ingress Controller é desabilitado no install pois é gerenciado pelo RKE2 built-in. Não precisa desabilitar no RKE2; o control plane já vem com ele. Se quiser desabilitar, mantenha a linha `disable: rke2-ingress-nginx` e instale via Helm.

#### 3. Instalar ArgoCD

```bash
kubectl create namespace platform-argocd
kubectl apply -n platform-argocd \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/v3.3.1/manifests/install.yaml

# Aguardar pods ficarem Running
kubectl wait --for=condition=available deployment/argocd-server \
  -n platform-argocd --timeout=120s
```

#### 4. Aplicar Root App (App of Apps)

```bash
kubectl apply -f https://raw.githubusercontent.com/williamcrcosta/K3s-CCoE/main/clusters/homelab/root.yml
```

O ArgoCD vai:
- Criar todos os namespaces
- Instalar Longhorn, cert-manager, Sealed Secrets
- Instalar Technitium, Monitoring, Zabbix, K8s Dashboard
- Aplicar todos os ingresses e configurações

#### 5. Aguardar sincronização

```bash
# Acompanhar progresso (pode levar 10-20 minutos)
kubectl get applications -n platform-argocd -w
```

#### 6. Restaurar Sealed Secrets Keys (se perdeu o control plane)

> Se não tiver backup das keys, os Sealed Secrets existentes **não funcionarão**.
> Será necessário recriar os secrets e resselar.

```bash
# Se tiver backup das keys:
kubectl apply -f sealed-secrets-keys-backup.yaml

# Restartar o controller para carregar as novas keys
kubectl rollout restart deployment/sealed-secrets-controller -n kube-system
```

#### 7. Restaurar dados do Zabbix (se necessário)

```bash
# Copiar backup para o pod
kubectl cp /home/william/zabbix_final_backup_<DATA>.sql \
  zabbix/zabbix-postgresql-0:/tmp/restore.sql

# Dropar schema e restaurar
kubectl exec -n zabbix zabbix-postgresql-0 -- \
  psql -U zabbix -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"

kubectl exec -n zabbix zabbix-postgresql-0 -- \
  psql -U zabbix -d zabbix -f /tmp/restore.sql

# Scale up dos serviços
kubectl scale deployment zabbix-zabbix-server zabbix-zabbix-web -n zabbix --replicas=1
```

#### 8. Reconectar worker ao novo control plane

```bash
# No rke2-cp-01 — obter token
ssh rke2-cp-01 "cat /var/lib/rancher/rke2/server/node-token"

# No rke2-worker-01 — atualizar config e reiniciar agent
# Editar /etc/rancher/rke2/config.yaml com novo token se necessário
systemctl restart rke2-agent
```

---

## Cenário 4 — Reconstrução Completa do Zero (ambos os nodes)

Seguir o **Cenário 3** para o control plane, depois o **Cenário 2** para o worker.

### Ordem de instalação

1. rke2-cp-01 — Rocky Linux 9.8 + RKE2 server
2. rke2-worker-01 — Rocky Linux 9.8 + RKE2 agent
3. ArgoCD no rke2-cp-01
4. Root App → tudo sobe automaticamente

---

## Cenário 5 — Restore de etcd (RKE2)

Se o control plane falhar por corrupção de etcd, use o snapshot nativo do RKE2:

```bash
# Listar snapshots disponíveis
rke2 etcd-snapshot ls

# Restaurar a partir de um snapshot (precisa parar o rke2-server)
systemctl stop rke2-server
rke2 etcd-snapshot restore --snapshot-name <NOME_DO_SNAPSHOT>

# Reiniciar o serviço
systemctl start rke2-server
```

> ⚠️ O restore de etcd deve ser feito com cuidado. Sempre testar em ambiente não produtivo primeiro.

### Backup etcd agendado

```bash
# Crontab no rke2-cp-01 — snapshot diário às 02:00
0 2 * * * /usr/local/bin/rke2 etcd-snapshot save \
  --name "daily-$(date +\%Y\%m\%d)" \
  --dir /var/lib/rancher/rke2/server/db/snapshots
```

---

## Backups Importantes

### Onde estão os backups

```
/home/william/zabbix_final_backup_<DATA>.sql   ← Dados do Zabbix
/home/william/grafana_backup_<DATA>.tar.gz     ← Dados do Grafana
/var/lib/rancher/rke2/server/db/snapshots/    ← Snapshots etcd (RKE2)
```

### Fazer backup manual do Zabbix

```bash
kubectl exec -n zabbix zabbix-postgresql-0 -- \
  pg_dump -U zabbix zabbix > /home/william/zabbix_backup_$(date +%Y%m%d_%H%M%S).sql
```

### Fazer backup manual do Grafana

```bash
kubectl exec -n monitoring deployment/monitoring-grafana -c grafana -- \
  tar czf - /var/lib/grafana > /home/william/grafana_backup_$(date +%Y%m%d_%H%M%S).tar.gz
```

### Backup manual do etcd

```bash
rke2 etcd-snapshot save --name "manual-$(date +%Y%m%d_%H%M%S)"
```

### Dependência crítica: vzdump → desktop (CIFS) — 2026-11-10

As storages `backup-*` do PVE são **CIFS no desktop Windows** (192.168.50.9, share `PVE-BACKUP`). O desktop dorme ~00:00–07:30 — nesse período:

- Storages ficam offline → jobs vzdump falham com `storage ... is not online`
- API do PVE enforca em chamadas de storage → `pve-exporter` (porta 9221) estoura scrape_timeout → lacuna de métricas no Grafana
- **Mitigações aplicadas:** `repeat-missed=1` nos 5 jobs (cobre só missed start, não falha pós-start); `qm set 501 --agent enabled=1,freeze-fs=0` (fsfreeze falhava no CSI globalmount do Longhorn)
- **Pendente:** WoL pve→desktop ~17:50 para garantir share acordado na janela de backup; ou PBS dedicado 24/7
- Em DR: restaurações a partir desses backups exigem o desktop LIGADO — avaliar cópia dos `.vma.zst` mais recentes pra storage independente

### Chaves do Sealed Secrets (CRÍTICO — guardar em local seguro)

```bash
# Exportar chaves
kubectl get secret -n kube-system \
  -l sealedsecrets.bitnami.com/sealed-secrets-key \
  -o yaml > sealed-secrets-keys-backup.yaml

# ⚠️ NUNCA commitar esse arquivo no Git
# Guardar em cofre de senhas ou storage externo seguro
```

---

## Referências Rápidas

### Comandos úteis pós-reboot

```bash
# Status geral
~/cluster-health.sh

# Forçar sync de todos os apps
for app in $(kubectl get applications -n platform-argocd -o name); do
  kubectl annotate $app -n platform-argocd argocd.argoproj.io/refresh=hard --overwrite
done

# Ver eventos recentes com problema
kubectl get events -A --sort-by='.lastTimestamp' | grep -i "warning\|error" | tail -20
```

### Longhorn — comandos úteis

```bash
# Ver estado dos volumes
kubectl get volumes.longhorn.io -n longhorn-system

# Ver espaço disponível por node
kubectl get nodes.longhorn.io -n longhorn-system

# Acesso à UI
https://longhorn.wcrpc.lan
```

### RKE2 — comandos úteis

```bash
# Status do serviço CP
systemctl status rke2-server

# Status do serviço Worker
systemctl status rke2-agent

# Logs CP
journalctl -u rke2-server -f

# Snapshot etcd
rke2 etcd-snapshot save --name "manual-$(date +%Y%m%d-%H%M%S)"

# Listar snapshots
rke2 etcd-snapshot ls
```

---

## Cenário 6 — Corrupção de disco VM após shutdown inesperado do Proxmox

> **Ocorrência:** 2026-07-30 — Proxmox travou e foi desligado no "dedão". Worker `rke2-worker-01` entrou em emergency mode com erro `/dev/sda: Can't open blockdev`.

### Sintomas

- VM em boot loop no emergency mode
- Mensagem repetitiva: `You are in emergency mode`
- Erro no kernel: `/dev/sda: Can't open blockdev`
- Node aparece como `NotReady` no cluster

### Procedimento de Recuperação

**1. Acessar o console da VM pelo Proxmox e entrar com senha root**

**2. Corrigir partição FAT32 (EFI/boot — `/dev/sda1`):**
```bash
fsck -y /dev/sda1
# Saída esperada: "Filesystem was changed" — OK
```

**3. Corrigir partição XFS (root — `/dev/sda2`):**
```bash
# XFS usa xfs_repair, não fsck
xfs_repair /dev/sda2
# Se der erro "mounted filesystem", significa que já está montado e OK
# Fatal error "couldn't initialize XFS library" no emergency mode é normal — ignorar
```

**4. Reiniciar:**
```bash
systemctl reboot
```

**5. Verificar que o node voltou ao cluster:**
```bash
/var/lib/rancher/rke2/bin/kubectl --kubeconfig /etc/rancher/rke2/rke2.yaml get nodes
```

**6. Aguardar Longhorn remontar volumes (~2-3 min) e verificar pods:**
```bash
/var/lib/rancher/rke2/bin/kubectl --kubeconfig /etc/rancher/rke2/rke2.yaml get pods -A | grep -v "Running\|Completed"
```

### Avisos normais no boot (inofensivos)
- `evm: overlay not supported`
- `WireGuard TECH PREVIEW: WireGuard may not be fully supported`
- `Warning: Deprecated Driver is detected: ip_set`

---

## Cenário 7 — ArgoCD: erro `resourceVersion: Invalid value: 0`

> **Ocorrência:** 2026-07-30 — Após editar Application via `kubectl replace`, o ArgoCD ficou em loop de falha ao tentar sincronizar.

### Sintoma
```
applications.argoproj.io "zabbix" is invalid: metadata.resourceVersion: Invalid value: 0: must be specified for an update
```

### Causa
O `kubectl replace` substitui o `last-applied-configuration`, corrompendo o mecanismo de patch do ArgoCD.

### Fix
Usar **server-side apply** para restaurar o estado correto:
```bash
kubectl --kubeconfig /etc/rancher/rke2/rke2.yaml \
  apply --server-side --force-conflicts \
  -f clusters/homelab/apps/<arquivo>.yaml
```

### Prevenção
> **Nunca usar `kubectl replace` em recursos gerenciados pelo ArgoCD.**
> Sempre editar via Git + push. Se necessário editar direto, usar `kubectl patch` ou `kubectl apply`.

---

## Cenário 8 — Zabbix: "server is not running" após redeploy

> **Ocorrência:** 2026-07-30 — Após sync do ArgoCD, frontend do Zabbix exibia "Zabbix server is not running".

### Causa
O `zabbix.conf.php` lê a variável de ambiente `ZBX_SERVER_HOST` para saber onde está o server.
Se o `extraEnv` não estiver definido nos values do Helm, essa variável fica ausente.

### Configuração obrigatória no `zabbix.yaml`
```yaml
zabbixWeb:
  enabled: true                          # obrigatório — evita nil pointer no Helm template
  zabbixServerHost: zabbix-zabbix-server
  zabbixServerPort: 10051
  extraEnv:
    - name: ZBX_SERVER_HOST              # obrigatório — lido pelo zabbix.conf.php
      value: zabbix-zabbix-server
    - name: ZBX_SERVER_PORT
      value: "10051"
```

### Fix rápido (sem alterar Git)
```bash
kubectl rollout restart deployment/zabbix-zabbix-web -n zabbix
# Verificar env
kubectl exec -n zabbix deployment/zabbix-zabbix-web -- env | grep ZBX_SERVER
```


---

## Cenario 9 - Resetar senha do Grafana (admin)

> **Ocorrencia:** 2026-08-02 - Necessidade de trocar a senha padrao do Grafana de forma GitOps-friendly.

### Causa raiz importante
O Grafana usa banco **SQLite persistente** (`persistence.enabled: true`). A env var
`GF_SECURITY_ADMIN_PASSWORD` (seja via `adminPassword` direto ou via `admin.existingSecret`)
**so e aplicada na criacao inicial do banco**. Se o usuario `admin` ja existe no banco,
alterar o secret/env var **nao muda a senha ja persistida**. E necessario resetar via
`grafana-cli` diretamente no pod.

### Passo 1 - Criar o SealedSecret com a senha desejada
```bash
KUBECONFIG=/etc/rancher/rke2/rke2.yaml kubectl create secret generic grafana-admin-credentials \
  --from-literal=admin-user=admin \
  --from-literal='admin-password=SUA_SENHA_AQUI' \
  --namespace monitoring --dry-run=client -o yaml | \
  KUBECONFIG=/etc/rancher/rke2/rke2.yaml kubeseal \
    --controller-name sealed-secrets-controller \
    --controller-namespace kube-system \
    --format yaml > infra/monitoring-secrets/grafana-secret.yaml
```

> Cuidado com caracteres especiais (`!`, `&`) na senha - use aspas simples no `--from-literal`.

### Passo 2 - Referenciar o secret no Helm values (`clusters/homelab/apps/monitoring.yaml`)
```yaml
grafana:
  admin:
    existingSecret: grafana-admin-credentials
    userKey: admin-user
    passwordKey: admin-password
```

> `infra/monitoring-secrets/` tem seu proprio `kustomization.yaml` e e referenciado como
> diretorio em `clusters/homelab/kustomization.yaml`.
> **Nao** referencie arquivos individuais fora do diretorio raiz do kustomize - o Kustomize
> bloqueia isso por seguranca (`accumulating resources ... security; file is not in or below`).
> Sempre crie um subdiretorio com seu proprio `kustomization.yaml`.

### Passo 3 - Commit e sync
```bash
git add clusters/homelab/apps/monitoring.yaml infra/monitoring-secrets/
git commit -m "fix: update grafana admin credentials"
git push origin main
kubectl annotate application root-homelab -n platform-argocd argocd.argoproj.io/refresh=hard --overwrite
```

### Passo 4 - Resetar a senha no banco (OBRIGATORIO se o secret ja existia antes)
```bash
kubectl exec -n monitoring deployment/monitoring-grafana -c grafana -- \
  grafana-cli admin reset-admin-password 'SUA_SENHA_AQUI'
```
Saida esperada: `Admin password changed successfully`

### Verificacao
```bash
kubectl exec -n monitoring deployment/monitoring-grafana -c grafana -- env | grep GF_SECURITY
```
Login em `https://grafana.wcrpc.lan` com `admin` / `SUA_SENHA_AQUI`.


---

## Cenario 10 - Configurar monitoramento do Proxmox VE (pve-exporter)

> **Ocorrencia:** 2026-08-02/03 - Adicao de monitoramento detalhado do Proxmox no Grafana.

### Visao geral
O Proxmox e monitorado via **Zabbix** (template `Proxmox VE by HTTP`) para infra geral,
mas para um dashboard rico no Grafana (VMs, LXC, ZFS, sensores, PSI pressure, etc) usamos
o exporter Prometheus **`bigtcze/pve-exporter`** (Go), instalado diretamente no host Proxmox.

> **Atencao:** existe tambem o pacote Python `prometheus-pve-exporter` (znerol), mas ele usa
> nomenclatura de metricas diferente (`pve_up`, `pve_cpu_usage_ratio`, label `id=`) e
> **nao e compativel** com o dashboard `24550-proxmox-ve-pve-exporter` do Grafana. O dashboard
> exige `bigtcze/pve-exporter`, que expoe metricas como `pve_node_up`, `pve_node_cpu_load`
> (label `node=`).

### Passo 1 - Criar role, user e token de API no Proxmox (somente leitura)
```bash
ssh root@192.168.50.250

# nome do role NAO pode comecar com "PVE" (namespace reservado)
pveum role add ExporterRole -privs 'VM.Audit,Datastore.Audit,Sys.Audit'
pveum user add pve-exporter@pve --comment 'Prometheus PVE Exporter'
pveum aclmod / -user pve-exporter@pve -role ExporterRole
pveum user token add pve-exporter@pve monitoring --privsep 0
# copiar o "value" (token secret) retornado
```

### Passo 2 - Instalar o binario `bigtcze/pve-exporter`
```bash
useradd --system --no-create-home --shell /usr/sbin/nologin pve-exporter
wget -qO /usr/local/bin/pve-exporter \
  https://github.com/bigtcze/pve-exporter/releases/latest/download/pve-exporter-linux-amd64
chmod +x /usr/local/bin/pve-exporter
```

### Passo 3 - Configurar
```bash
mkdir -p /etc/pve-exporter
cat > /etc/pve-exporter/config.yml << 'EOF'
proxmox:
  host: "localhost"
  port: 8006
  token_id: "pve-exporter@pve!monitoring"
  token_secret: "SEU_TOKEN_AQUI"
  insecure_skip_verify: true
server:
  listen_address: ":9221"
  metrics_path: "/metrics"
EOF
chown root:pve-exporter /etc/pve-exporter/config.yml
chmod 640 /etc/pve-exporter/config.yml
```

### Passo 4 - Servico systemd
```bash
cat > /etc/systemd/system/pve-exporter.service << 'EOF'
[Unit]
Description=Proxmox VE Exporter for Prometheus
Documentation=https://github.com/bigtcze/pve-exporter
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=pve-exporter
Group=pve-exporter
ExecStart=/usr/local/bin/pve-exporter -config /etc/pve-exporter/config.yml
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now pve-exporter
```

### Passo 5 - Scrape config no Prometheus (GitOps)
Em `clusters/homelab/apps/monitoring.yaml` (dentro de `prometheus.prometheusSpec`):
```yaml
additionalScrapeConfigs:
  - job_name: proxmox-pve
    static_configs:
      - targets:
          - 192.168.50.250:9221
    metrics_path: /metrics
```
Commit + push + `kubectl annotate application monitoring -n platform-argocd argocd.argoproj.io/refresh=hard --overwrite`.

### Passo 6 - Dashboard Grafana persistido via ConfigMap (GitOps)
O dashboard `24550 - Proxmox VE - pve-exporter` foi customizado (fix de queries + paineis extras)
e salvo como ConfigMap em `infra/monitoring-dashboards/grafana-dashboard-proxmox-pve-exporter.yaml`,
com label `grafana_dashboard: "1"` — o sidecar `grafana-sc-dashboard` (ja incluso no
kube-prometheus-stack) carrega automaticamente.

Para exportar o dashboard atual do Grafana e atualizar o ConfigMap:
```bash
GRAFANA_POD=$(kubectl get pod -n monitoring -l app.kubernetes.io/name=grafana -o jsonpath='{.items[0].metadata.name}')
kubectl exec -n monitoring deployment/monitoring-grafana -c grafana -- \
  wget -qO- --header="Authorization: Basic $(echo -n 'admin:SENHA' | base64)" \
  http://localhost:3000/api/dashboards/uid/pve-exporter > /tmp/dash.json
# extrair campo .dashboard, remover .id, colocar em data['proxmox-pve-exporter.json'] do ConfigMap
```

### Paineis sem dados (limitacao do exporter)
O `bigtcze/pve-exporter` usa apenas a API REST do Proxmox — **nao coleta SMART nem sensores
de hardware reais** (precisaria de acesso root a `/dev/sdX` e `lm-sensors` no host). Os paineis
de **ZFS Pool Health/Fragmentation**, **Disk SMART/Temperature/Health**, e **Fan Speeds**
ficam com "No data" propositalmente — nao ha exporter adicional configurado para isso (nao
prioritario neste momento).

### Verificacao
```bash
curl -s "http://192.168.50.250:9221/metrics" | grep pve_node_up
# No Prometheus:
kubectl exec -n monitoring prometheus-monitoring-kube-prometheus-prometheus-0 -c prometheus -- \
  wget -qO- 'http://localhost:9090/api/v1/query?query=pve_node_up'

---

## Cenario 11 - Grafana em CrashLoopBackOff por volume Longhorn read-only

> **Ocorrencia:** 2026-09-15 - Grafana entrou em CrashLoopBackOff com `disk I/O error: read-only file system` no SQLite.

### Sintomas

- Pod `monitoring-grafana` com `RESTARTS` alto
- Logs: `Error: ✗ disk I/O error: read-only file system`
- `dmesg` no worker: `EXT4-fs (sdg): Remounting filesystem read-only` e `Detected aborted journal`
- Volume Longhorn fica `attached`, mas o container morre

### Causa raiz

O filesystem `ext4` do volume Longhorn do Grafana foi corrompido (`aborted journal`), provavelmente por desconexao nao limpa. O kernel remonta o volume como read-only para proteger os dados. O Grafana, usando SQLite em `/var/lib/grafana/grafana.db`, nao consegue escrever e morre.

### Procedimento de recuperacao

1. **Verificar os logs do Grafana:**
```bash
kubectl logs -n monitoring <POD_GRAFANA> -c grafana --previous
```

2. **Verificar dmesg no worker:**
```bash
dmesg -T | grep -i "remount\|I/O error\|ext4.*error"
```

3. **Pausar o auto-sync do ArgoCD (para evitar que ele reponha o Grafana):**
```bash
kubectl -n platform-argocd patch application monitoring --type=json -p '[{"op": "remove", "path": "/spec/syncPolicy"}]'
```

4. **Escalar o Grafana para 0:**
```bash
kubectl scale deployment monitoring-grafana -n monitoring --replicas=0
```

5. **Esperar o volume ficar detached e anexar ao worker:**
```bash
kubectl -n longhorn-system patch volume <VOLUME_NAME> --type=merge -p '{"spec":{"nodeID":"rke2-worker-01"}}'
```

6. **No worker, corrigir o filesystem:**
```bash
ssh rke2-worker-01
fsck -y /dev/longhorn/<VOLUME_NAME>
```

7. **Desanexar o volume e subir o Grafana:**
```bash
kubectl -n longhorn-system patch volume <VOLUME_NAME> --type=merge -p '{"spec":{"nodeID":""}}'
kubectl scale deployment monitoring-grafana -n monitoring --replicas=1
```

### Prevencao

- Migrar o Grafana de SQLite para banco de dados externo (PostgreSQL)
- Monitorar volumes Longhorn com alertas
- Manter backups testados dos volumes

---

## Cenario 12 - Banco de dados compartilhado em VM (rke2-pgdb)

> **Evolucao:** 2026-09-15 - Criacao de uma VM dedicada com PostgreSQL 16 para centralizar dados do Grafana, Zabbix e futuros apps.

### Arquitetura

| Recurso | Valor |
|---|---|
| Hostname | `rke2-pgdb` |
| IP | `192.168.50.30` |
| Proxmox VM ID | `502` |
| SO | Rocky Linux 9.8 |
| Banco | PostgreSQL 16 |
| vCPUs | 2 |
| RAM | 4 GB |
| Disco | 50 GB |
| Databases | `grafana`, `zabbix`, `keycloak` |
| Backup | `/opt/postgres-backup/` diario via cron |

### Criacao da VM (referencia)

```bash
qm create 502 \
  --name db-shared \
  --memory 4096 \
  --cores 2 \
  --sockets 1 \
  --cpu host \
  --bios ovmf \
  --machine q35 \
  --scsihw virtio-scsi-single \
  --net0 virtio,bridge=vmbr0,firewall=0 \
  --scsi0 local-lvm:50 \
  --efidisk0 local-lvm:4 \
  --ostype l26 \
  --onboot 1

qm set 502 --ide2 local:iso/Rocky-9.8-x86_64-minimal.iso,media=cdrom
qm set 502 --boot "order=ide2;scsi0"
qm start 502
```

### Acesso ao banco

```bash
psql -h 192.168.50.30 -U grafana -d grafana
psql -h 192.168.50.30 -U zabbix -d zabbix
psql -h 192.168.50.30 -U keycloak -d keycloak
```

### Monitoramento da VM de banco

| Serviço | Porta | Objetivo |
|---|---|---|
| `qemu-guest-agent` | — | Integração com Proxmox |
| `zabbix-agent2` | 10050 | SO e PostgreSQL para Zabbix |
| `node_exporter` | 9100 | Métricas de SO para Prometheus |
| `postgres_exporter` | 9187 | Métricas detalhadas do PostgreSQL para Prometheus |

Comandos de instalação na VM:

```bash
# qemu-guest-agent
dnf install -y qemu-guest-agent
systemctl enable --now qemu-guest-agent

# Zabbix Agent 2 + plugin PostgreSQL
rpm -Uvh https://repo.zabbix.com/zabbix/7.0/rhel/9/x86_64/zabbix-release-7.0-2.el9.noarch.rpm
dnf install -y zabbix-agent2 zabbix-agent2-plugin-postgresql

cat > /etc/zabbix/zabbix_agent2.conf << 'ZCONF'
PidFile=/run/zabbix/zabbix_agent2.pid
LogFile=/var/log/zabbix/zabbix_agent2.log
LogFileSize=0
Server=192.168.50.20,192.168.50.0/24,10.42.0.0/16
ServerActive=192.168.50.20:30051
Hostname=rke2-pgdb
HostMetadata=Linux VM PostgreSQL rke2-pgdb
Include=/etc/zabbix/zabbix_agent2.d/*.conf
Include=/etc/zabbix/zabbix_agent2.d/plugins.d/*.conf
ZCONF

cat > /etc/zabbix/zabbix_agent2.d/plugins.d/postgresql.sessions.conf << 'PCONF'
Plugins.PostgreSQL.Sessions.local.Uri=tcp://127.0.0.1:5432
Plugins.PostgreSQL.Sessions.local.User=zbx_monitor
Plugins.PostgreSQL.Sessions.local.Password=SENHA_ZBX_MONITOR
Plugins.PostgreSQL.Sessions.local.Database=postgres
PCONF

systemctl enable --now zabbix-agent2

# Node Exporter
cd /tmp
wget https://github.com/prometheus/node_exporter/releases/download/v1.9.1/node_exporter-1.9.1.linux-amd64.tar.gz
tar -xzf node_exporter-1.9.1.linux-amd64.tar.gz
cp node_exporter-1.9.1.linux-amd64/node_exporter /usr/local/bin/
useradd --no-create-home --shell /bin/false node_exporter

cat > /etc/systemd/system/node_exporter.service << 'NCONF'
[Unit]
Description=Prometheus Node Exporter
After=network.target

[Service]
User=node_exporter
Group=node_exporter
ExecStart=/usr/local/bin/node_exporter
Restart=always

[Install]
WantedBy=multi-user.target
NCONF

systemctl daemon-reload
systemctl enable --now node_exporter

# PostgreSQL Exporter
sudo -u postgres psql -c "CREATE USER postgres_exporter WITH PASSWORD 'SENHA_EXPORTER';"
sudo -u postgres psql -c "GRANT pg_monitor TO postgres_exporter;"

cd /tmp
wget https://github.com/prometheus-community/postgres_exporter/releases/download/v0.16.0/postgres_exporter-0.16.0.linux-amd64.tar.gz
tar -xzf postgres_exporter-0.16.0.linux-amd64.tar.gz
cp postgres_exporter-0.16.0.linux-amd64/postgres_exporter /usr/local/bin/
useradd --no-create-home --shell /bin/false postgres_exporter

cat > /etc/default/postgres_exporter << 'PECONF'
DATA_SOURCE_NAME=postgresql://postgres_exporter:SENHA_EXPORTER@127.0.0.1:5432/postgres?sslmode=disable
PECONF

cat > /etc/systemd/system/postgres_exporter.service << 'PEUNIT'
[Unit]
Description=Prometheus PostgreSQL Exporter
After=network.target

[Service]
User=postgres_exporter
Group=postgres_exporter
EnvironmentFile=/etc/default/postgres_exporter
ExecStart=/usr/local/bin/postgres_exporter
Restart=always

[Install]
WantedBy=multi-user.target
PEUNIT

systemctl daemon-reload
systemctl enable --now postgres_exporter

# Firewall
firewall-cmd --permanent --add-port=10050/tcp
firewall-cmd --permanent --add-port=9100/tcp
firewall-cmd --permanent --add-port=9187/tcp
firewall-cmd --reload
```

### Backup manual

```bash
pg_dump -h 192.168.50.30 -U grafana -d grafana > grafana-backup.sql
pg_dump -h 192.168.50.30 -U zabbix -d zabbix > zabbix-backup.sql
pg_dump -h 192.168.50.30 -U keycloak -d keycloak > keycloak-backup.sql
```

### Status

> **Concluído:** Grafana conectado ao PostgreSQL em `rke2-pgdb` via ArgoCD. Migração do SQLite (`grafana.db`) para PostgreSQL concluída com sucesso. Zabbix ainda pendente.

### Migração Grafana SQLite → PostgreSQL

1. **Copiar o banco SQLite do pod Grafana:**
```bash
POD=$(kubectl get pod -n monitoring -l app.kubernetes.io/name=grafana -o jsonpath='{.items[0].metadata.name}')
kubectl cp -n monitoring -c grafana $POD:/var/lib/grafana/grafana.db /tmp/grafana.db
scp /tmp/grafana.db root@192.168.50.30:/tmp/
```

2. **Executar a migração com `pgloader` na VM `rke2-pgdb`:**
```bash
PGPASSWORD='SENHA_GRAFANA' pgloader sqlite:///tmp/grafana.db postgresql://grafana@localhost/grafana
```

3. **Problemas conhecidos do `pgloader` e correções:**
- O `pgloader` converte colunas booleanas do SQLite para `bigint`, gerando erros como:
  - `pq: operator does not exist: bigint = boolean`
  - `pq: invalid input syntax for type bigint: "false"`
- Colunas afetadas com nomes `is_*`, `has_*`, `enabled`, `disabled`, `active`, etc. devem ser convertidas para `boolean`.
- As colunas `alert_configuration.default`, `alert_configuration_history.default` e `alert_configuration_history.last_applied` são **timestamps** (`bigint`) e **não** devem ser convertidas para `boolean`.
- Script de correção de colunas booleanas:
```sql
DO $$
DECLARE
    r record;
    def text;
BEGIN
    FOR r IN
        SELECT table_name, column_name
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND data_type = 'bigint'
          AND (
              column_name LIKE 'is_%'
              OR column_name LIKE 'has_%'
              OR column_name IN (
                  'enabled','disabled','active','deleted','verified','visible',
                  'external','pinned','hidden','reminder','silenced','prunable',
                  'revoked','readonly','read_only','with_credentials','basic_auth',
                  'auth_token_seen','email_sent','time_selection_enabled',
                  'annotations_enabled','provisioning','provisioned','is_deleted'
              )
          )
    LOOP
        SELECT column_default INTO def
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = r.table_name
          AND column_name = r.column_name;

        IF def IS NOT NULL THEN
            EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN %I DROP DEFAULT;',
                'public', r.table_name, r.column_name);
        END IF;

        EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN %I TYPE boolean USING (%I::int::boolean);',
            'public', r.table_name, r.column_name, r.column_name);

        EXECUTE format('ALTER TABLE %I.%I ALTER COLUMN %I SET DEFAULT false;',
            'public', r.table_name, r.column_name);
    END LOOP;
END $$;
```
- Reverter colunas de timestamp corrigidas indevidamente:
```sql
ALTER TABLE alert_configuration ALTER COLUMN "default" DROP DEFAULT;
ALTER TABLE alert_configuration ALTER COLUMN "default" TYPE bigint USING (CASE WHEN "default" THEN 1 ELSE 0 END);
ALTER TABLE alert_configuration ALTER COLUMN "default" SET DEFAULT 0;

ALTER TABLE alert_configuration_history ALTER COLUMN "default" DROP DEFAULT;
ALTER TABLE alert_configuration_history ALTER COLUMN "default" TYPE bigint USING (CASE WHEN "default" THEN 1 ELSE 0 END);
ALTER TABLE alert_configuration_history ALTER COLUMN "default" SET DEFAULT 0;

ALTER TABLE alert_configuration_history ALTER COLUMN last_applied DROP DEFAULT;
ALTER TABLE alert_configuration_history ALTER COLUMN last_applied TYPE bigint USING (CASE WHEN last_applied THEN 1 ELSE 0 END);
ALTER TABLE alert_configuration_history ALTER COLUMN last_applied SET DEFAULT 0;
```

4. **Backup do banco após ajustes:**
```bash
sudo -u postgres pg_dump -Fc grafana > /opt/postgres-backup/grafana-after-schema-fix-$(date +%F-%H%M%S).dump
```

### Verificação final

```bash
# Status do ArgoCD
kubectl get application -n platform-argocd monitoring
# Expected: Synced / Healthy

# Status do pod
kubectl get pod -n monitoring -l app.kubernetes.io/name=grafana
# Expected: 3/3 Running

# Healthcheck da API do Grafana
POD=$(kubectl get pod -n monitoring -l app.kubernetes.io/name=grafana -o jsonpath='{.items[0].metadata.name}')
kubectl exec -n monitoring $POD -c grafana -- wget -qO- http://localhost:3000/api/health
# Expected: {"database":"ok","version":"12.3.3"}
```


---

## Cenario 13 - Worker em emergency mode apos reboot (fstab com device name errado)

> **Ocorrencia:** 2026-09-19 - `rke2-worker-01` caiu em emergency mode no reboot apos `dnf update` (Rocky 9.8, kernel 5.14.0-687.49.1, RKE2 1.35.6 -> 1.35.8).

### Sintomas

- Boot parava com `[FAILED] Failed to mount /mnt/longhorn-backup` e `Dependency failed for Remote File Systems`
- Console Proxmox: `You are in emergency mode. Give root password for maintenance`
- No emergency shell, `mount -a` falhava com:
  - `mount.nfs: Network is unreachable` (rede nao sobe no emergency mode - sintoma, nao causa)
  - `/dev/sda: Can't open blockdev` / `already mounted or mount point busy`
- `systemctl default` retornava ao emergency mode em loop

### Causa raiz

O `/etc/fstab` do worker tinha a linha:

```fstab
/dev/sda  /var/lib/longhorn  ext4  defaults  0 0
```

Mas `sda` e o **disco do SO** (LVM `rlm-root`). O disco dedicado do Longhorn (100G, ext4, ~53G de replicas) era `sdb` - a ordem dos devices mudou no Proxmox (nomes `/dev/sdX` nao sao estaveis entre boots/reconfiguracoes de hardware).

Um mount **local** que falha sem `nofail` derruba o `local-fs.target` -> emergency mode. O mount NFS (`192.168.50.250:/var/lib/vz/longhorn-backup`) tambem nao tinha `nofail`, agravando o cenario.

### Diagnostico

```bash
# no emergency shell
lsblk                                   # sda = SO (50G), sdb = disco 100G sem mount
blkid /dev/sdb                          # confirma filesystem + UUID
mkdir -p /mnt/sdbcheck
mount -o ro /dev/sdb /mnt/sdbcheck      # readonly, seguro
ls -la /mnt/sdbcheck                    # replicas/, engine-binaries/, longhorn-disk.cfg
du -sh /mnt/sdbcheck                    # ~53G = dados reais do Longhorn
du -sh /var/lib/longhorn                # ~4K = so esqueleto de dirs no rootfs
findmnt /var/lib/longhorn               # vazio = nao montado
systemctl status var-lib-longhorn.mount # mostra a falha registrada
```

Conteudo caracteristico de um disco Longhorn: `replicas/`, `engine-binaries/`, `unix-domain-socket/`, `longhorn-disk.cfg`, `.lock`.

### Correcao aplicada

```bash
# 1. fstab: device name -> UUID (imune a reordenacao) + nofail
#    linha corrigida:
UUID=d74be7e2-b99e-4899-a2a8-ea5cc040eab9  /var/lib/longhorn  ext4  defaults,nofail  0 0

# 2. NFS: adicionar nofail para nunca derrubar o boot
192.168.50.250:/var/lib/vz/longhorn-backup  /mnt/longhorn-backup  nfs  defaults,nofail,_netdev  0 0

# 3. recarregar, montar e sair do emergency
systemctl daemon-reload
umount /mnt/sdbcheck
mount /dev/sdb /var/lib/longhorn
findmnt /var/lib/longhorn               # confirmar /dev/sdb ext4 rw
systemctl reset-failed var-lib-longhorn.mount
systemctl default
```

### Verificacao pos-boot

```bash
kubectl get nodes                                              # worker Ready
kubectl get volumes.longhorn.io -n longhorn-system             # attached/healthy
kubectl get replicas.longhorn.io -n longhorn-system            # running
kubectl get pods -A | grep -v "Running\|Completed"             # vazio
```

### Prevencao / licoes

- **Sempre `UUID=` no fstab** para discos de dados - `/dev/sdX` muda ao reordenar/adicionar discos na VM (Proxmox)
- **Sempre `nofail`** em mounts nao essenciais ao boot (disco secundario, NFS) - sem ele, qualquer falha de mount = emergency mode
- `_netdev` obrigatorio em mounts de rede (espera a rede)
- Apos editar fstab: `systemctl daemon-reload` + `mount -a` para validar **antes** de rebootar
- O skeleton de dirs do Longhorn em `/var/lib/longhorn` no rootfs pode enganar (`ls` mostra estrutura, mas `du`/`findmnt` revelam que nao e o disco real)

### Adendo 2026-09-20 — recaida no reboot seguinte (UUID errado + engine binary ausente)

No reboot posterior (update do host Proxmox), o worker voltou com o disco **nao montado**: o UUID gravado no fstab estava errado (`d74bea7e-...` em vez do real `d74be7e2-...`). Como a linha tinha `nofail`, o boot completou normalmente — **sem emergency mode, mas sem o sdb**.

Cadeia do problema:

1. `/var/lib/longhorn` caiu no rootfs -> Longhorn gerou `longhorn-disk.cfg` novo -> `DiskFilesystemChanged` (`record diskUUID doesn't match the one on the disk`)
2. `mount /dev/sdb /var/lib/longhorn` manual -> disco reconhecido, mas `engine-binaries/longhornio-longhorn-engine-v1.7.2/` no sdb estava **vazio** (dir criado durante o boot quebrado)
3. Replicas travaram em `error`: `stat engine-binaries/.../longhorn: no such file or directory`

**Correcao do engine binary** (sem baixar nada — copiar do instance-manager, que contem o binario da sua versao):

```bash
IM=$(kubectl get pods -n longhorn-system -l longhorn.io/component=instance-manager -o jsonpath='{.items[?(@.spec.nodeName=="rke2-worker-01")].metadata.name}')
kubectl exec -n longhorn-system $IM -- cp -a \
  /engine-binaries/longhornio-longhorn-engine-v1.7.2/longhorn \
  /host/var/lib/longhorn/engine-binaries/longhornio-longhorn-engine-v1.7.2/
```

**Licao adicional:**

- `nofail` evita emergency mode, mas mascara falha de mount — apos editar fstab, **validar com `mount -a` + `findmnt`** e conferir o UUID contra `blkid`/`ls -l /dev/disk/by-uuid/` antes de rebootar
- UUID em fstab deve ser copiado de `blkid`/`by-uuid`, nunca transcrito a mao

### Adendo 2 — upgrade Longhorn 1.9->1.10 bloqueado (strict decoding)

Ao subir o chart para 1.10.2, os managers entraram em CrashLoopBackOff:

```
Upgrade failed: upgrade resources failed: Volume in version "v1beta2"
cannot be handled as a Volume: strict decoding error:
unknown field "spec.backupBlockSize", unknown field "spec.replicaRebuildingBandwidthLimit"
```

**Diagnostico:** os campos existem apenas nos Backup CRs (`spec.backupBlockSize`, escrito pelo manager 1.9.x; `replicaRebuildingBandwidthLimit` nao visivel via API). Remover o campo via `kubectl patch` nao bastou — o erro persistia. O objeto exato que carrega `replicaRebuildingBandwidthLimit` nao foi localizado via API nem no etcd sob `/registry/longhorn.io/`.

**Workaround aplicado:** remocao do campo nos 4 Backup CRs exigiu deletar temporariamente `longhorn-webhook-mutator`/`longhorn-webhook-validator` (webhooks sem endpoints com managers caidos). Como o erro persistiu, foi feito **revert do chart para 1.9.2** (estavel). Webhooks foram recriados pelo ArgoCD self-heal.

### Adendo 3 — RESOLVIDO: causa raiz = schema de CRD nao aplicado (longhorn/longhorn#12812)

O erro de strict decoding vinha do **kube-apiserver**, nao do objeto armazenado: o upgrade do manager faz `Update` com `FieldValidation: Strict`, e o CRD `volumes.longhorn.io` ainda tinha o **schema do 1.9.2** — sem `backupBlockSize`/`replicaRebuildingBandwidthLimit`. O apiserver rejeitava o update como "unknown field".

**Por que o CRD ficou velho:** o apply do ArgoCD nos CRDs falhava silenciosamente com:

```
spec.conversion.strategy: Required value, spec.conversion.webhookClientConfig:
Forbidden: should not be set when strategy is not set to Webhook
```

O `templates/crds.yaml` do chart **nao declara** `spec.conversion` — quem escreve e o longhorn-manager em runtime (strategy=Webhook + caBundle). Ao reconciliar, o ArgoCD gerava um patch que removia `strategy` mas mantinha `webhookClientConfig` (campo de outro field-manager) → patch invalido → **o apply inteiro do CRD era rejeitado, incluindo o schema novo**.

**Fix aplicado (ordem importa):**

1. Bump do chart para 1.10.2 no Git **antes** de aplicar os CRDs — se aplicar os CRDs com o app ainda em 1.9.2, o selfHeal do ArgoCD reverte o schema (foi o que aconteceu na primeira tentativa)
2. Aplicar os CRDs do chart manualmente:

```bash
curl -sL https://github.com/longhorn/charts/releases/download/longhorn-1.10.2/longhorn-1.10.2.tgz | tar xz longhorn/templates/crds.yaml
# crds.yaml e template Helm: o unico placeholder e `labels: {{- include "longhorn.labels" ...}}`;
# substituir por `labels:` vazio (a linha seguinte ja traz `longhorn-manager: ""`), depois:
kubectl apply --server-side --force-conflicts -f crds.yaml
```

3. Verificar o schema antes de mexer nos managers: `kubectl get crd volumes.longhorn.io -o jsonpath='{.spec.versions[?(@.name=="v1beta2")].schema}' | grep -c backupBlockSize` deve ser >0
4. Deletar `longhorn-webhook-mutator` + `longhorn-webhook-validator` se os managers estiverem em crash (webhook sem endpoints bloqueia o proprio Update do upgrade; o manager recria os configs ao subir)
5. `ignoreDifferences` do CRD ampliado para `/spec/conversion` inteiro (nao so `caBundle`) — commit `fa00b64`

**Resultado:** 1.10.2 saudavel — managers 2/2, engine do volume atualizado para v1.10.2 (live upgrade), Prometheus 2/2, app Synced/Healthy. Limpeza extra: engine orfao `pvc-e0ee7559-...-e-0` (volume inexistente, imagem v1.6.2) removido com patch de finalizer.

---

## Cenario 14 - Grafana em CrashLoopBackOff apos upgrade kube-prometheus-stack (drift de schema no PG)

**Contexto (2026-09-20):** upgrade do chart `82.2.0 -> 91.4.1` (Grafana 12 -> 13.2.2). Operator, Prometheus, Alertmanager e CRDs subiram OK; o Grafana travava em `CrashLoopBackOff` na migration.

### Sintomas (em sequencia — cada fix revelava o proximo)

```
1) migration failed (id = Expand user.uid length to 190):
   pq: invalid input syntax for type bigint: "true" (22P02)

2) migration failed (id = alter alert_rule_state id sequence to bigint for postgres):
   pq: relation "alert_rule_state_id_seq" does not exist (42P01)

3) running secret database migrations: ... (id = add active column to secret_keeper):
   pq: invalid input syntax for type bigint: "true" (22P02)
```

### Causa raiz

O database `grafana` no `rke2-pgdb` foi criado por **provisioning/pg_restore fora do processo de migrations do Grafana** — o schema tinha drift em relacao ao que as migrations esperam:

- `migration_log.success`, `secret_migration_log.success`, `resource_migration_log.success`: `bigint` em vez de `boolean` → o driver novo envia `true` literal → `invalid input syntax for type bigint`
- **38 tabelas** com coluna `id` `bigint` **sem sequence/default** (deveriam ser `SERIAL`/`<tabela>_id_seq`) → migrations `ALTER SEQUENCE <tabela>_id_seq AS BIGINT` falham com `relation does not exist`

### Diagnostico

```bash
# pod psql efemero usando o secret existente (nao logar a senha)
kubectl run psql-fix --rm -i --restart=Never -n monitoring --image=postgres:16-alpine \
  --env="PGPASSWORD=$(kubectl get secret grafana-db-credentials -n monitoring \
    -o jsonpath='{.data.GF_DATABASE_PASSWORD}' | base64 -d)" -- \
  psql -h 192.168.50.30 -U grafana -d grafana -c "<SQL>"

# tabelas com id sem sequence/default:
SELECT table_name FROM information_schema.columns
WHERE column_name='id' AND table_schema='public' AND column_default IS NULL
  AND data_type IN ('bigint','integer');

# colunas success com tipo errado:
SELECT table_name FROM information_schema.columns
WHERE column_name='success' AND table_schema='public';
```

### Fix aplicado

```sql
-- 1) colunas success -> boolean (valores 1/0 convertidos)
ALTER TABLE migration_log           ALTER COLUMN success TYPE boolean USING (success <> 0);
ALTER TABLE secret_migration_log    ALTER COLUMN success TYPE boolean USING (success <> 0);
ALTER TABLE resource_migration_log  ALTER COLUMN success TYPE boolean USING (success <> 0);

-- 2) recriar sequences faltantes (gerado por script para as 38 tabelas com id numerico)
CREATE SEQUENCE IF NOT EXISTS "<tabela>_id_seq" OWNED BY "<tabela>".id;
ALTER TABLE "<tabela>" ALTER COLUMN id SET DEFAULT nextval('<tabela>_id_seq');
SELECT setval('<tabela>_id_seq', COALESCE((SELECT MAX(id) FROM "<tabela>"),0)+1, false);
-- OBS: filtrar data_type IN ('bigint','integer') — sso_setting.id e text
```

Depois de cada bloco: `kubectl delete pod -n monitoring -l app.kubernetes.io/name=grafana` e observar o proximo erro no log.

### Resultado

Grafana `3/3 Running` em `grafana/grafana:13.2.2-distroless`, app `monitoring` Synced/Healthy no chart 91.4.1, dashboards/usuarios/datasources preservados (nenhum dado perdido — so DDL de schema).

**Licao:** DB do Grafana criado por restore externo pode ter drift silencioso; antes de upgrade major do Grafana, validar `information_schema` contra o schema esperado (sequences + tipos das tabelas `*_migration_log`).

## Cenario 15 - etcd congelado / rke2-server em loop (thin pool LVM do Proxmox saturado)

**Contexto (2026-10-11):** o etcd do `rke2-cp-01` parou de responder — `rke2-server` entrava em loop infinito de restart (`activating (auto-restart)`, contador nos milhares), `kubectl` retornava `context deadline exceeded` para tudo. Detalhes completos em `docs/incidentes/2026-10-11-rke2-etcd-timeout.md`.

### Sintomas

```
rke2-server.service: activating (auto-restart), restart counter crescendo
kubectl get nodes -> context deadline exceeded
etcdctl endpoint health -> 127.0.0.1:2379 is unhealthy
journalctl: "apply request took too long", "leaderelection lost for rke2",
            "failed to bootstrap cluster data: ... context deadline exceeded"
vmstat: wa alto (30-96%); etcd vivo no gRPC mas reads de 6-19s
```

### Causa raiz

**Nao e o etcd, nem o disco fisico — e o thin pool LVM do Proxmox.** `pve/data` em ~90% (VG com `VFree 0`) sobre um unico SSD SATA compartilhado por todas as VMs. Causadores tipicos:

- Snapshots LVM antigos (`pre-update-*`, `pre-dnf-*`) segurando blocos do pool
- Discos virtio-scsi **sem `discard=on`** -> espaco liberado nas VMs nunca volta ao pool; `Data%` dos LVs sobe ate ~100%
- Qualquer escrita pesada (restore Longhorn, build de imagem) satura a fila do pool e os `fsync` do etcd estouram o timeout do bootstrap (~10s)

### Diagnostico (no pve)

```bash
lvs pve -o lv_name,lv_size,data_percent,metadata_percent   # pool >85% = perigo
vgs pve -o vg_size,vg_free                                  # VFree 0 = muito perigo
smartctl -a /dev/sda                                        # descartar hardware
dmesg | grep -iE 'I/O error|ata.*error'
# dentro do CP:
vmstat 2 5                                                  # wa alto
journalctl -u rke2-server | grep 'took too long'
```

### Recuperacao do etcd (restore de snapshot — membro unico)

```bash
# 1. backup do estado falho
cp -a /var/lib/rancher/rke2/server/db/etcd /var/lib/rancher/rke2/server/db/etcd.bak.$(date +%s)

# 2. parada limpa
systemctl stop rke2-server
/usr/bin/rke2-killall.sh

# 3. restore do snapshot mais recente
rke2 server --cluster-reset \
  --cluster-reset-restore-path /var/lib/rancher/rke2/server/db/snapshots/<snapshot>

# 4. subir e validar
systemctl start rke2-server
kubectl get nodes
```

### Correcao do storage (previne recaida)

```bash
# no pve — liberar o pool
qm listsnapshot <vmid>; qm delsnapshot <vmid> <nome>   # mata snapshots velhos
qm set <vmid> --scsi0 <vol>,discard=on                 # exige reboot da VM
pct fstrim <ctid>                                     # containers LXC
# dentro das VMs, apos reboot:
fstrim -av && systemctl enable --now fstrim.timer
```

**Atencao:** se o etcd congelar *durante* uma operacao de I/O pesada (ex.: restore Longhorn), parar a operacao primeiro — com pool saturado o etcd nao respira nem pra bootstrap. Matar `kube-apiserver` orfaos (`containerd-shim`) reduz a pressao.

**Licao:** monitorar `data%` do thin pool — >75% investigar, >85% agir. `discard=on` + `fstrim.timer` sao obrigatorios em LVM-thin. A CPU/RAM da VM do CP amplifica o problema, mas a raiz aqui foi o pool.

---

## Cenario 16 - Restore de volume Longhorn que nao sobe (PV/PVC brigando com StatefulSet/ArgoCD)

**Contexto (2026-10-16):** volume do Prometheus `faulted` por I/O errors. Restore direto do backup NFS falhava repetidamente: o StatefulSet recriava a PVC vazia antes do bind do PV restaurado, e o ArgoCD (`selfHeal`) revertia patches de scale/replicas. O caminho que funcionou foi **copiar os dados do volume restaurado para dentro do volume vivo**.

### Quando usar

- Restore normal (`kubectl create volume` from backup + PV/PVC) e bloqueado por reconcile de StatefulSet/ArgoCD
- Volume original inutilizavel mas PVC ainda bound a um volume novo/vazio

### Procedimento (copia in-place)

```bash
# 1. criar volume de restore Longhorn a partir do backup (via API/UI) — ex.: prometheus-restored
# 2. anexar o volume restaurado no mesmo node onde o pod roda:
kubectl patch volumes.longhorn.io <vol-restaurado> -n longhorn-system \
  --type=merge -p '{"spec":{"nodeID":"<node>"}}'

# 3. deletar o pod (libera o volume vivo pra escrita fora do container)
kubectl delete pod <pod>-0 -n <ns>

# 4. no node: montar restaurado read-only e copiar pro globalmount do volume vivo
mkdir -p /mnt/restore-src
mount -o ro /dev/longhorn/<vol-restaurado> /mnt/restore-src
GM=/var/lib/kubelet/plugins/kubernetes.io/csi/driver.longhorn.io/<hash>/globalmount
cp -a /mnt/restore-src/prometheus-db/. $GM/prometheus-db/

# 5. Prometheus especifico: remover WAL/head quebrados do backup
rm -rf $GM/prometheus-db/wal/* $GM/prometheus-db/chunks_head/* \
       $GM/prometheus-db/lock $GM/prometheus-db/queries.active

# 6. recriar pod e validar
kubectl get pod <pod>-0 -n <ns> -w
```

### Armadilhas encontradas

- **WAL misto**: copiar o `wal/` do backup por cima do wal novo gera `segments are not sequential` -> sempre limpar `wal/` + `chunks_head/` antes de subir
- **Copia interrompida deixa arquivos truncados**: `meta.json` cortado nao e re-copiado por `cp -u` (mtime do destino e mais novo) — apagar o diretorio do bloco no destino e re-copiar
- **PV com reclaim `Delete` nao pode ficar orfao** — usar `Retain` no PV temporario do restore
- **Deletar a PVC sem parar o pod** trava em `Terminating` (kubelet segura o volume)

### Resultado

363 blocos TSDB restaurados (~13G), `prometheus-0` `2/2 Running`, historico consultavel desde ~11/set. 1 bloco corrompido no proprio backup (`meta.json` ausente na origem) foi descartado.

**Licao:** sob GitOps com `selfHeal`, lutar contra o reconcile e perda de tempo — trabalhar *com* o estado desejado (deixar o STS criar a PVC, so trocar os dados dentro) e mais rapido e mais seguro.

---

## Cenario 17 - Vault sealed apos restart do pod / perda do vault-init.json

### Contexto

Vault `hashicorp/vault:2.0.4` (chart 0.34.1, Application `apps/vault.yaml`), ns `vault`, storage raft no Longhorn (`pvc-8ded0ea1`, 10Gi), shamir 5 shares / threshold 3.

### Sintomas

- Pod `vault-0` `Running` mas `0/1` — **Vault re-sela a cada restart** (normal, e por design)
- Application `vault` fica `Progressing` no ArgoCD

### Diagnostico

```bash
kubectl exec -n vault vault-0 -- vault status   # Sealed: true
```

### Destravar (rotina, nao e desastre)

Desde 2026-12-02 existe **auto-unseal**: CronJob `vault-unseal` (5min) usa as
keys do Secret `vault-unseal-keys`. O manual abaixo e fallback:

```bash
for i in 0 1 2; do
  kubectl exec -n vault vault-0 -- vault operator unseal \
    "$(jq -r ".unseal_keys_b64[$i]" /root/vault-init.json)"
done
```

### Desastre real: perda do vault-init.json

O arquivo `/root/vault-init.json` (unseal keys; root_token **revogado** em 2026-11-17, recovery keys) e **o unico caminho** para abrir o Vault — sem ele, o conteudo do cofre e irrecuperavel mesmo com o volume raft intacto. Detalhes do bootstrap: `docs/vault.md`.

**Backup:** SealedSecret `infra/vault/vault-init-sealed.yaml` no git (vira Secret `vault-init` no ns `vault`; validado descriptografando em 2026-12-02).

**Recuperar o arquivo:**

```bash
kubectl get secret vault-init -n vault \
  -o jsonpath='{.data.vault-init\.json}' | base64 -d > /root/vault-init.json
```

**Atencao:** o SealedSecret so descriptografa com a chave privada do controller `sealed-secrets`. Ela tem **duas camadas** de protecao: (1) dentro de todo etcd-snapshot, e (2) export standalone em `/mnt/longhorn-backup/sealed-secrets-keys/sealed-secrets-keys.yaml` (NFS do pve, `600`). Sao **todas** as chaves — o controller rotaciona a cada ~30d e SealedSecrets antigos so abrem com a chave da epoca. Reexport semanal: cron `/etc/cron.d/sealed-secrets-key-backup` → `/root/bin/sealed-secrets-key-backup.sh` (versionados em `scripts/` no repo).

**Restore das chaves num cluster novo (sem etcd restore):**

```bash
kubectl apply -f sealed-secrets-keys.yaml
kubectl rollout restart deploy/sealed-secrets-controller -n kube-system
# o controller adota chaves existentes no boot; SealedSecrets voltam a abrir
```

### Licao

- Secret de bootstrap (init/unseal) precisa de backup **criptografado** desde o dia 1 — plaintext em `/root` e ponto unico de falha
- A chave do sealed-secrets e a "raiz" de todos os SealedSecrets — backup dela vale por todo o repo

---

## Rotina de backup etcd-snapshots (Proxmox)

**Contexto (2026-10-17):** snapshots do etcd so existiam no disco do CP — se o disco morresse, perdia cluster + backup. Agora ha copia diaria no storage de backup do Proxmox.

### Estrutura

| Camada | Destino | Frequencia | Retencao |
|---|---|---|---|
| vzdump VMs 500/501/502 | CIFS `192.168.50.9/PVE-BACKUP` | diario 19:30-21:00 | keep-last=5 |
| Snapshots etcd | `pve:/var/lib/vz/longhorn-backup/etcd-snapshots` | diario 13:30 (cron) | 30 arquivos (~15 dias) |
| Longhorn backups | NFS `192.168.50.250:/var/lib/vz/longhorn-backup` | diario 13:00 UTC | 7 |
| Snapshot nativo etcd | CP local | a cada 12h | 5 (rke2 default) |
| Chaves sealed-secrets | NFS `.../sealed-secrets-keys/` | semanal seg 03:15 (cron no CP) | 1 arquivo (conjunto completo) |
| **Nota 2026-12-02:** `/var/lib/vz/longhorn-backup` no pve agora e um LV dedicado (`pve-longhorn--backup`, 60G no thin pool `pve/data`) — antes vivia no fs raiz do pve. Em DR/reinstall do pve, montar esse LV antes do `exportfs` |

### Script (no `pve`: `/root/bin/etcd-snapshot-backup.sh`)

Copia via `scp` os arquivos novos de `root@192.168.50.20:/var/lib/rancher/rke2/server/db/snapshots/` para `/var/lib/vz/longhorn-backup/etcd-snapshots/`, mantendo os 30 mais recentes (`etcd-snapshot-*`; `on-demand-*`/`pre-update-*` nunca sao podados). Cron: `30 13 * * *`.

Pre-requisito: chave SSH do pve autorizada no CP (`ssh-copy-id root@192.168.50.20`).

### Validar

```bash
ls -lh /var/lib/vz/longhorn-backup/etcd-snapshots/          # no pve
journalctl -t etcd-snapshot-backup --since today            # log da rotina
```
