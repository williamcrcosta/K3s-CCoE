# Incidente: Crescimento excessivo do PostgreSQL/Zabbix por monitoramento Kubernetes duplicado

**Data da análise/remediação:** 2026-11-28 (BRT / UTC-3)
**Componente afetado:** `rke2-pgdb` (192.168.50.30) — PostgreSQL 16, database `zabbix`
**Impacto:** banco `zabbix` em ~24–25,8 GB, filesystem do pgdb com ~17,4 GB livres, ~8,5M linhas/dia escritas no Zabbix
**Causa raiz:** duplicação do template `Kubernetes cluster state by HTTP` nos hosts `k8s-rke2` e `k8s-rke2-nodes`
**Ação corretiva:** desativar ambos os hosts Kubernetes duplicados, apagar os dados redundantes em lotes e compactar as tabelas com `VACUUM FULL`
**Resultado:** banco `zabbix` reduzido para **4.774 MB**; filesystem do pgdb com **~37,4 GB livres**; escrita caiu para **~1,65M linhas/dia**

---

## 1. Resumo executivo

O banco PostgreSQL do `rke2-pgdb` estava crescendo principalmente por causa do database `zabbix`. A investigação mostrou que praticamente todo o volume estava nas tabelas de histórico do Zabbix, sobretudo `history`, `history_uint` e `history_str`.

A causa não foi Grafana, WAL, vacuum quebrado ou crescimento orgânico normal. Foi telemetria Kubernetes coletada duas vezes:

- `k8s-rke2` (`hostid=10691`)
- `k8s-rke2-nodes` (`hostid=10701`)

Ambos usavam o template `Kubernetes cluster state by HTTP`, com ~2.651 itens ativos e o master item `kube.state.metrics` coletando a cada **1 minuto**. Juntos, eles geravam ~6,8M linhas/dia — cerca de 80% de toda escrita do Zabbix e ~90% da tabela `history`.

Como o housekeeping do Zabbix estava usando retenção por item (`hk_history_global=0`), cada item manteve ~31 dias de histórico, acumulando centenas de milhões de linhas.

## 2. Evidências iniciais

### Tamanhos por database

| Database | Tamanho |
|---|---:|
| `zabbix` | ~24–25,8 GB |
| `grafana` | ~18 MB |
| `keycloak` | ~8 MB |
| `lg_thinq` | ~8 MB |
| `solar_monitoring` | ~8 MB |

### Maiores tabelas do `zabbix`

| Tabela | Tamanho antes |
|---|---:|
| `history` | ~19 GB |
| `history_uint` | ~3,6 GB |
| `history_str` | ~690 MB |
| `trends` | ~474 MB |
| `trends_uint` | ~222 MB |

### Escrita diária antes da remediação

| Host | Linhas/dia |
|---|---:|
| `k8s-rke2` | ~3.409.116 |
| `k8s-rke2-nodes` | ~3.409.082 |
| `rke2-pgdb` | ~465k |
| `rke2-worker-01` | ~315k |
| `pve` | ~240k |

Os dois hosts Kubernetes tinham o mesmo template, os mesmos itens e a mesma cadência de coleta — uma duplicação real, não apenas nomes parecidos.

## 3. Os 5 Porquês

1. **Por que o PostgreSQL estava crescendo tanto?**
   Porque o database `zabbix` tinha ~25,8 GB e crescia ~0,5–0,7 GB/dia.

2. **Por que o database `zabbix` estava crescendo?**
   Porque as tabelas `history`, `history_uint` e `history_str` concentravam ~23 GB de dados.

3. **Por que essas tabelas estavam crescendo?**
   Porque o Zabbix gravava ~8,5M linhas/dia e mantinha ~217M linhas vivas de histórico.

4. **Por que o Zabbix gravava tanto?**
   Porque `k8s-rke2` e `k8s-rke2-nodes` coletavam a mesma telemetria Kubernetes duas vezes, cada um com ~2.651 itens e `kube.state.metrics` a cada minuto.

5. **Por que essa duplicação continuou enchendo a base?**
   Porque o housekeeping usava retenção por item (`history=31d`, `trends=365d`) e não override global. Assim, ~31 dias de dados duplicados foram acumulados.

## 4. Ações executadas

### 4.1. Desativação dos hosts duplicados

Foram desativados no Zabbix:

- `k8s-rke2-nodes` (`hostid=10701`)
- `k8s-rke2` (`hostid=10691`)

Depois da alteração, o cache de configuração do Zabbix foi recarregado:

