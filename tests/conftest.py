import os
import sys

ROOT = os.path.dirname(os.path.dirname(__file__))
sys.path[:0] = [ROOT, os.path.join(ROOT, "webapp")]
for k in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "DATABASE_URL", "RENDER"):
    os.environ.pop(k, None)
