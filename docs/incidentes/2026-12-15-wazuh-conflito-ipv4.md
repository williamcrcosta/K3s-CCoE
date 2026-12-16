# 15/12/2026 — Conflito de IPv4 no servidor Wazuh

**Acesso restabelecido.** A VM `wazuh-01` ficou sem o endereço `192.168.50.31/24` porque outro dispositivo respondia por ele. O operador identificou o dispositivo e confirmou a recuperação. O operador também confirmou a reserva DHCP de `192.168.50.31` para o MAC da VM. Às 22h47, os quatro agentes externos estavam ativos com sessões TCP em 1514 e alertas indexados após o boot. Ver [medições](../wazuh.md).

## Impacto e causa

O Dashboard e os agentes dependem do IPv4 da VM. Enquanto o endereço esteve em conflito, o Manager ficou inacessível por esse caminho. A duração da interrupção e a eventual perda de eventos não foram medidas.

O NetworkManager estava ativo e o perfil `ens160` aparecia conectado. A interface tinha apenas IPv6. O arquivo `/etc/NetworkManager/system-connections/ens160.nmconnection` mantinha o IPv4 manual, o gateway `192.168.50.254` e o DNS `192.168.50.25`. A prioridade de conexão `-999` não impediu a ativação do perfil.

Ao reativar a conexão, o NetworkManager detectou repetidamente outro MAC respondendo por `.31` e recusou o endereço. No Windows, a tabela de vizinhos mostrou o mesmo MAC e a consulta reversa retornou `LGwebOSTV.local`, compatível com uma TV LG. Não houve confirmação de como o dispositivo obteve o IP. Uma concessão DHCP durante o desligamento da VM é uma hipótese.

## Se voltar a acontecer

O procedimento abaixo serve para repetir o diagnóstico e recuperar o endereço pelo console do VMware. A sequência exata usada na recuperação original não foi registrada.

### 1. Confirmar a duplicidade na VM 31

```bash
ip -br address show ens160
nmcli device status
nmcli connection show ens160 | grep -E 'ipv4\.(method|addresses|gateway|dns)'
journalctl -u NetworkManager -b --no-pager | grep -Ei '192\.168\.50\.31|already in use|duplicate|conflict'
cat /sys/class/net/ens160/address
```

Se o perfil estiver intacto e aparecer `already in use in the network by host`, anote o MAC informado no log e compare com o da VM. Preserve o perfil e a detecção de duplicidade. Alterar o DNS não resolve o conflito.

### 2. Identificar o dispositivo no Windows

```powershell
Get-NetNeighbor -IPAddress 192.168.50.31 |
    Format-Table InterfaceAlias, IPAddress, LinkLayerAddress, State
Resolve-DnsName 192.168.50.31 -Type PTR
```

Compare o MAC com o log, a lista de clientes do roteador e o próprio equipamento. O nome reverso é uma pista. A tabela de vizinhos pode conter uma entrada antiga.

### 3. Liberar o endereço antes de reativar o perfil

Desconecte da rede o equipamento identificado ou atribua a ele outro IP livre. Se usar DHCP, confira a concessão e ajuste a reserva ou a faixa de distribuição. Uma reserva nova pode não encerrar a concessão existente.

Com a VM ainda sem IPv4, execute no console:

```bash
arping -D -I ens160 -c 5 192.168.50.31
```

Prossiga somente se o teste terminar sem erro e sem respostas. Se houver resposta, investigue o MAC antes de continuar. Não force o endereço.

```bash
nmcli connection up ens160
ip -br address show ens160
ip route show default
ping -c 3 192.168.50.254
/var/ossec/bin/agent_control -l
```

### 4. Validar depois de reconectar o outro equipamento

- Conferir `192.168.50.31/24` na interface e a rota padrão via `192.168.50.254`.
- Do Windows, executar `Test-NetConnection 192.168.50.31 -Port 443` e abrir o [Dashboard](https://192.168.50.31).
- Verificar se o MAC associado ao IP corresponde ao da VM. Confirmar que o outro equipamento recebeu um endereço diferente.
- Conferir se os agentes ligados voltam a `Active` e se eventos recentes chegam ao Manager. Consultar o [guia de operação](../wazuh.md) se algum serviço continuar indisponível.

## Prevenção e validação

- [x] Reservar `192.168.50.31` no DHCP para o MAC da interface `ens160` da VM Wazuh.
- [x] Confirmar que os agentes ligados voltaram ao estado `Active` e enviam eventos recentes.
- [ ] Conferir também os IPs estáticos de RKE2, AdGuard e PostgreSQL antes de alterar a faixa.
- [ ] No próximo ciclo normal de desligamento e inicialização da VM, validar a persistência do IPv4 com a TV conectada.
