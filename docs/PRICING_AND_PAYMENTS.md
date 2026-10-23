# Pricing, cost guarantee and payments

## Principle
Every AI service is sold at a price that **covers its worst possible cost** plus failures, card fees and profit.
The guarantee holds per use, whatever the user sends, because the worst case is *bounded in code*.

    price ≥ worst-case provider cost × 1.10 (failures) × 1.10 (card fees) × 1.30 (profit)      ≈ ×1.573

Multipliers: `settings.PRICING_FAILURE_ALLOWANCE / PRICING_FEE_ALLOWANCE / PRICING_MARGIN`.
Provider prices: `settings.AI_PRICING_USD_PER_M` (LLMs, per 1M tokens) and `STT_PRICING_USD_PER_MIN` – **verify against billing pages**.

## How the bound is enforced
* `apps/credits/limits.py` – one `Limit` per service: model, calls, max input tokens, max output tokens, images, audio seconds, max units.
* `apps/credits/llm.py` – the ONLY DeepSeek client (text and vision, one model: `deepseek-flash`, thinking disabled). Caps `max_tokens`, refuses oversized inputs and extra calls
  (`calls × units`) before spending anything, retries once, records every call in `AIUsage`.
* Vision (`intake_vision`): ≤4 images (counted as 1024 tokens each), output ≤8000 tokens. Voice: duration measured locally with PyAV
  **before** the provider is called (>3:05 refused, unreadable audio refused). Translation: billed per ~1500-word chunk, ≤20 chunks.
* `apps/credits/pricing.py` – turns limits + provider prices into `max_cost_usd`, `floor_points`. `ServiceCost.get_cost()` returns
  `max(configured price, floor)`: even a stale or wrongly edited price can never undercharge. The admin refuses to save a lower price.
* `manage.py pricing_report` – per service: worst cost, floor, price, worst-case margin, measured average cost/margin. Run it after
  any provider price change; it also flags services without declared limits.

### Adding a new priced service (checklist)
1. Add an entry to `SERVICE_COST_DEFAULTS` (credits/models.py) and a `Limit` in `limits.py` (a test fails if one is missing).
2. Call the model only through `credits.llm.chat` (or record usage with `credits.usage.record_usage` for other providers) inside
   `charged()` / `job_run()` so the call is linked to the user and capped.
3. Run `pricing_report`; raise the price if it is below the floor.

## Charging and refunds (`apps/credits/charging.py`)
`with charged(user, key): … ch.success()` deducts first and **refunds unless success is declared** (exceptions included).
`job_run(user, key, paid=…)` does the same for two-step jobs (charged on creation, executed later).
Free-period users and superusers are never charged or refunded. All apps use it; the AI-endpoint decorator in cv_builder does too.

## Units
Balances/prices are stored as integer points, **1 point = $0.001**, shown everywhere in US dollars (`{{ x|usd }}`, `{% price 'key' %}`, JS `fmtUsd`).
`PointsConfig.points_per_dollar` is fixed at 1000 (the admin rejects other values).

## Stripe top-ups (`apps/credits/payments.py`)
Hosted Stripe Checkout, one-time payments, USD only. Packs: `settings.TOPUP_PACKS_USD` (default $10/$25/$50/$100 – a $10 minimum keeps
card fees ≈8% inside the 10% fee allowance; a $5 pack needs a ~12% allowance).

Money rules: the balance is credited **only** from a Stripe-verified paid session (signed webhook, or the success page re-reading the
session from Stripe), after re-checking amount, currency and user against our `TopUp` row; crediting is idempotent; refunds take
the points back (never below zero, shortfall noted); a dispute takes the points back and restores them if won.

### Go-live steps (needs your Stripe account)
1. Stripe Dashboard → Developers → API keys: copy the secret key (`sk_live_…`; use `sk_test_…` first).
2. Developers → Webhooks → Add endpoint `https://<domain>/credits/stripe/webhook/` with events:
   `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `checkout.session.async_payment_failed`,
   `checkout.session.expired`, `charge.refunded`, `charge.dispute.created`, `charge.dispute.closed`. Copy the signing secret (`whsec_…`).
3. Add to `secrets.json` on the server: `"STRIPE_SECRET_KEY": "sk_…"`, `"STRIPE_WEBHOOK_SECRET": "whsec_…"`; restart the service.
4. Test mode: pay with card `4242 4242 4242 4242`, any future date/CVC; check the balance and Admin → Top ups.
5. Settings → Emails: enable "Successful payments" receipts. Decide on Stripe Tax (`STRIPE_AUTOMATIC_TAX`) and your refund policy.
Note: Stripe is not available for businesses registered in every country (check Qatar/Sudan eligibility; a supported entity may be needed).

### Payment Links only (no API key)
The Stripe account belongs to JOVIA SAT LTD, which shares Payment Links and the webhook signing secret, not an API key.
`secrets.json`: `"STRIPE_WEBHOOK_SECRET": "whsec_…"` and `"STRIPE_PAYMENT_LINKS": {"5": "https://buy.stripe.com/…", …}`.
Each link: one fixed price per pack (exact amount, USD, tax included), quantity 1 not adjustable, no promotion codes,
after payment redirect to `https://<domain>/credits/checkout/success/?session_id={CHECKOUT_SESSION_ID}`.
The signed webhook alone creates and credits the TopUp (`payments.links_enabled()`); the success page shows
"Confirming…" and reloads until it arrives. Without the webhook secret no link is shown (we could not confirm payment).

## Open policy decisions
* Free credit at sign-up: `accounts.register_view` currently gives a hard-coded 1000 points ($1.00) to every new account
  (labelled "عملية شحن"); the `new_user_gift` setting (50 on the server) is not used there. Decide the amount and add email verification.
* Per-CV pass / subscription pricing is not built yet (the wallet is pay-as-you-go).
* The OCR tool (`ocr_tools`) still uses Tesseract, which is unusable for Arabic – consider vision (see CV_BUILDER_V2.md).

## Price levels (since 2026-10-21)
The smallest price is **$0.1** (100 points); prices are shown with the fewest decimals ($0.1, $0.25).
- $0.1: headline, summary, experience/project text, skills, rewrite, coach, design pick, OCR, PDF→Word
- $0.2: document read, CV upload, ATS, JD match, skills gap
- $0.5: photo/scan read, cover letter, interview questions, translation (per ~1500-word chunk)
- $1: translate resume, summarize document, compare devices/cars, CV analysis, voice note
- $2: generate contract
These sit far above the cost floors (`manage.py pricing_report`), so the floors only matter if provider prices rise.
Migration `credits.0007_price_levels` sets them on existing databases; admin can still change any price (never below its floor).

## Welcome balance and the 2026-10-21 reset
New users get **$1** (`PointsConfig.new_user_gift = 1000`, set by migration `credits.0008`). `manage.py reset_credits [--apply]`
(dry run by default) sets every balance to $1 and rebuilds the points history as one "Starting balance" row per user;
resumes, files, jobs, Stripe top-ups and AIUsage are untouched.
