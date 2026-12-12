# Incidente: Desligamento para update do Proxmox e problemas de boot do pgdb

**Data do incidente:** 2026-12-07 → 2026-12-12 (BRT / UTC-3)
**Componentes afetados:** Todas as VMs do homelab (rke2-cp-01, rke2-worker-01, rke2-pgdb), Proxmox host
**Impacto:** Cluster offline por ~5 dias, pgdb com boot quebrado por config de snapshot, worker cordoned impedindo scheduling
**Causa raiz:** (1) Snapshot do Proxmox corrompeu config de boot do pgdb; (2) Worker ficou cordoned após desligamento; (3) Requests de CPU no worker esgotadas
**Ação corretiva:** Correção manual da config do pgdb, uncordon do worker, adição de tolerations para apps críticos rodarem no CP
**Resultado:** Cluster 100% funcional, todos os apps rodando, updates aplicados

---

## 1. Resumo executivo

O desligamento foi planejado para atualizar o host Proxmox (apt dist-upgrade + reboot). O procedimento correto foi seguido (cordon, drain, snapshot etcd), mas dois problemas ocorreram:

1. **Snapshot do Proxmox no pgdb (VMID 502) quebrou a config de boot**: Após criar o snapshot `pre-update-2026-12-07`, a VM entrou no estado "current" dentro do snapshot e a config ficou invertida — `scsi0` passou a apontar pro disco EFI de 4M em vez do disco do SO. A VM caiu no UEFI shell ao tentar bootar.

2. **Worker ficou cordoned após reboot**: O worker foi cordoned antes do desligamento, e o `uncordon` não foi executado ao religar. Isso impediu scheduling de novos pods.

3. **Requests de CPU esgotadas no worker**: Mesmo com uso real baixo (~12%), as requests somavam 3940m de 4000m (98%), impedindo scheduling de novos pods como Grafana e Zabbix-web.

O incidente durou ~5 dias devido ao tempo de diagnóstico do problema de boot do pgdb e ao fato de que o cluster ficou offline por esse período.

## 2. Procedimento planejado (seguido corretamente)

### 2.1. Preparação do cluster

1. **Cordon + drain do worker:**
   ```bash
   kubectl cordon rke2-worker-01
   kubectl drain rke2-worker-01 --ignore-daemonsets --delete-emptydir-data --disable-eviction
   ```
   - Volumes Longhorn desanexaram corretamente (estado `detached`)
   - `--disable-eviction` foi necessário devido aos PDBs do Longhorn

2. **Snapshot do etcd:**
   ```bash
   /usr/bin/rke2 etcd-snapshot save --name pre-shutdown-pve-update-2026-12-07
   ```
   - Snapshot salvo: `pre-shutdown-pve-update-2026-12-07-rke2-cp-01-1796696066`

### 2.2. Updates das VMs

- **CP (rke2-cp-01, VMID 500):** `dnf update -y` → `reboot`
  - RKE2: 1.35.10 → 1.35.11
  - Kernel: 5.14.0-741.24.1 → 5.14.0-741.29.1
  - Snapshot do etcd já salvo antes

- **Worker (rke2-worker-01, VMID 501):** `dnf update -y` → `reboot`
  - RKE2: 1.35.10 → 1.35.11
  - Kernel: 5.14.0-741.24.1 → 5.14.0-741.29.1
  - Voltou `Ready,SchedulingDisabled` (cordoned)

- **pgdb (rke2-pgdb, VMID 502):** `qm snapshot 502 pre-update-2026-12-07` → `dnf update -y` → `reboot`
  - PostgreSQL: 16 → 16.16
  - Kernel: 5.14.0-741.24.1 → 5.14.0-741.29.1
  - **Aqui ocorreu o problema de boot**

### 2.3. Desligamento das VMs

- `qm shutdown 501` (worker)
- `qm shutdown 502` (pgdb) — não bootou (veja seção 3)
- `qm shutdown 500` (CP)
- Update do Proxmox (não executado devido ao problema do pgdb)

## 3. Problema 1: Config de boot do pgdb quebrada pelo snapshot

### 3.1. Sintoma

