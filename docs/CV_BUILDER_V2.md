# CV Builder v2 – AI-first redesign

Goal: people should never say "it's easier to just use ChatGPT/Claude". The user brings
their raw material (old CVs, certificates, passport, courses, even their voice); the AI does
the work; the user reviews. Compete on speed, Arabic/Gulf quality, and cost – not on template count.

## Decisions (agreed 2026-10-20)
- Audience: everyone (graduates, Gulf job seekers, career changers).
- Voice input is a focus feature (Arabic dialects → professional text).
- Pricing: **download and building are free; AI features cost points** (shared across all platform services).
  Every AI action must be profitable: price = real provider cost × 5–10. Measure first (`AIUsage`).
- CV Builder stays inside the Enjaz platform (same account, same points).
- Templates: **one parametric layout engine** + AI "design director" picking a professional
  combination (palette, font pair, header style, density, sidebar) per profile; "shuffle" button;
  auto-fit to one page. No hand-written HTML per template; no free-form AI-generated HTML.

## Flow
`Upload anything → read & classify → extract → review → resume` (+ chat for gaps, + voice)

1. **Start page**: multi-file drop zone, paste text, record voice. Accepts old CVs (PDF/DOCX/image),
   academic & course certificates, passport, LinkedIn PDF.
2. **Pipeline**: text extraction (OCR for scans, see `apps/ocr_tools`) → classify each document →
   type-specific extraction to JSON → merge and de-duplicate across files → conflicts shown to the user.
3. **Passport**: parsed locally from the MRZ lines – **never sent to an LLM**. Used only to verify
   name spelling / nationality / date of birth. Passport number is not put on the CV by default.
   Image is deleted right after extraction.
4. **Review screen**: every field shows its source and a confidence flag; items are marked
   *manual / from a document / written by AI* (`ProvenanceMixin`).
5. **Gap chat**: AI asks for missing/weak facts ("how many people did you manage?"). Numbers come
   from the user, not the model (anti-hallucination).
6. **Voice**: browser recording → speech-to-text (Arabic dialects) → same pipeline. Needs an external
   STT vendor (DeepSeek has no audio) – compare accuracy/price before choosing.
7. **Editor**: live preview beside the forms first; click-to-edit directly on the preview second.

## Privacy rules
- Originals are deleted after `SourceDocument.RETENTION_DAYS` (30) by `manage.py purge_source_documents`
  (schedule it daily). Extracted structured data stays with the resume.
- Users must be told, before upload, that text is processed by an external AI provider.
- Passport data never reaches the LLM.

## Build order
1. ✅ Cost tracking (`credits.AIUsage`, `manage.py ai_margin_report`) + `SourceDocument` + provenance.
2. Start page: upload CVs/certificates/courses + review screen.
3. Passport (MRZ, local) + gap chat.
4. Live preview beside the editor.
5. Layout engine replacing the six hand-written templates.
6. Voice.

## Cost tracking
- `apps/credits/usage.py`: `record_usage()` stores tokens + USD cost per LLM call; `usage_context()`
  links calls to the user/service and attaches the points charged (0 if refunded).
- Prices live in `settings.AI_PRICING_USD_PER_M` – **verify against the provider's billing page**.
- `manage.py ai_margin_report --days 30` → per-service cost, revenue (points ÷ points_per_dollar), margin.
- Only `cv_builder` is wired so far. Other apps still have their own DeepSeek clients
  (contracts, translator, summarizer, cv_analyzer, comparator, car_comparator) – migrate them to one
  shared client so margins are visible platform-wide.
