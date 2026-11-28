#!/bin/bash
# Run Banan's platform locally: http://bananplatform.com:8001  (secrets.json, database `platform_banan_dev`)
#   ./dev.sh                 run the server
#   ./dev.sh migrate         apply migrations (also seeds the CV template)
#   ./dev.sh shell|test|check ...   any manage.py command
# The server run opens a separate Chrome window that maps bananplatform.com to this machine, so /etc/hosts stays untouched.
cd "$(dirname "$0")"
PY=.env/bin/python
if [ "${1:-runserver}" = migrate ]; then
  $PY manage.py migrate --noinput && exec $PY manage.py seed_cv_templates
fi
if [ "$#" -eq 0 ]; then
  if command -v google-chrome >/dev/null; then
    (sleep 4; google-chrome --user-data-dir=/tmp/banan-dev-chrome --host-resolver-rules="MAP bananplatform.com 127.0.0.1" \
       http://bananplatform.com:8001/ >/dev/null 2>&1 &)
  fi
  exec $PY manage.py runserver 8001
fi
exec $PY manage.py "$@"
