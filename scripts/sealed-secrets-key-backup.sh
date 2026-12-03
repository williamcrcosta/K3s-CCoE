#!/bin/bash
# Exporta TODAS as chaves do sealed-secrets (ativas + antigas) pro NFS do pve.
# O controller rotaciona a chave a cada ~30d; SealedSecrets antigos so abrem
# com a chave da epoca — por isso o export e do conjunto completo.
set -euo pipefail
export KUBECONFIG=/etc/rancher/rke2/rke2.yaml
K=/var/lib/rancher/rke2/bin/kubectl
DEST=/mnt/longhorn-backup/sealed-secrets-keys/sealed-secrets-keys.yaml

mountpoint -q /mnt/longhorn-backup

$K get secret -n kube-system -l sealedsecrets.bitnami.com/sealed-secrets-key -o yaml \
  | python3 -c "
import sys, yaml
doc = yaml.safe_load(sys.stdin)
for i in doc.get('items', []):
    m = i['metadata']
    for k in ['resourceVersion','uid','creationTimestamp','ownerReferences','managedFields','annotations','selfLink']:
        m.pop(k, None)
    i.pop('status', None)
yaml.safe_dump(doc, sys.stdout, allow_unicode=True)
" > "$DEST.tmp"

chmod 600 "$DEST.tmp"
mv "$DEST.tmp" "$DEST"
echo "$(date -Is) exported $(grep -cE 'name: sealed-secrets-key' $DEST) keys"
