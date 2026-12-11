#!/usr/bin/env bash
# One-time, idempotent setup of the shared EC2 host for the document API:
# a swap file (the host has 2 GB of RAM shared by two APIs) and the nightly database backup.
# Usage (as root): bash deploy/host-setup.sh <backup-bucket>
set -euo pipefail
BUCKET="${1:?usage: host-setup.sh <backup-bucket>}"

if ! swapon --show | grep -q /swapfile; then
  [ -f /swapfile ] || fallocate -l 2G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo "Swap enabled"
fi
sysctl -q vm.swappiness=10
echo 'vm.swappiness=10' > /etc/sysctl.d/90-docai-swap.conf

cat > /etc/cron.d/docai-backup <<CRON
# Nightly PostgreSQL backup to S3 (deploy/backup-db.sh in the document AI repository)
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
BACKUP_BUCKET=${BUCKET}
15 7 * * * root bash /opt/docai/deploy/backup-db.sh >> /var/log/docai-backup.log 2>&1
CRON
chmod 644 /etc/cron.d/docai-backup
echo "Backup cron installed (07:15 UTC daily) for bucket ${BUCKET}"
