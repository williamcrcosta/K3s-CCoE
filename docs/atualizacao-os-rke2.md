# Runbook — Atualização de OS (Rocky 9) nas VMs do cluster

Ordem: **pgdb → worker → CP por último**. CP derruba a API do cluster;
worker deixa volumes Longhorn `faulted` temporários (recuperam sozinhos —
dados ficam no sdb). Nunca rebootar com volume `rebuilding`.

## 0. Pre-requisitos

- [ ] Longhorn healthy: `kubectl get volumes.longhorn.io -n longhorn-system` → todos `attached/healthy`
- [ ] Sem rebuild: `kubectl get replicas.longhorn.io -n longhorn-system` → nada em rebuilding
- [ ] vzdump/snapshot recente das 3 VMs no pve
- [ ] `rke2 etcd-snapshot save --name pre-update-$(date +%F)` no CP
- [ ] SSH funcionando (keys `id_ed25519_hosts` no CP → authorized_keys dos 3 hosts)

## 1. rke2-pgdb (192.168.50.30)

```bash
ssh root@192.168.50.30
dnf upgrade -y && reboot
```

Validar: `kubectl run -n zabbix tmp-pg --rm -i --image=postgres:16 --restart=Never \
  --env="PGPASSWORD=$(kubectl get secret -n zabbix zabbix-db-access -o jsonpath='{.data.password}' | base64 -d)" \
  -- psql -h 192.168.50.30 -U zabbix -d zabbix -c "select 1"`

## 2. rke2-worker-01 (192.168.50.21)

```bash
ssh root@192.168.50.21
dnf upgrade -y && reboot
```

Pos-reboot: volumes Longhorn entram `faulted` e recuperam sozinhos (dados no sdb).
Esperar `kubectl get volumes.longhorn.io -n longhorn-system` → `attached/healthy`
antes de seguir pro CP. Pods API-dependentes podem ter acumulado restarts —
normal.

## 3. rke2-cp-01 (192.168.50.20) — por ultimo

```bash
rke2 etcd-snapshot save --name pre-reboot-$(date +%F)
dnf upgrade -y && reboot
```

API cai durante o boot (esperado). Pos-reboot:

```bash
export KUBECONFIG=/etc/rancher/rke2/rke2.yaml
/var/lib/rancher/rke2/bin/kubectl get nodes                          # ambos Ready
/var/lib/rancher/rke2/bin/kubectl get pods -A | grep -v "Running\|Completed"
/var/lib/rancher/rke2/bin/kubectl get applications -n platform-argocd
/var/lib/rancher/rke2/bin/kubectl get volumes.longhorn.io -n longhorn-system
/var/lib/rancher/rke2/bin/kubectl exec -n vault vault-0 -- vault status | grep Sealed
# vault-0 re-sela no restart -> CronJob vault-unseal resolve em <=5min
```

## Rollback

- VM nao sobe / kernel quebrado: restaurar snapshot do pve (ou selecionar
  kernel anterior no GRUB)
- etcd corrompido: `DISASTER_RECOVERY.md` Cenario 5