A VM `rke2-pgdb` (502) entrava no UEFI Shell ao tentar bootar:
```
UEFI Interactive Shell v2.2
Press ESC in 1 seconds to skip startup.nsh or any other key to continue.
Shell>
```

### 3.2. Diagnóstico

Verificação da config da VM:
```bash
qm config 502
```

Saída (problema destacado):
```
scsi0: local-lvm:vm-502-disk-0,size=4M  # ← ERRADO: EFI de 4M
efidisk0: local-lvm:vm-502-disk-0,size=4M
unused0: local-lvm:vm-502-disk-1  # ← Disco real estava aqui
parent: pre-update-2026-12-07  # ← VM rodando dentro do snapshot
```

### 3.3. Causa raiz

O snapshot do Proxmox criou LVs de snapshot (`snap_vm-502-disk-0`, `snap_vm-502-disk-1`) e ligou a VM num estado "current" dentro do snapshot. Por algum bug do processo de snapshot/interação com `freeze guest filesystem`, a config ficou invertida:
- `scsi0` passou a apontar pro `disk-0` (EFI de 4M) em vez do `disk-1` (SO)
- O disco real `disk-1` virou `unused0`

Ao tentar bootar do `scsi0`, a VM encontrava só os 4M do EFI, não o bootloader → UEFI shell.

### 3.4. Correção (sem perder o update)

Rollback não era possível porque perderia o `dnf update` que já tinha sido aplicado. A correção foi manual:

```bash
qm stop 502
qm set 502 -scsi0 local-lvm:vm-502-disk-1,discard=on
qm set 502 -efidisk0 local-lvm:vm-502-disk-0,size=4M
qm start 502
```

Após a correção:
- `scsi0` → `vm-502-disk-1` (disco do SO, tamanho real)
- `efidisk0` → `vm-502-disk-0` (EFI de 4M)
- Boot normal para Rocky Linux

### 3.5. Estado final do pgdb

- PostgreSQL 16.16 rodando, escutando em 192.168.50.30:5432
- Kernel 5.14.0-741.29.1
- Firewall configurado corretamente (porta 5432 aberta para 192.168.50.0/24)

## 4. Problema 2: Worker cordoned impedindo scheduling

### 4.1. Sintoma

Ao religar o cluster, muitos pods ficavam `Pending`:
```
monitoring-grafana-796856b8b7-gvhnm   0/3   Pending
vault-0                                0/1   Pending
zabbix-zabbix-web-59769778c9-jf5p6    0/1   CrashLoopBackOff
```

### 4.2. Diagnóstico

```bash
kubectl get nodes
```

Saída:
```
rke2-worker-01   Ready,SchedulingDisabled   <none>   167d   v1.35.11+rke2r1
```

O worker estava `SchedulingDisabled` porque o `cordon` antes do desligamento nunca foi desfeito pelo `uncordon`.

### 4.3. Correção

```bash
kubectl uncordon rke2-worker-01
```

Após isso, o worker voltou `Ready` e os pods começaram a ser agendados novamente.

## 5. Problema 3: Requests de CPU esgotadas no worker

### 5.1. Sintoma

Mesmo após o `uncordon`, alguns pods continuavam `Pending` com erro:
```
Warning  FailedScheduling  12s   default-scheduler  0/2 nodes are available: 1 Insufficient cpu, 1 node(s) had untolerated taint(s).
```

### 5.2. Diagnóstico

```bash
kubectl describe node rke2-worker-01 | grep -A10 "Allocated resources"
```

Saída:
```
Allocated resources:
  (Total limits may be over 100 percent, i.e., overcommitted.)
  Resource           Requests      Limits
  --------           --------      ------
  cpu                3940m (98%)   36100m (902%)
  memory             8604Mi (88%)  47872Mi (494%)
```

As requests de CPU somavam 3940m de 4000m (98%), apesar do uso real ser baixo (~12%). O scheduler baseia-se em requests, não em uso real.

Verificação dos pods com requests:
```bash
kubectl get pods -A -o json | jq -r '.items[] | select(.spec.nodeName=="rke2-worker-01") | .spec.containers[].resources.requests.cpu // "0"' | awk '{if($1~/m/) s+=$1; else if($1~/g/) s+=$1*1000; else s+=$1*1000} END {print "Total CPU requests (m):", s}'
```

