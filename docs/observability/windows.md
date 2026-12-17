# Windows no Grafana

O [painel compartilhado](https://grafana.wccosta.com.br/d/windows-server-status/windows-server-status-dashboard-prometheus) usa a fonte Prometheus e mantém os filtros job, hostname, instance e show_hostname. Os atalhos no topo preservam o intervalo de tempo.

| Perfil | Job | Instância | Volumes fixos |
| --- | --- | --- | --- |
| [X870AORUSELITE](https://grafana.wccosta.com.br/d/windows-server-status/windows-server-status-dashboard-prometheus?var-job=windows-desktop&var-instance=192.168.50.9:9182) | windows-desktop | 192.168.50.9:9182 | C, E e W em NVMe, D e V em HDD |
| [SRVAD2025](https://grafana.wccosta.com.br/d/windows-server-status/windows-server-status-dashboard-prometheus?var-job=windows-vm&var-instance=10.100.20.10:9182) | windows-vm | 10.100.20.10:9182 | C |

## Leitura dos gráficos

- Comece pelo histórico da coleta. A suspensão do PC pode interromper a coleta. Os percentuais de 24 horas e sete dias consideram apenas amostras existentes de up.
- A linha tracejada compara CPU e RAM com o mesmo horário do dia anterior. CPU usa taxas de cinco minutos. O mapa mostra 16 processadores lógicos no PC e dois na VM. A frequência pode ser nominal.
- Confira a paginação e o limite de memória comprometida junto com a RAM física. Os rankings por processo dependem de um coletor ausente.
- Os gráficos de armazenamento usam volumes fixos com letra. A latência fica em branco quando não há operações. Fila, ocupação e latência são do disco físico e podem se repetir entre partições.
- O tráfego agregado pode incluir interfaces virtuais. Os erros e descartes são taxas por segundo. A seção recolhida permite conferir serviços automáticos parados, inclusive os que dependem de gatilhos.

## Active Directory

O [painel avançado](https://grafana.wccosta.com.br/d/windows-server-advanced/windows-server-advanced) acompanha exclusivamente SRVAD2025. Mostra estado atual, histórico e percentual de amostras em execução nas últimas 24 horas para NTDS, DNS, Kdc, ADSync, ADWS, AzureADConnectAgentUpdater, AzureADConnectHealthAgent, Netlogon, RpcSs, LanmanServer, DFSR e W32Time.

O serviço Dhcp é o cliente. DHCPServer não apareceu na coleta. O estado dos serviços não confirma replicação do AD, respostas DNS ou sucesso da sincronização do Entra.

## Manutenção

Os ConfigMaps grafana-dashboard-windows-server-status e grafana-dashboard-windows-server-advanced ficam em infra/monitoring-dashboards. Ao trocar um endereço, revise os atalhos e o filtro fixo do painel avançado. Valide com `kubectl kustomize infra/monitoring-dashboards` e confira no Grafana após a sincronização de root-homelab.