```bash
zabbix_server -R config_cache_reload
```

Validação posterior mostrou **0 linhas/5min** para ambos os hosts.

### 4.2. Remoção dos dados do `k8s-rke2-nodes`

Todos os dados históricos/trends do `k8s-rke2-nodes` foram removidos em lotes de 50k linhas usando uma tabela temporária auxiliar `devin_cleanup_items` com a lista de `itemid` do host.

| Tabela | Linhas removidas |
|---|---:|
| `history` | 79.652.739 |
| `history_uint` | 4.598.121 |
| `history_str` | 3.256.104 |
| `trends` | 1.488.256 |
| `trends_uint` | 87.451 |

**Total:** ~89,08M linhas.

### 4.3. Redução do histórico do `k8s-rke2`

Primeiro foram removidos todos os dados anteriores a **2026-11-15**:

| Tabela | Linhas removidas |
|---|---:|
| `history` | 42.152.140 |
| `history_uint` | 1.882.833 |
| `history_str` | 1.824.082 |
| `trends` | 866.393 |
| `trends_uint` | 39.701 |

**Total:** ~46,76M linhas.

Depois foram removidos todos os dados anteriores a **2026-11-28**, mantendo somente o dia atual:

| Tabela | Linhas restantes do `k8s-rke2` |
|---|---:|
| `history` | 2.054.826 |
| `history_uint` | 119.248 |
| `history_str` | 68.655 |
| `trends` | 34.933 |
| `trends_uint` | 2.059 |

O registro mais antigo restante do `k8s-rke2` ficou em **2026-11-28 00:00:38-03**.

### 4.4. Vacuum e compactação

Após cada batch de delete foi executado `VACUUM ANALYZE`. Isso limpou dead tuples e liberou espaço para reuso interno, mas **não devolveu os arquivos ao filesystem**.

Para devolver espaço ao disco, foram executados `VACUUM FULL`:

| Tabela | Duração aproximada | Resultado |
|---|---:|---|
| `history` | ~4 min | 19 GB → 1.967 MB |
| `history_str` | ~1,2 s | 690 MB → 58 MB |
| `trends` | ~2,5 s | 474 MB → 138 MB |
| `trends_uint` | ~2,3 s | 222 MB → 175 MB |
| `history_uint` | ~1m47s | 3.633 MB → 2.229 MB |

Durante o `VACUUM FULL`, cada tabela ficou bloqueada por lock exclusivo. Os inserts do Zabbix ficaram em fila e retomaram normalmente depois.

## 5. Resultado final

### Tamanho do database

| Estado | Tamanho |
|---|---:|
| Antes | ~24–25,8 GB |
| Depois do primeiro `VACUUM FULL history` | ~7,2 GB |
| Depois dos `VACUUM FULL` restantes | **4.774 MB** |

### Filesystem do `rke2-pgdb`

| Estado | Livre em `/` |
|---|---:|
| Antes | ~17,4 GB |
| Depois | **~37,4 GB** |

### Escrita atual do Zabbix

Depois da remediação, a escrita caiu de ~8,5M linhas/dia para **~1,65M linhas/dia**.

| Host | Linhas/24h |
|---|---:|
| `rke2-pgdb` | 464.576 |
| `rke2-worker-01` | 315.257 |
| `pve` | 239.945 |
| `Zabbix server` | 166.015 |
| `SRVAD2025` | 164.306 |
| `X870AORUSELITE` | 154.021 |
| `rke2-cp-01` | 121.435 |

Os hosts `Kubelet rke2-cp-01` e `Kubelet rke2-worker-01` têm os mesmos item keys, mas monitoram nós diferentes e atualmente gravam **0 linhas**.

## 6. Estado atual das tabelas

| Tabela | Tamanho final | Linhas vivas | Observação |
|---|---:|---:|---|
| `history_uint` | 2.229 MB | ~27,48M | histórico numérico inteiro dos hosts ativos |
| `history` | 1.969 MB | ~22,45M | inclui `k8s-rke2` somente de 2026-11-28 |
| `trends_uint` | 175 MB | ~1,92M | agregados de longo prazo |
| `trends` | 138 MB | ~1,45M | agregados de longo prazo |
| `history_text` | 78 MB | ~203k | histórico textual |
| `history_str` | 58 MB | ~713k | principalmente `pve` |

Os dados restantes são principalmente dos hosts ainda monitorados: `rke2-pgdb`, `rke2-worker-01`, `rke2-cp-01`, `pve`, `Zabbix server`, `SRVAD2025` e `X870AORUSELITE`.

