# Wazuh — avaliação inicial e triagem do Windows

[Voltar ao guia de operação](wazuh.md) · Registro de 14/12/2026

## Conformidade do Manager

O seletor de agentes estava vazio antes do primeiro cadastro externo. Para consultar o próprio Manager, abrir **Server management → Dev Tools** e executar cada consulta separadamente.

```http
GET /sca/000
```

```http
GET /sca/000/checks/cis_rocky_linux_10?result=failed&limit=100&select=id,title
```

O Manager `000` executou **CIS Rocky Linux 10 Benchmark v1.0.0**. Das 166 verificações, 88 passaram, 69 falharam e 9 ficaram em `invalid`. O score foi **56%** (88 de 157 aplicáveis). Essa medida descreve a política avaliada. Não representa uma probabilidade de comprometimento.

A busca inicial por eventos de nível 7 a 11 mostrou 71 registros. Dois correspondiam à criação de usuário e grupo `wazuh-dashboard` durante a instalação. O filtro `rule.groups: sca` deixou 69 eventos. A consulta da API confirmou os 69 controles distintos, [listados por ID](wazuh-cis-000.csv) com os títulos originais.

| Área | Falhas | Ação proposta |
|---|---:|---|
| Partições e opções de montagem | 22 | Planejar espaço e janela de manutenção antes de mudar volumes |
| AIDE | 3 | Comparar cobertura com o FIM |
| SELinux | 1 | Identificar serviços sem confinamento mesmo com Enforcing ativo |
| Banners | 2 | Revisar mensagens locais e remotas |
| Chrony | 1 | Conferir parâmetros do serviço, pois o relógio já estava sincronizado |
| Rede e firewall | 2 | Conferir TIPC e política efetiva do Firewalld |
| Auditd | 8 | Avaliar permissões, capacidade e impacto de parada por disco cheio |
| Rsyslog e Journald | 5 | Validar requisitos de envio remoto |
| Cron | 6 | Revisar proprietário e permissões |
| SSH | 6 | Testar acesso administrativo alternativo antes de restringir sessões |
| Sudo e su | 3 | Validar sudo, registro e acesso antes de restringir root |
| Autenticação e senhas | 10 | Validar PAM, authselect, bloqueio e expiração por conta |

Nenhuma correção CIS em lote foi aplicada. Revisar especialmente `40054` (opções do Chrony), `40082` (teste de política nftables), `40089` (ação quando falta espaço para auditoria) e `40149` (expressões específicas de SHA-512 apesar de o título admitir yescrypt). Reavaliar cada mudança pelo mesmo endpoint. Para comparar os agentes, consultar `GET /sca/001`, `/sca/002`, `/sca/003` e `/sca/005` e registrar nome e versão da política. Os scores desses agentes ainda não foram coletados.

## Inventário de vulnerabilidades do Windows

Em **Threat Intelligence → Vulnerability Detection → Inventory**, selecionar `X870AORUSELITE` (005). A primeira medição mostrou 12 ocorrências, 7 altas e 5 médias, sem críticas, baixas ou pendentes. Os totais abaixo são históricos. O alerta posterior sobre o Python foi observado em outra consulta.

