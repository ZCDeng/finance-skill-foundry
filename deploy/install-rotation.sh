#!/bin/bash
# Install only the DevWorker host job. Never restart the application or Docker.
set -euo pipefail
umask 077
src=$(cd -- "$(dirname -- "$0")" && pwd)
cd /opt/fa-foundry
test "$(id -u)" = 0
test -L current
test -d releases
test -d backups
test -x promote
test ! -L maintenance
for tool in zstd tar docker flock python3 systemd-analyze systemctl; do
  command -v "$tool" >/dev/null
done
units=(fa-foundry-rotate.{service,path,timer})
systemd-analyze verify --man=no "${units[@]/#/$src/}"
python3 -I "$src/rotate.py"

# Share a directory lock with the final rotation step. Keep existing release logic.
exec 8<backups
flock -n 8
exec 9<releases
flock -n 9
install -d -m 700 maintenance
if ! grep -Fxq 'exec 9</opt/fa-foundry/releases' promote; then
  test "$(grep -cx 'cd /opt/fa-foundry' promote)" = 1
  if grep -qE '(^|[^0-9])9[<>]|flock' promote; then
    echo 'Review the existing deployment lock before installing.' >&2
    exit 1
  fi
  cp -p --no-clobber promote "maintenance/promote.before-rotation"
  sed '/^cd \/opt\/fa-foundry$/a exec 9</opt/fa-foundry/releases\nflock -w 120 9' promote >maintenance/promote.new
  chmod 700 maintenance/promote.new
  bash -n maintenance/promote.new
  mv -f maintenance/promote.new promote
fi
grep -Fxq 'flock -w 120 9' promote
install -m 600 "$src/rotate.py" maintenance/rotate.py.new
mv -f maintenance/rotate.py.new maintenance/rotate.py
for unit in "${units[@]}"; do
  install -m 644 "$src/$unit" "/etc/systemd/system/$unit"
done
exec 9<&-
exec 8<&-
systemctl daemon-reload
systemctl enable --now fa-foundry-rotate.path fa-foundry-rotate.timer
systemctl start --no-block fa-foundry-rotate.service
