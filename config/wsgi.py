import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()

from mill.backups import start_daily  # noqa: E402  (needs Django to be ready)

start_daily()
