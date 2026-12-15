#!/usr/bin/env bash
# Executar como root em cada VM Rocky Linux, depois de liberar o firewalld do manager.
set -euo pipefail
manager=192.168.50.31
name=$(hostname -s)
case "$name" in
  rke2-cp-01|rke2-worker-01|rke2-pgdb) ;;
  *) echo "Host fora do escopo: $name" >&2; exit 1 ;;
esac
[[ $EUID == 0 && $(uname -m) == x86_64 ]] || exit 1
if rpm -q wazuh-agent >/dev/null || [[ -e /var/ossec ]]; then
  echo "Instalação existente em $name. Verifique antes de prosseguir." >&2
  exit 1
fi
for port in 1514 1515; do
  timeout 5 bash -c 'true >"/dev/tcp/$1/$2"' _ "$manager" "$port" || {
    echo "$name sem acesso a $manager na porta $port/tcp" >&2
    exit 1
  }
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
base=https://packages.wazuh.com
curl -fsS --retry 2 --max-time 120 "$base/4.x/yum/wazuh-agent-4.14.11-1.x86_64.rpm" -o "$tmp/agent.rpm"
curl -fsS --retry 2 --max-time 30 "$base/key/GPG-KEY-WAZUH" -o "$tmp/key"
rpm --import "$tmp/key"
rpmkeys --checksig --verbose "$tmp/agent.rpm" | grep -i 'signature.*: OK'
WAZUH_MANAGER="$manager" WAZUH_AGENT_NAME="$name" rpm -ivh "$tmp/agent.rpm"
systemctl daemon-reload
systemctl enable --now wazuh-agent
for attempt in {1..30}; do
  if grep -q "^status='connected'" /var/ossec/var/run/wazuh-agentd.state 2>/dev/null; then
    echo "$name conectado ao Wazuh"
    exit 0
  fi
  sleep 2
done
echo "Conexão não confirmada. Consulte /var/ossec/logs/ossec.log" >&2
exit 1
