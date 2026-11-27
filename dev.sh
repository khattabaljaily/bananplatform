#!/bin/bash
# Run one edition of the platform locally (one code base, two instances like the server):
#   ./dev.sh enjaz            Enjaz/JOVIA edition, http://localhost:8000      (secrets.json, database `platform`)
#   ./dev.sh banan            Banan's edition,    http://bananplatform.com:8001 (secrets-banan.json, database `platform_banan_dev`)
#   ./dev.sh banan migrate    apply migrations to Banan's local database (also seeds the CV template)
#   ./dev.sh banan shell|test ...   any manage.py command against Banan's local database
# `banan` opens a separate Chrome window that maps bananplatform.com to this machine, so /etc/hosts stays untouched.
cd "$(dirname "$0")"
PY=.env/bin/python
edition="${1:-enjaz}"; shift || true
case "$edition" in
  enjaz)
    exec $PY manage.py "${@:-runserver}" ;;
  banan)
    export ENJAZ_SECRETS="$PWD/secrets-banan.json"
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
    exec $PY manage.py "$@" ;;
  *) echo "usage: ./dev.sh enjaz|banan [manage.py args | migrate]"; exit 2 ;;
esac