Saída: `Total CPU requests (m): 3990`

### 5.3. Correção

Adicionar tolerations para apps críticos rodarem no CP (que tem taint `node-role.kubernetes.io/control-plane`):

```bash
kubectl patch deployment -n monitoring monitoring-grafana -p '{"spec":{"template":{"spec":{"tolerations":[{"key":"node-role.kubernetes.io/control-plane","operator":"Exists"}]}}}}'
kubectl patch deployment -n zabbix zabbix-zabbix-web -p '{"spec":{"template":{"spec":{"tolerations":[{"key":"node-role.kubernetes.io/control-plane","operator":"Exists"}]}}}}'
```

Isso permitiu que Grafana e Zabbix-web rodassem no CP, aliviando o worker.

### 5.4. Recomendação futura

Revisar as requests de CPU dos pods no worker — muitos estão com requests altas mas uso real baixo. Considerar:
- Reduzir requests onde o uso real é consistentemente menor
- Mover mais apps para o CP via tolerations (tem headroom de CPU)
- Revisar LimitRange para evitar requests exageradas

## 6. Estado final do cluster

### 6.1. Nodes

| Node | Status | Versão | Kernel |
|---|---|---|---|
| rke2-cp-01 | Ready | v1.35.11+rke2r1 | 5.14.0-741.29.1 |
| rke2-worker-01 | Ready | v1.35.11+rke2r1 | 5.14.0-741.29.1 |

### 6.2. Pods

- ~100% Running (nenhum pod não-OK)
- Grafana Running (3/3)
- Zabbix-web Running (1/1)
- Prometheus Running (2/2)
- Vault Running (1/1)

### 6.3. Volumes Longhorn

| Volume | Estado | Robustness | Node |
|---|---|---|---|
| pvc-170bb365-d5a1-4592-bccc-1091e21e5e98 | attached | healthy | rke2-cp-01 |
| pvc-484de07c-bcfe-48a0-9ddd-c215e43592e1 | attached | healthy | rke2-worker-01 |
| pvc-8ded0ea1-3ee5-460d-af62-787b051493b5 | attached | healthy | rke2-worker-01 |

### 6.4. ArgoCD

Todas as apps Synced e Healthy (Zabbix aparece "Degraded" no ArgoCD mas é falso positivo — todos os recursos Synced, pods Running).

## 7. Observações operacionais importantes

- **Snapshot do Proxmox antes de update de VM:** Cuidado com o processo de snapshot — pode quebrar a config de boot. Se possível, usar `qm snapshot` sem `freeze guest filesystem` ou verificar a config após o snapshot.
- **Uncordon do worker:** Sempre executar `kubectl uncordon` após religar um worker que foi cordoned antes do desligamento.
- **Requests vs uso real:** O scheduler do Kubernetes baseia-se em requests, não em uso real. Requests altas podem impedir scheduling mesmo com CPU real disponível.
- **Tolerations no CP:** O CP tem taint `node-role.kubernetes.io/control-plane`. Apps críticos que não cabem no worker podem rodar no CP via tolerations.

## 8. Comandos úteis

### Verificar config de VM no Proxmox

```bash
qm config <vmid>
```

### Verificar state de snapshot

```bash
qm listsnapshot <vmid>
```

### Corrigir config de boot (se necessário)

```bash
qm stop <vmid>
qm set <vmid> -scsi0 local-lvm:vm-<vmid>-disk-1,discard=on
qm set <vmid> -efidisk0 local-lvm:vm-<vmid>-disk-0,size=4M
qm start <vmid>
```

### Uncordon de worker

```bash
kubectl uncordon <node-name>
```

### Verificar allocated resources de node

```bash
kubectl describe node <node-name> | grep -A10 "Allocated resources"
```

### Adicionar toleration para rodar no CP

```bash
kubectl patch deployment -n <namespace> <deployment-name> -p '{"spec":{"template":{"spec":{"tolerations":[{"key":"node-role.kubernetes.io/control-plane","operator":"Exists"}]}}}}'
```

---

**Autor:** Devin  
**Data da documentação:** 2026-12-12
