# Gunicorn configuration for THEHUB production server
# Place this file in the project root and start with:
#   gunicorn -c gunicorn.conf.py PROJECT.wsgi:application

import multiprocessing

# ── Workers ──────────────────────────────────────────────────
workers = multiprocessing.cpu_count() * 2 + 1
worker_class = "sync"

# ── Timeout ───────────────────────────────────────────────────
# Must be > DeepSeek API timeout (60s) + room for slow responses
timeout = 120          # seconds — kills workers that hang beyond this
graceful_timeout = 30  # seconds to finish in-flight requests on reload
keepalive = 5

# ── Binding ───────────────────────────────────────────────────
bind = "127.0.0.1:8000"

# ── Logging ───────────────────────────────────────────────────
accesslog = "-"
errorlog  = "-"
loglevel  = "info"

# ── Security ──────────────────────────────────────────────────
limit_request_line   = 4094
limit_request_fields = 100
