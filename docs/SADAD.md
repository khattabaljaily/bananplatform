# SADAD (riyal top-ups)

Code: `apps/credits/sadad.py`, views in `apps/credits/payment_views.py`, tests `apps/credits/tests_sadad.py`.
Docs: https://developer.sadad.qa/web-checkout_2.1/ (Web Checkout 2.1). There is no status API: callback + webhook only.

## secrets.json

| key | value |
|---|---|
| `SADAD_MERCHANT_ID` | merchant ID from the panel |
| `SADAD_TEST_KEY` | test secret key (sandbox, no real money) |
| `SADAD_LIVE_KEY` | live secret key |
| `SADAD_LIVE` | `true` only on the live site; otherwise the test key is used |
| `SADAD_WEBSITE` | optional, default `bananplatform.com` |

## Panel (panel.sadad.qa → Payment Gateway)

- Configure API → domain: `bananplatform.com` (and `www.bananplatform.com`).
- Webhook: `https://bananplatform.com/credits/sadad/webhook/`

## What the sandbox really accepts (tried 2026-11-29; the docs differ)

- Signature = SHA-256 of key + values sorted by key (byte order, like PHP `ksort`), **lowercase hex**.
  The uppercase form shown on the docs' signature page is rejected ("Checksumhash did not match").
- `CUST_ID` is optional (accepted with or without it, as long as it is signed when sent).
- A `productdetail[0][...]` line is required; without it: "Amount must be greater than 1". It is not signed.
- `CALLBACK_URL` must be `https://`; an `http://` one gives "Something went wrong".
- The callback is a cross-site POST from the customer's browser, so it carries no session cookie: it is
  checksum-verified, then redirects to the logged-in result page.
- Webhook must always answer 200 `{"status": "success"}`.

Not yet tried end to end: a paid sandbox transaction (test cards come from SADAD support on request), and the
callback/webhook checksum on real SADAD messages.
