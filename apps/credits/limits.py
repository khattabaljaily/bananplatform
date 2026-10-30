"""
Hard limits per priced service. This is the single source of truth for "the most one charge can cost us":
the LLM client enforces these caps (max_tokens, input size, number of calls) and apps/credits/pricing.py
turns them into a worst-case cost and a minimum price.

If a service is not listed here it is NOT guaranteed to be covered – add it before selling it.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Limit:
    model: str = 'deepseek-chat'   # key into settings.AI_PRICING_USD_PER_M; 'none' = local compute only
    calls: int = 1                 # LLM calls allowed per unit
    in_tokens: int = 0             # max input tokens per call (estimated from characters, see llm.estimate_tokens)
    out_tokens: int = 0            # max_tokens per call (enforced)
    images: int = 0                # images per call (vision)
    audio_seconds: int = 0         # speech-to-text seconds per unit (enforced before sending)
    max_units: int = 1             # units one charge may cover (e.g. translation chunks)
    per_unit: bool = False         # price scales with units (configured price is per unit) instead of one flat price


DEEPSEEK = 'deepseek-chat'
VISION = 'vision'                   # image input; same DeepSeek model (settings.DEEPSEEK_MODEL)
LOCAL = 'none'

LIMITS: dict[str, Limit] = {
    # ── CV builder: small text helpers ──
    'summary':             Limit(in_tokens=1500, out_tokens=500),
    'headline':            Limit(in_tokens=600,  out_tokens=150),
    'exp_description':     Limit(in_tokens=1500, out_tokens=700),
    'proj_description':    Limit(in_tokens=1500, out_tokens=600),
    'skill_suggestions':   Limit(in_tokens=1500, out_tokens=700),
    'rewrite':             Limit(in_tokens=2500, out_tokens=900),
    'cover_letter':        Limit(in_tokens=4500, out_tokens=1500),
    'coach_polish':        Limit(in_tokens=3500, out_tokens=1000),
    'design_ai':           Limit(in_tokens=1200, out_tokens=300),
    # ── CV builder: whole-resume analysis ──
    'ats_score':           Limit(in_tokens=12000, out_tokens=1500),
    'ats_improve':         Limit(in_tokens=12000, out_tokens=1500),
    'jd_match':            Limit(in_tokens=14000, out_tokens=1500),
    'skills_gap':          Limit(in_tokens=14000, out_tokens=1500),
    'interview_questions': Limit(in_tokens=14000, out_tokens=2000),
    'translate_resume':    Limit(in_tokens=12000, out_tokens=8000),
    'upload_cv':           Limit(in_tokens=8000,  out_tokens=4096),
    # ── CV builder: smart start ──
    'intake_doc':          Limit(in_tokens=8000,  out_tokens=4096),
    'intake_vision':       Limit(model=VISION, in_tokens=1500, out_tokens=8000, images=4),
    'intake_voice':        Limit(in_tokens=8000,  out_tokens=4096, audio_seconds=180),
    # ── other apps ──
    'summarize':           Limit(in_tokens=16000, out_tokens=2000),
    'cv_analyze':          Limit(in_tokens=12000, out_tokens=2000),
    'compare':             Limit(in_tokens=1500,  out_tokens=2000),
    'car_compare':         Limit(in_tokens=1500,  out_tokens=2200),
    'generate_contract':   Limit(in_tokens=5000,  out_tokens=6000),
    'translate':           Limit(in_tokens=6000,  out_tokens=6000, max_units=20),   # unit = one ~1500-word chunk
    # Claude (apps/credits/claude.py); `model` is the Anthropic model id, priced in settings.AI_PRICING_USD_PER_M
    'translate_pdf':       Limit(model='claude-haiku-5-5',  in_tokens=6000, out_tokens=8000,  max_units=20, per_unit=True),   # unit = one ~1500-word chunk
    # premium = Claude Opus at high effort: one build + one review call per page (the review sees the original and the render)
    'translate_premium':   Limit(model='claude-opus-5-5', in_tokens=14000, out_tokens=24000, images=2, calls=2, max_units=10, per_unit=True),   # unit = one page
    'pdf_cleaner_premium': Limit(model='claude-opus-5-5', in_tokens=14000, out_tokens=24000, images=2, calls=2, max_units=10, per_unit=True),   # unit = one page, same engine as translate_premium
    # summaries by Claude: Haiku for the formatted PDF, Opus (high effort) for premium
    'summarize_pdf':       Limit(model='claude-haiku-5-5', in_tokens=16000, out_tokens=4000),
    'summarize_premium':   Limit(model='claude-opus-5-5', in_tokens=16000, out_tokens=16000),
    'translate_glossary':  Limit(model='claude-haiku-5-5', in_tokens=6000, out_tokens=1500),   # one call per document: the shared spelling of names
    'ocr_extract':         Limit(model=VISION, in_tokens=1500, out_tokens=8000, images=4, calls=3),   # up to 12 pages, 4 per call
    'pdf_to_word_cleaner': Limit(model=VISION, in_tokens=1500, out_tokens=8000, images=4, calls=3),   # scanned PDFs go through the AI OCR
}


def for_service(service_key: str) -> Limit | None:
    return LIMITS.get(service_key)
