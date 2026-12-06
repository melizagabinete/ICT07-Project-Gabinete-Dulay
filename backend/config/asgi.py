import os
import sys
from pathlib import Path
from django.core.asgi import get_asgi_application

# Vercel imports this file from the repository root without running manage.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_asgi_application()
