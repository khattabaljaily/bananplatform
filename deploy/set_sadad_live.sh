#!/bin/bash
# Switch SADAD top-ups from the sandbox to REAL money. Run on the server as the project user.
# The live secret key is typed at a hidden prompt: it never appears on screen, in shell history or in chat.
#   1. backs up secrets.json   2. stores SADAD_LIVE_KEY and sets SADAD_LIVE true   3. restarts the services
# To go back to the sandbox: python3 -I -c with SADAD_LIVE removed, or restore the backup it prints.
set -euo pipefail
cd /home/enjaz/projects/bananplatform

read -rsp "SADAD LIVE secret key (hidden): " KEY; echo
[ -n "$KEY" ] || { echo "empty key, nothing changed"; exit 1; }
case "$KEY" in *[[:space:]]*) echo "the key contains spaces, nothing changed"; exit 1;; esac

BACKUP=/home/enjaz/backups/bananplatform-secrets-prelive-$(date +%Y%m%d-%H%M%S).json
cp -p secrets.json "$BACKUP"; chmod 600 "$BACKUP"

SADAD_KEY="$KEY" python3 -I - <<'EOF'
import json, os
d = json.load(open("secrets.json"))
test = d.get("SADAD_TEST_KEY", "")
key = os.environ["SADAD_KEY"]
if key == test:
    raise SystemExit("this is the TEST key; paste the LIVE key. Nothing changed.")
if not d.get("SADAD_MERCHANT_ID"):
    raise SystemExit("SADAD_MERCHANT_ID is missing. Nothing changed.")
d["SADAD_LIVE_KEY"] = key
d["SADAD_LIVE"] = True
json.dump(d, open("secrets.json", "w"), indent=2, ensure_ascii=False)
open("secrets.json", "a").write("\n")
print("saved: live key length", len(key), "| SADAD_LIVE = true")
EOF
unset KEY

sudo -n systemctl restart bananplatform bananplatform-worker
sleep 4
systemctl is-active bananplatform bananplatform-worker
echo "backup of the previous secrets: $BACKUP"
echo "Live mode is ON: the next top-up is real money. Test with the smallest pack (10 QAR)."
