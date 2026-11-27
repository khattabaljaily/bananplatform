#!/bin/bash
# Update both instances of enjazplatform on the server from one checkout: Enjaz/JOVIA (secrets.json, database `platform`) and
# Banan's edition (secrets-banan.json, its own database). Run on the server as the project user after reading the diff.
set -euo pipefail
cd /home/enjaz/projects/enjazplatform
git pull --ff-only
.env/bin/pip install -q -r requirements.txt
.env/bin/python manage.py check
.env/bin/python manage.py migrate --noinput
ENJAZ_SECRETS=/home/enjaz/projects/enjazplatform/secrets-banan.json .env/bin/python manage.py migrate --noinput
.env/bin/python manage.py collectstatic --noinput
sudo -n systemctl restart enjazplatform enjazplatform-worker enjazplatform-banan enjazplatform-banan-worker
sleep 4
systemctl is-active enjazplatform enjazplatform-worker enjazplatform-banan enjazplatform-banan-worker
