"""
CV Builder views, split by area:

  resumes  – dashboard, create/import, duplicate/rename/delete, public, translate
  editor   – per-section edit + delete-item views
  export   – preview and PDF export
  intake   – smart start: upload documents, review, create resume
  coach    – resume coach: asks for missing facts, writes only from the answers
  live     – live preview of unsaved editor changes (render in a transaction, roll back)
  design   – smart design: manual choices, shuffle, AI pick, fit to one page
  ai       – AI endpoints (credits are charged and auto-refunded on failure)
  helpers  – shared helpers (credits, ownership, render context, QR)
"""
from .helpers import (  # noqa: F401  (re-exported for apps.core and others)
    DEFAULT_TEMPLATE_DEFINITIONS,
    _SITE_QR_B64,
    _active_resume_templates,
    _resume_render_context,
)
from .resumes import *  # noqa: F401,F403
from .editor import *  # noqa: F401,F403
from .export import *  # noqa: F401,F403
from .ai import *  # noqa: F401,F403
from .intake import *  # noqa: F401,F403
from .coach import *  # noqa: F401,F403
from .live import *  # noqa: F401,F403
from .design import *  # noqa: F401,F403
