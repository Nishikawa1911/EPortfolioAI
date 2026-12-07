#!/usr/bin/env bash
# Render-де сайтты іске қосу.
# Тегін тарифте диск тұрақты емес: сервер қайта қосылғанда дерекқор жаңадан жасалады,
# сондықтан әкімші әр іске қосылғанда орта айнымалыларынан қайта қосылады (бар болса - өткізіледі).
set -u
cd "$(dirname "$0")/.."

if [ -n "${EPORTFOLIO_ADMIN_EMAIL:-}" ] && [ -n "${EPORTFOLIO_ADMIN_PASSWORD:-}" ]; then
  python - <<'PY' || echo "Әкімші қосылмады (бұрыннан бар болуы мүмкін) - жалғастырамыз."
import os, sys
from app.create_admin import main
sys.exit(main(["--email", os.environ["EPORTFOLIO_ADMIN_EMAIL"],
               "--name", os.environ.get("EPORTFOLIO_ADMIN_NAME", "Әкімші")],
              password=os.environ["EPORTFOLIO_ADMIN_PASSWORD"]))
PY
fi

exec python -m uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
