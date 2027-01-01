#!/bin/sh
# Back up the database and the uploaded files into ./backups and keep the last 14 of each.
#   ./infra/backup.sh          crontab: 30 2 * * * cd /opt/careersync && ./infra/backup.sh
set -eu
cd "$(dirname "$0")/.."
umask 077
mkdir -p backups
stamp=$(date +%Y%m%d-%H%M%S)

docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "backups/db-$stamp.dump.part"
docker compose exec -T backend tar -C /srv/var/uploads -cf - . > "backups/uploads-$stamp.tar.part"
# Only finished backups get their final name.
mv "backups/db-$stamp.dump.part" "backups/db-$stamp.dump"
mv "backups/uploads-$stamp.tar.part" "backups/uploads-$stamp.tar"

for kind in db uploads; do
    ls -1t backups/$kind-*.dump backups/$kind-*.tar 2>/dev/null | tail -n +15 | xargs -r rm --
done
echo "Saved backups/db-$stamp.dump and backups/uploads-$stamp.tar"
