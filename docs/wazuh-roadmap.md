# Wazuh — roadmap e checklist operacional

Atualizado em 15/12/2026 · [Operação](wazuh.md) · [Avaliações](wazuh-avaliacoes.md) · [CIS 000](wazuh-cis-000.csv)

O Wazuh permanece independente do Loki e do RKE2. A VM tem disponibilidade sob demanda. Registrar evidências e atualizar este checklist ao concluir cada etapa. Alinhar mudanças operacionais antes de executá-las. Manter credenciais, chaves privadas e arquivos de instalação fora do Git.

## P0 — Saúde e acesso administrativo

- [x] Validar serviços, agentes, ingestão recente, saúde do Indexer e regras ativas em 14/12.
- [x] Registrar a rotação da senha inicial e a guarda segura confirmadas pelo responsável.
- [x] Conferir permissões do arquivo de instalação e centralizar pendências.
- [x] Confirmar as quatro reconexões após o [conflito de IPv4](incidentes/2026-12-15-wazuh-conflito-ipv4.md) em 15/12.
- [ ] Conferir a persistência do IPv4 no próximo boot com a TV conectada.
- [ ] Correlacionar os 17 avisos de chave do 005 de 15/12 com o log do agente Windows e as interrupções da rede. Acompanhar também 001.
- [ ] Validar sessão alternativa por chave SSH e sudo antes de restringir root. Revisar necessidade de Cockpit e escopo do SSH.
- [ ] Confirmar existência dos snapshots sugeridos `01-rocky10-base-pre-wazuh` e `02-wazuh-4.14.11-installed`.

## P1 — Capacidade e retenção (próxima etapa)

- [x] Coletar segunda amostra em 15/12 com JVM, filas e índices.
- [ ] Validar a frequência de logons do PVE no Windows e a relação com CIFS antes de extrapolar o volume.
- [ ] Confirmar atualização do inventário do 003 após aviso de sincronização.

- [x] Registrar consumo inicial, parâmetros de arquivos brutos e ausência de índices de alertas gerenciados pelo ISM.
- [ ] Medir por sete dias representativos. Registrar horas ligadas, agentes ativos, CPU, RAM, heap JVM, swap, filas, espaço em /var, alertas locais e tamanho dos índices. Separar picos do feed e inventário inicial.
- [ ] Calcular crescimento por dia e projetar nove agentes com margem para atualização do feed. Conferir disco e VG antes de propor expansão.
- [ ] Avaliar 30 dias para índices de alertas, 15 para alertas locais e 14 para logs operacionais. São propostas sem aplicação.
- [ ] Antes de qualquer exclusão, validar recuperação e escopo. Testar ISM em ambiente isolado, excluir inventário e estado do escopo e verificar a associação aos índices de alertas existentes e novos.

## P1 — Vulnerabilidades e conformidade

- [ ] Conferir atualização do feed e do inventário. Registrar severidades e pacotes por agente, separando achados atuais do histórico.
- [ ] 005 — revisar Steam por CVE, Python global, pip da Store, launcher, Teams, WhatsApp e Nmap conforme o guia de avaliações.
- [ ] 001 e 002 — avaliar separadamente control plane e worker. Validar versões do Rocky e reconciliar README e guia de operação.
- [ ] 003 — distinguir achados do sistema dos pacotes PostgreSQL.
- [ ] Registrar decisão e evidência por CVE antes de encerrar ou propor exceções.

## P1 — DNS e TLS

- [ ] No próximo boot planejado, conferir persistência do DNS e firewall. Validar acesso a partir de outro host da LAN.
- [ ] Planejar registro de wazuh.wccosta.com.br no AdGuard apontando diretamente para 192.168.50.31.
- [ ] Avaliar DNS-01, renovação e reversão na VM. Validar resolução, nome, cadeia e acesso HTTPS sem ignorar erros de certificado.

## P2 — Grupos e cobertura

- [ ] Revisar herança e precedência antes do piloto. Proposta de grupos comuns default e linux-rocky, com rke2-control-plane (001), rke2-worker (002), postgresql (003) e windows-workstation (005).
- [ ] Validar configuração efetiva e coleta no piloto antes de expandir.
- [ ] Inventariar Windows Server/AD, Proxmox e AdGuard. Avaliar compatibilidade e coleta independente do pfSense.
- [ ] Revisar o escopo do instalador, hoje limitado aos três Rocky cadastrados. Validar identidade única, conexão, inventário e eventos em cada novo cadastro.
- [ ] Planejar auditoria do Kubernetes e logs do PostgreSQL. Confirmar cobertura com eventos de teste.

## P2 — Monitoramento e recuperação

- [ ] Avaliar Zabbix para serviços, ingestão e uso de /var em 70%, 80% e 90%. Considerar desligamentos programados.
- [ ] Definir perda de dados e tempo de recuperação aceitáveis. Planejar cópia protegida fora da VM e testar restauração isolada de configurações, identidades e índices.

## P3 — Hardening CIS com Ansible

- [x] Registrar a referência do 000 com 69 falhas e score de 56%.
- [ ] Coletar política, versão e resultado de cada agente externo. Conferir aplicabilidade da política Enterprise no Windows Pro for Workstations.
- [ ] Classificar os controles por risco e impacto. Revisar 40054, 40082, 40089 e 40149 antes de automatizar.
- [ ] Preparar inventário e roles por função. Validar acesso alternativo e recuperação, simular, testar em piloto e comparar nova avaliação SCA antes de expandir.