## 7. Observações operacionais importantes

- `DELETE + VACUUM` limpa dead tuples e permite reuso interno, mas **não reduz o tamanho do arquivo no filesystem**.
- `VACUUM FULL` reescreve a tabela e os índices, devolve espaço ao SO, mas usa `ACCESS EXCLUSIVE` lock.
- O maior ganho de compactação veio de:
  - `history`: ~17 GB devolvidos
  - `history_uint`: ~1,4 GB devolvidos
  - `history_str`: ~632 MB devolvidos
  - `trends`: ~336 MB devolvidos
- `history_str` ficou desproporcional porque ainda ocupava 690 MB com apenas ~716k linhas vivas.
- `k8s-rke2-nodes` ficou sem nenhuma linha nas tabelas de histórico/trends.
- `k8s-rke2` ficou apenas com dados de 2026-11-28.
- `srvawx01` também foi revisado: por ser uma VM Ansible, o template Kubernetes foi deslinkado (`Unlink and clear`); ficou somente `Linux by Zabbix agent active`.

## 8. Recomendações

1. **Manter `k8s-rke2` e `k8s-rke2-nodes` desativados** se a observabilidade Kubernetes principal continuar no Prometheus/Alertmanager.
2. Se algum host Kubernetes for reativado no Zabbix, manter **somente um** com `Kubernetes cluster state by HTTP` e aumentar o intervalo do `kube.state.metrics`.
3. ~~Revisar o `srvawx01`~~ — resolvido em 2026-11-28: o template Kubernetes foi deslinkado (`Unlink and clear`).
4. Considerar reduzir `history` de `31d` para `14d` somente nos itens que hoje usam `31d`:
   - 585 itens ativos em 19 hosts
   - removeria ~7,89M linhas
   - economia estimada ~0,8–1,0 GB
5. Não usar override global de retenção sem revisar exceções (`history=0`, `1h`, `90d`).
6. Se precisar reduzir escrita futura, revisar itens nos hosts `rke2-pgdb`, `rke2-worker-01`, `pve` e `X870AORUSELITE`.
7. Manter o backlog de backup do PostgreSQL e cópia off-site dos etcd snapshots como prioridades de DR.

## 9. Comandos/consultas úteis usados

Consulta ao PostgreSQL via pod efêmero:

```bash
export KUBECONFIG=/etc/rancher/rke2/rke2.yaml
K=/var/lib/rancher/rke2/bin/kubectl

$K run -n zabbix tmp-psql --rm -i --image=postgres:16 --restart=Never \
  --env="PGPASSWORD=$($K get secret -n zabbix zabbix-db-access -o jsonpath='{.data.password}' | base64 -d)" \
  -- psql -h 192.168.50.30 -U zabbix -d zabbix -c "SQL"
```

Tamanho do database:

```sql
SELECT datname, pg_size_pretty(pg_database_size(datname))
FROM pg_database
WHERE datname='zabbix';
```

Maiores tabelas:

```sql
SELECT relname,
       n_live_tup,
       n_dead_tup,
       pg_size_pretty(pg_relation_size(relid)) AS heap,
       pg_size_pretty(pg_indexes_size(relid)) AS indexes,
       pg_size_pretty(pg_total_relation_size(relid)) AS total
FROM pg_stat_user_tables
WHERE relname IN ('history','history_uint','history_str','history_text','trends','trends_uint')
ORDER BY pg_total_relation_size(relid) DESC;
```

Escrita por host nas últimas 24h:

```sql
WITH wr AS (
  SELECT itemid, clock FROM history      WHERE clock >= extract(epoch FROM now())-86400
  UNION ALL
  SELECT itemid, clock FROM history_uint WHERE clock >= extract(epoch FROM now())-86400
  UNION ALL
  SELECT itemid, clock FROM history_str  WHERE clock >= extract(epoch FROM now())-86400
  UNION ALL
  SELECT itemid, clock FROM history_text WHERE clock >= extract(epoch FROM now())-86400
)
SELECT h.name, count(*) AS rows_24h, count(DISTINCT i.itemid) AS items_writing
FROM wr
JOIN items i ON i.itemid = wr.itemid
JOIN hosts h ON h.hostid = i.hostid
WHERE h.status = 0
GROUP BY h.name
ORDER BY rows_24h DESC;
```

---

**Autor:** Devin  
**Data da documentação:** 2026-11-28
