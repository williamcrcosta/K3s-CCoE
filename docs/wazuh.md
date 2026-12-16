# Wazuh no homelab

[Roadmap e checklist](wazuh-roadmap.md)

**Estado observado em 14/12/2026** · [Dashboard interno](https://192.168.50.31) · [Avaliação CIS e triagem do Windows](wazuh-avaliacoes.md)

O Wazuh 4.14.11 reúne Manager, Indexer, Filebeat e Dashboard em `wazuh-01.wcrpc.lan`. Os quatro agentes externos apareceram ativos no grupo `default`, versão 4.14.11. A meta inicial é cerca de nove. O servidor monitora a si próprio como `000`.

| ID | Nome | IP | Sistema ou função |
|---|---|---|---|
| 000 | wazuh-01.wcrpc.lan | 192.168.50.31 | Rocky Linux 10.3, servidor local |
| 001 | rke2-cp-01 | 192.168.50.20 | Rocky Linux 9.9, control plane |
| 002 | rke2-worker-01 | 192.168.50.21 | Rocky Linux 9.9, worker |
| 003 | rke2-pgdb | 192.168.50.30 | Rocky Linux 9.9, PostgreSQL |
| 005 | X870AORUSELITE | 192.168.50.9 | Windows 11 Pro for Workstations, host do VMware |

**Disponibilidade sob demanda.** O servidor roda no VMware Workstation do PC (Ryzen 7 9800X3D, 64 GB), fora do RKE2 e do Proxmox. A escolha evita disputar RAM e I/O com o cluster, que já teve [um incidente de latência do etcd](incidentes/2026-10-11-rke2-etcd-timeout.md). O armazenamento é local, sem Longhorn. O ArgoCD não gerencia esta VM. A [stack Loki e Alloy](logstack.md) continua independente.

Antes de desligar o PC, use `shutdown -h now` na VM e aguarde o estado Powered Off. Enquanto ela estiver desligada, a análise central e os alertas ficam indisponíveis. Os buffers dos agentes são limitados e pode haver perda de eventos. Ao ligar, confira os agentes e a atualização do feed.

> **Credencial administrativa.** Em 14/12/2026, o responsável confirmou a rotação da senha inicial de `admin` exposta durante a instalação e a guarda segura da nova credencial. Para futuras rotações, seguir o [procedimento oficial](https://documentation.wazuh.com/current/user-manual/user-administration/password-management.html) e validar o login e o Filebeat. O arquivo `/root/wazuh-install/wazuh-install-files.tar` contém chaves, certificados e senhas originais. Restrinja a leitura a root e mantenha cópias de segurança protegidas fora do Git.

## Verificação rápida na VM 31

```bash
for svc in wazuh-indexer wazuh-manager filebeat wazuh-dashboard; do
  printf '%s ' "$svc"
  systemctl is-active "$svc"
done
filebeat test output
/var/ossec/bin/agent_control -l
curl -kI --max-time 10 https://127.0.0.1
firewall-cmd --zone=public --list-rich-rules
df -h /var
free -h
```

O retorno local observado foi HTTP 302 para `/app/login`. O `-k` serve apenas para o diagnóstico local com o certificado gerado pelo instalador. Confirme o acesso pela LAN em outra máquina. O Dashboard registrou os agentes como `active`. A listagem do Manager pode mostrar `IP: any` mesmo com o IP de origem visível no Dashboard.

### Diagnóstico de 14/12/2026 às 22h44 (Brasília)

Manager, Indexer, Dashboard e Filebeat ativos. Dashboard local com HTTP 302 para o login. Manager 000 e quatro agentes externos ativos, todos em 4.14.11. Os quatro externos estavam em `default`. O Indexer respondeu `green` com um nó, 26 shards primários ativos, nenhum não alocado e nenhuma tarefa pendente. Havia alerta indexado do 005 às 22h43min57s. O último alerta local consultado era das 22h44min07s. Para medir o atraso, comparar o mesmo evento nas duas origens.

O Manager registrou `Agent key already in use` para 005 às 21h43min48s e 001 às 21h43min49s, uma vez por agente no log atual. Causa indeterminada. Ambos estavam ativos na consulta. Os erros de hotfix observados às 19h13 referiam-se ao antigo 004.

Na zona ativa `public`, as regras de 443 e 1514 correspondiam à tabela abaixo, sem liberação explícita de 1515, 9200 ou 55000. A zona também permitia SSH, Cockpit e DHCPv6-client. O AdGuard retornou NXDOMAIN para `wazuh.wccosta.com.br`. O certificado apresentado tinha CN `wazuh-dashboard`, emissor Wazuh e validade até 11/12/2036. O arquivo de instalação estava em modo 0600, proprietário root.

## Como a VM foi construída

- 4 vCPU (1 socket), 8 GiB de RAM, NVMe virtual de 80 GiB, VMXNET3 em modo bridged, interface `ens160`.
- Rocky Linux Minimal 10.2 x86_64 atualizado para 10.3. Fuso `America/Sao_Paulo`, relógio sincronizado, SELinux Enforcing e Firewalld ativo na zona `public`. `vm.max_map_count` já era 1048576.
- UEFI com GPT. A interface do VMware bloqueava a seleção de firmware. Antes de instalar o SO, com a VM desligada e o VMware fechado, a configuração indicada no `.vmx` foi `firmware = "efi"`. O boot UEFI foi confirmado por `efivarfs`. Não mudar o firmware de uma instalação BIOS existente sem planejar a conversão.

| Montagem | Tamanho | Tipo |
|---|---:|---|
| /boot/efi | 600 MiB | EFI, FAT32 |
| /boot | 2 GiB | XFS |
| / | 20 GiB | XFS sobre LVM |
| /var | 50 GiB | XFS sobre LVM |
| swap | 4 GiB | LVM |

O VG `rlm_wazuh-01` tem 74 GiB e apenas 4 MiB livres segundo `vgs`. Os cerca de 3,4 GiB restantes do disco ficam fora do VG. Conferir `lsblk`, `pvs` e `vgs` antes de planejar uma expansão.

### Rede e diagnóstico DNS

O endereço `192.168.50.31` está reservado no DHCP para o MAC da VM. Se a interface estiver conectada apenas por IPv6, consulte o [procedimento para conflito do endereço 192.168.50.31](incidentes/2026-12-15-wazuh-conflito-ipv4.md) antes de alterar o DNS.

A VM alcançava o gateway e IPs externos, mas o DNF travava. A consulta AAAA a `packages.wazuh.com` pelo roteador expirou nas VMs 20 e 31. Na 31, `curl -4` retornou 200 enquanto a consulta normal falhou. Ignorar o DNS automático IPv6 sozinho não resolveu de forma consistente. Uma consulta A direta ao AdGuard também expirou inicialmente. A causa no encaminhamento do roteador não foi confirmada.

O teste com [AdGuard Home](../ADGUARD_DNS.md) direto resolveu Grafana e ArgoCD para `192.168.50.21`, retornou HTTP 200 para o instalador e permitiu atualizar os metadados DNF. Mantivemos IPv6 e o gateway `192.168.50.254`. Configuração para persistir apenas no perfil da VM 31 (`192.168.50.31/24`), a conferir após reiniciar:

```bash
nmcli connection modify ens160 ipv4.dns 192.168.50.25 ipv4.ignore-auto-dns yes \
  ipv4.dns-search wcrpc.lan ipv6.ignore-auto-dns yes
nmcli device reapply ens160
cat /etc/resolv.conf
getent hosts grafana.wccosta.com.br argocd.wccosta.com.br packages.wazuh.com
curl -IL --max-time 15 https://packages.wazuh.com/4.14/wazuh-install.sh
dnf makecache --refresh
```

O control plane usava DNS IPv4 público e não resolveu os nomes internos no teste. Não houve mudança no DNS do cluster.

### Instalação inicial como root

Procedimento para uma VM nova. Não repetir sobre o ambiente ativo. Após atualizar o sistema, reiniciar e validar a rede antes de continuar.

```bash
dnf upgrade -y
dnf install -y curl wget vim tar unzip bind-utils chrony open-vm-tools lsof jq bash-completion
systemctl enable --now chronyd vmtoolsd
timedatectl set-timezone America/Sao_Paulo
```

O [assistente oficial](https://documentation.wazuh.com/current/quickstart.html) da série 4.14 instalou a versão 4.14.11 nesta execução. O URL não fixa a versão de correção. O assistente avisou que Rocky 10.3 estava fora da lista recomendada e concluiu sem ignorar verificações.

```bash
mkdir -p /root/wazuh-install && cd /root/wazuh-install || exit 1
curl -fsSLO https://packages.wazuh.com/4.14/wazuh-install.sh &&
  bash wazuh-install.sh -a
```

Log local em `/var/log/wazuh-install.log`. O instalador gerou os certificados e inicializou os quatro serviços. Não compartilhar a saída final com a senha.

## Firewall e acesso

O Dashboard escutava em `0.0.0.0:443` e respondia localmente, mas o navegador externo expirava. Liberar HTTPS para a LAN resolveu o problema. A VM 20 também alcançava SSH e HTTPS enquanto 1514 e 1515 retornavam `No route to host`. As regras abaixo reproduzem o acesso necessário. Executar no Manager e conferir os IPs antes de abrir o cadastro.

| TCP | Origem | Uso |
|---|---|---|
| 443 | 192.168.50.0/24 | Dashboard permanente |
| 1514 | IP individual de cada agente | Eventos e comunicação permanente |
| 1515 | IP individual em cadastro | Registro durante uma hora |

```bash
https='rule family="ipv4" source address="192.168.50.0/24" port port="443" protocol="tcp" accept'
firewall-cmd --zone=public --permanent --add-rich-rule="$https"
firewall-cmd --zone=public --add-rich-rule="$https"

# Durante o cadastro, incluir somente os hosts que precisam se registrar.
for ip in 20 21 30 9; do
  regra="rule family=\"ipv4\" source address=\"192.168.50.$ip/32\" port port=\"1514\" protocol=\"tcp\" accept"
  firewall-cmd --zone=public --permanent --add-rich-rule="$regra"
  firewall-cmd --zone=public --add-rich-rule="$regra"
  firewall-cmd --zone=public --add-rich-rule="${regra/1514/1515}" --timeout=1h
done
```

O acesso ao Indexer (9200) e à API (55000) não requer abertura para a LAN neste desenho. Se o Windows mudar de IP, revisar as regras e a reserva DHCP. A regra temporária expira e pode ser perdida em um reload. Para recadastro, reabrir apenas 1515 para o IP necessário.

## Agentes

### Rocky Linux

Instalação manual, primeiro na VM 20, depois na 21 e na 30. O script local preparado durante os testes não foi usado para instalar os agentes. Em cada host novo, conferir o hostname, a versão do Manager e a [lista de pacotes oficiais](https://documentation.wazuh.com/current/installation-guide/packages-list.html).

```bash
hostname -s
for port in 1514 1515; do
  timeout 5 bash -c "true >/dev/tcp/192.168.50.31/$port" && echo "$port OK"
done
cd /root || exit 1
rpm --import https://packages.wazuh.com/key/GPG-KEY-WAZUH
pkg=wazuh-agent-4.14.11-1.x86_64.rpm
curl -fSLO "https://packages.wazuh.com/4.x/yum/$pkg" && rpm -Kv "$pkg"
```

Prosseguir na mesma sessão somente com as duas portas acessíveis, assinatura válida e hostname igual ao da tabela.

```bash
WAZUH_MANAGER=192.168.50.31 WAZUH_AGENT_NAME="$(hostname -s)" rpm -ivh "$pkg" &&
  systemctl daemon-reload && systemctl enable --now wazuh-agent
cat /var/ossec/var/run/wazuh-agentd.state
tail -20 /var/ossec/logs/ossec.log
```

### Windows

Em **Agents management → Summary → Deploy new agent**, escolher Windows MSI, Manager `192.168.50.31` e grupo `default`. Executar o comando gerado no PowerShell administrativo. Para novos cadastros, usar o hostname desde o início.

```powershell
Start-Service -Name WazuhSvc
Get-Service -Name WazuhSvc
Test-NetConnection 192.168.50.31 -Port 1514
Get-Content 'C:\Program Files (x86)\ossec-agent\ossec.log' -Tail 30
```

O estado inicial `Pending` evoluiu para conexão TCP em 1514 e `Agent is now online`. Os logs mostraram inventário, FIM em tempo real e avaliação de `cis_win11_enterprise.yml`. O SO inventariado é Pro for Workstations. Revisar a aplicabilidade da política antes de corrigir controles.

**Histórico do nome.** O cadastro `004` (`workstation-01`) foi substituído por `005`. Para repetir um recadastro planejado, parar `WazuhSvc`, retirar o nome antigo de `<agent_name>` dentro de `<enrollment>` em `ossec.conf` se presente e usar o [agent-auth](https://documentation.wazuh.com/current/user-manual/reference/tools/agent-auth.html) na janela de cadastro.

```powershell
Set-Location 'C:\Program Files (x86)\ossec-agent'
.\agent-auth.exe -m 192.168.50.31 -A $env:COMPUTERNAME
```

Após `Valid key received`, iniciar o serviço e validar o novo ID antes de retirar o antigo. Não renumerar IDs. O primeiro reprocessamento do feed registrou `Agent not found` e erros de hotfix para 004. O inventário de 005 apareceu no Dashboard. Investigar se os erros persistirem para agentes atuais.

## Disco, memória e retenção

| Medição de 14/12 | Uso de /var | Espaço disponível |
|---|---:|---:|
| Antes do Wazuh | 1,1 GiB | 49 GiB |
| Após instalação inicial | 14 GiB | 37 GiB |
| Durante atualização do feed | 23 GiB | 28 GiB |
| Após atualização com quatro agentes | 17 GiB (34%) | 34 GiB |
| Diagnóstico às 22h42 | 18 GiB (35%) | 33 GiB |

Valores arredondados por `df -h`. O feed atualizou das 18h38 às 19h13 de Brasília. O scanner iniciou nova avaliação. O diretório `queue/vd` permaneceu em 14 GiB e `queue/vd_updater` caiu de 5,6 GiB para 40 MiB. `queue/indexer` ficou em 1,6 GiB. Ao fim da atualização, a memória foi 3,7 GiB usados, 3,7 GiB disponíveis e 4 MiB em swap. Manter a configuração enquanto se mede o crescimento real.

```bash
du -sh /var/ossec/queue/{vd,vd_updater,indexer} /var/lib/wazuh-indexer
du -sh /var/ossec/logs/{alerts,archives}
grep -E 'logall|jsonout_output|alerts_log' /var/ossec/etc/ossec.conf
grep -Ei 'vulnerability|feed|vd_updater' /var/ossec/logs/ossec.log | tail -30
```

Durante a atualização, `logs/alerts` ocupava 34 MiB, `logs/archives` estava vazio e `/var/lib/wazuh-indexer` ocupava 42 MiB. Uma pasta vazia não confirma os valores de `logall` e `logall_json`. Conferir a [configuração de arquivos brutos](https://documentation.wazuh.com/current/user-manual/manager/event-logging.html). Alertas locais e índices têm ciclos de retenção separados. Não excluir manualmente as bases de `queue`.

### Capacidade e retenção em 14/12 às 22h42–22h44

RAM de 7,5 GiB, com 4,7 GiB usados e 2,7 GiB disponíveis. Swap em uso de 1,7 MiB. Carga média de 0,28, 0,08 e 0,03 em 1, 5 e 15 minutos. As filas vd, vd_updater e indexer ocupavam respectivamente 14 GiB, 40 MiB e 1,6 GiB. O diretório de dados do Indexer ocupava 178 MiB.

Alertas locais em 539 MiB e arquivos brutos vazios. Confirmados `jsonout_output=yes`, `alerts_log=yes`, `logall=no` e `logall_json=no`.

| Índice de alertas | Documentos | Tamanho |
|---|---:|---:|
| wazuh-alerts-4.x-2026.12.14 | 19.252 | 39,1 MiB |
| wazuh-alerts-4.x-2026.12.15 | 14.909 | 31,4 MiB |

A mudança de data é compatível com UTC. Os índices cobrem frações de dia. A consulta ISM para `wazuh-alerts-*` retornou zero índices gerenciados. A [retenção dos índices](https://documentation.wazuh.com/current/user-manual/wazuh-indexer-cluster/index-lifecycle-management.html) permanece em estudo. Consultar o [checklist operacional](wazuh-roadmap.md) antes de planejar mudanças.

### 15/12/2026 às 22h47–22h50 (Brasília)

Após cerca de 30 minutos de uptime, ens160 tinha 192.168.50.31/24, gateway .254 e DNS .25. Regras ativas de 443 e 1514 conforme o desenho. Os quatro serviços estavam ativos e o Dashboard respondeu 302 na própria VM via IPv4. O teste externo e a persistência com a TV ligada continuam pendentes.

Os quatro agentes externos tinham sessões TCP em 1514 nos IPs esperados. Às 22h47, os últimos alertas indexados eram de 22h16min59s (001), 22h26min53s (002), 22h16min52s (003) e 22h47min08s (005). Às 22h50, os últimos contatos tinham entre 11 e 16 segundos. A continuidade durante o incidente permanece desconhecida.

O conector reportou falha ao sincronizar 003 às 22h17min12s. Houve inicializações bem-sucedidas até 22h17min40s. Há 453 registros de pacotes do 003, sem confirmação de atualização após a falha. O feed concluiu às 22h31min46s. Contadores events_dropped e discarded_count em zero na amostra.

| Indicador | Medição |
|---|---|
| CPU | 97–99% ociosa em dois intervalos de um segundo |
| RAM e swap | 3.220 MiB disponíveis e 5 MiB de swap usada |
| Indexer | green, 29 shards ativos, zero não alocados, heap de 1 GiB com 38% em uso, fila de escrita e rejeições zeradas |
| /var | 32% usados, 35 GiB disponíveis |
| Filas vd, vd_updater e indexer | 12 GiB, 40 MiB e 1,5 GiB |
| Dados do Indexer e alertas locais | 218 MiB e 336 MiB respectivamente |
| Índices de alertas de 14, 15 e 16/12 UTC | 39,1 + 71,6 + 27,4 = 138,1 MiB. Nenhum gerenciado pelo ISM |

A soma dos tamanhos cresceu 67,6 MiB entre amostras. Não usar como taxa diária sem medir horas ligadas, rotação local, atividade do Windows e picos do feed. Manter o dimensionamento durante a coleta. Ver [triagem do Windows](wazuh-avaliacoes.md).
