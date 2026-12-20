#!/bin/bash
# One-command setup of the MillDesk DEMO on a free PythonAnywhere account.
# Run in a PythonAnywhere "Bash console":
#   git clone https://github.com/akkalasrestadeepgoud333-code/milldesk.git && bash milldesk/deploy/pythonanywhere.sh
set -e
APP="$HOME/milldesk"
VENV="$HOME/.virtualenvs/milldesk"
PA_DOMAIN="${PYTHONANYWHERE_DOMAIN:-pythonanywhere.com}"
if [ "$PA_DOMAIN" = "pythonanywhere.com" ]; then SITE="$USER.pythonanywhere.com"; API_HOST="www.pythonanywhere.com";
else SITE="$USER.$PA_DOMAIN"; API_HOST="$PA_DOMAIN"; fi
PY=$(command -v python3.13 || command -v python3.12 || true)
if [ -z "$PY" ]; then
  echo "Python 3.12+ not found. Account page > System image: choose the newest image, then run this again."; exit 1
fi

echo "== 1/4 Installing (takes 2-4 minutes) =="
cd "$APP"
[ -d "$VENV" ] || "$PY" -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r requirements.txt

echo "== 2/4 Building the demo data =="
export MILLDESK_DB=demo
"$VENV/bin/python" manage.py migrate --noinput >/dev/null
"$VENV/bin/python" manage.py seed_demo
"$VENV/bin/python" manage.py collectstatic --noinput >/dev/null

echo "== 3/4 Creating the website $SITE =="
PYVER="python$("$PY" -c 'import sys;print(f"{sys.version_info[0]}{sys.version_info[1]}")')"
WSGI="/var/www/${SITE//./_}_wsgi.py"
if [ -n "$API_TOKEN" ]; then
  API="https://$API_HOST/api/v0/user/$USER/webapps"
  AUTH="Authorization: Token $API_TOKEN"
  curl -s -o /dev/null -H "$AUTH" -X POST "$API/" -d "domain_name=$SITE" -d "python_version=$PYVER" || true
  curl -s -o /dev/null -H "$AUTH" -X PATCH "$API/$SITE/" -d "virtualenv_path=$VENV" -d "force_https=true"
  curl -s -o /dev/null -H "$AUTH" -X POST "$API/$SITE/static_files/" -d "url=/static/" -d "path=$APP/staticfiles/" || true
fi
cat > "$WSGI" <<PYEOF
import os, sys
sys.path.insert(0, "$APP")
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
os.environ["MILLDESK_DB"] = "demo"
os.environ["MILLDESK_ORIGINS"] = "https://$SITE"
os.environ["MILLDESK_HTTPS"] = "1"
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
PYEOF

echo "== 4/4 Starting =="
if [ -n "$API_TOKEN" ]; then
  curl -s -o /dev/null -w "reload: %{http_code}\n" -H "Authorization: Token $API_TOKEN" -X POST "https://$API_HOST/api/v0/user/$USER/webapps/$SITE/reload/"
  echo
  echo "DONE. Your link:  https://$SITE"
  echo "Logins: manager / clerk / owner   password: demo1234"
else
  echo
  echo "Almost done. No API token was found, so finish on the Web tab:"
  echo "  1. Web tab > Add a new web app > Next > Manual configuration > $PYVER"
  echo "  2. Virtualenv: $VENV"
  echo "  3. Static files: URL /static/  Directory $APP/staticfiles/"
  echo "  4. Run this script again (it writes the WSGI file), then press the green Reload button."
  echo "  Your link will be: https://$SITE"
fi
