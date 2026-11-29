#!/bin/bash
# Update bananplatform on the server. Run on the server as the project user after reading the diff.
set -euo pipefail
cd /home/banan/projects/bananplatform
git pull --ff-only
.env/bin/pip install -q -r requirements.txt
.env/bin/python manage.py check
.env/bin/python manage.py migrate --noinput
.env/bin/python manage.py collectstatic --noinput
sudo -n systemctl restart bananplatform bananplatform-worker
sleep 4
systemctl is-active bananplatform bananplatform-worker