| Pacote inicial | Achado | Situação na última verificação |
|---|---|---|
| Steam 2.10.91.91 | 6 altas e 2 médias | Possível erro de correlação, sem exceção aprovada |
| Teams Personal 24277.3102.3183.2670 | [CVE-2025-53783](https://www.tenable.com/plugins/nessus/250276), alta | Conferir versões por perfil e inventário atualizado |
| WhatsApp 2.2648.101.0 | [CVE-2026-23863](https://www.whatsapp.com/security/advisories/2026), média | Comparar versão interna e pacote da Store com o aviso do fornecedor |
| pip 26.1.2 | [CVE-2026-13346](https://github.com/advisories/GHSA-qwm4-qh6w-59xr), média | pip global atualizado, remoção da Store pendente em outro perfil |
| Nmap 7.80 | CVE-2026-58058, média | Revisar necessidade do aplicativo e correção disponível |

### Steam

O `DisplayVersion` da chave de desinstalação coincide com o inventário. O executável indicou `FileVersion 11.23.65.88` e `ProductVersion 01.00.00.02`. Em **Ajuda → Sobre o Steam**, o canal estável reportou build `1794536281` de 12/11/2026, componentes web de 11/11/2026 e API `SteamClient023`.

A [issue Wazuh #36153](https://github.com/wazuh/wazuh/issues/36153) descreve a divergência. Comparar as datas para CVE-2019-14743, CVE-2019-15315, CVE-2019-15316, CVE-2019-17180 e CVE-2021-30481. Conferir também o componente afetado em CVE-2015-4016 e a instalação e permissões em CVE-2015-7985 e CVE-2020-15530. A data do cliente isoladamente não encerra as oito ocorrências. A decisão sobre exceções foi adiada. Nenhuma supressão foi aplicada.

### Teams

O Teams principal `26198.304.4946.9672` já superava o limite corrigido de `25122.1415.3698.6812`. O alerta identificava a edição pessoal. As tentativas via WinGet retornaram `0x80073D19` (sessão encerrada) e `0x80070002` (arquivo ausente). As duas entradas desapareceram de `winget upgrade` após uma atualização manual. Confirmar as versões instaladas antes de encerrar a ocorrência.

```powershell
winget list --name Teams
Get-AppxPackage -AllUsers *Teams* | Select-Object Name, Version, Status
Get-AppxPackage -AllUsers *WhatsApp* | Select-Object Name, Version
```

### Python e pip

1. O Python 3.13.14 da Store (`9PNRBTZXMB4Z`) incluía pip 26.1.2. A atualização `--user` instalou 26.3.1 somente no perfil. `python -I -m pip --version` continuou mostrando a cópia original. O WinGet não encontrou versão mais nova na Store.
2. O inventário do interpretador mostrou apenas pip. A instalação global pelo WinGet usou `Python.Python.3.13` com `InstallAllUsers=1` e `PrependPath=1`. Python 3.13.17 trouxe pip 26.2.2, atualizado para 26.3.1. Ambos superam o limite corrigido do pip (26.2.0).
3. A remoção da edição da Store no perfil atual deixou outro perfil com `Installed(pending removal)`. O alias de `WindowsApps` tinha prioridade sobre o Python global. Antepor `C:\Program Files\Python313` e `Scripts` ao PATH da sessão fez `python` funcionar. O ajuste permanente ainda precisa ser verificado.
4. O launcher `py -0p` listou apenas o caminho antigo da Store. `py --version` passou de acesso negado para arquivo ausente. Verificar o registro do launcher antes de decidir por reparo. Evitar apagar chaves ou alterar permissões em `WindowsApps`.
5. O Wazuh passou a mostrar Python 3.13.17 (pacote `3.13.17150.0`) associado à [CVE-2026-3087](https://nvd.nist.gov/vuln/detail/cve-2026-3087). A série 3.13 foi corrigida em 3.13.14. O executável confirmado em `Program Files` é posterior ao limite. Registrar como provável falso positivo desse pacote até revisar a condição de detecção.

**Retomada após reiniciar o Windows.** Abrir uma nova sessão administrativa sem modificar o PATH e coletar os resultados abaixo. Conferir também o perfil que tinha remoção pendente e eventuais ambientes virtuais vinculados à Store.

```powershell
Get-AppxPackage -AllUsers -Name PythonSoftwareFoundation.Python.3.13 |
    Select-Object -ExpandProperty PackageUserInformation | Format-List InstallState
where.exe python
where.exe py
py -0p
py --version
python -c "import sys; print(sys.version); print(sys.executable)"
python -I -m pip --version
& 'C:\Program Files\Python313\python.exe' -I -m pip --version
```

Se `python` ainda abrir a Store, conferir os [aliases do App Installer](https://learn.microsoft.com/en-us/windows/dev-environment/python). Se `py` continuar apontando para o pacote antigo, diagnosticar em uma sessão temporária com `$env:PYLAUNCHER_DEBUG = '1'` e `py --version`. Remover a variável ao terminar. Conferir os caminhos de `Software\Python\PythonCore\3.13\InstallPath` em HKCU e HKLM sem editá-los.

O agente Windows foi reiniciado durante a triagem. Após a próxima coleta, verificar no inventário do agente 005 se o pacote antigo e as ocorrências de pip e Teams ainda aparecem. Registrar data, versão efetiva e resultado por CVE antes de encerrar cada item.

## Próxima avaliação

Em 14/12 às 22h44, os agentes 001, 002, 003 e 005 estavam ativos. O diagnóstico de saúde não atualizou as contagens de vulnerabilidades. Acompanhar as tarefas no [roadmap](wazuh-roadmap.md).

Para cada achado, registrar data da coleta, agente, produto, pacote, versão instalada, CVE, severidade, condição apontada pelo scanner, aviso do fornecedor e decisão. No Rocky, conferir também a revisão do RPM e eventuais correções retroportadas. Distinguir inventário desatualizado, produto não afetado e correção confirmada. Para exceções, registrar justificativa, responsável e prazo de revisão.

Manter Steam e Python em investigação até comparar o inventário renovado com as evidências por componente e CVE. Tratar o pip residual da Store separadamente do Python global. Nenhuma supressão foi aprovada.

## 15/12/2026 — volume do Windows e reconexões

Às 22h47, o 005 respondeu por 67.553 dos 68.345 alertas somados nas cinco consultas por ID (98,8%). A consulta posterior das 22h50 encontrou 33.964 registros da regra 92657 e 32.999 da 60137 (logoff). Os totais mudam com a ingestão.

Em nova agregação, todos os 34.068 registros da 92657 no 005 tinham origem PVE (192.168.50.250), evento 4624 e tipo 3. A [Microsoft](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-10/security/threat-protection/auditing/event-4624) classifica o tipo 3 como rede e o 10 como interativo remoto. A descrição da regra por si só não confirma RDP nem abuso de credenciais. Comparar horários e frequência com o acesso ao compartilhamento CIFS de backup descrito no README e com eventos de compartilhamento do Windows, se disponíveis. Sem supressão.

O ossec.log atual continha 17 avisos de chave em uso para 005 entre 20h16min09s e 20h46min08s, antes do boot das 22h16. Nenhuma repetição observada desde esse boot até 22h50. Conferir o log do agente nos mesmos horários antes de atribuir causa.
