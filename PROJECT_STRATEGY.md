# ENJAZPLATFORM Project Strategy Reference

This file is the working reference before any edit, feature, or new app creation.

## 1) UI and Layout Strategy (Current)
- Use the shared base template: apps/core/templates/core/base.html.
- Keep layout consistency across apps with shared classes and spacing patterns.
- Keep primary action buttons consistent with secondary action buttons in height and spacing.
- In CV Builder editor pages, preserve:
  - Desktop equal-height sidebar and form layout.
  - Mobile sticky section switcher for quick navigation.

## 2) Global Message Strategy (Success, Warning, Error)
- Use centered floating global messages only (not scattered inline page-level alerts for process feedback).
- Message location: centered fixed viewport near top of screen.
- Message behavior:
  - Modern visual style.
  - Auto-hide after 5 seconds.
  - Manual close button remains available.
- Global implementation lives in:
  - apps/core/templates/core/base.html
  - static/css/app.css
- For JavaScript process feedback, use showStatus(message, isError).
- Keep field-level validation errors near fields when needed, but process/result feedback should use floating messages.

## 3) Interaction Strategy: AJAX/API First (No Full Page Reloads)
Goal: no page reload and no navigation away after CRUD/process actions.

Current baseline implementation:
- Shared partial navigation is enabled in the base shell to refresh content instead of full-page reload for internal navigation.
- Main implementation lives in:
  - apps/core/templates/core/base.html
- Shared behavior:
  - Internal links/forms use partial content swap.
  - Browser history back/forward is supported.
  - Full-page navigation remains for excluded routes like file exports/downloads.

Rules:
- New work should prefer API/AJAX flows over standard form post + redirect.
- UI updates should happen in-place after API success/failure.
- Use global floating messages for operation result feedback.
- Keep loaders and disabled states during requests.
- Return structured JSON from endpoints for frontend handling.
- Do not bypass the shared partial-navigation layer unless a route is intentionally excluded.

Recommended response shape:
- success: {"ok": true, "message": "...", "data": {...}}
- failure: {"ok": false, "error": "...", "errors": {...}}

Implementation checklist per feature:
1. Add/adjust endpoint for JSON response.
2. Submit with fetch/AJAX from frontend.
3. Update DOM without full reload.
4. Show floating success/error via showStatus.
5. Keep accessibility and keyboard behavior intact.

## 4) Migration Plan for Existing Pages
- Phase 1: keep current pages working while adding parallel AJAX handlers.
- Phase 2: switch forms/actions to AJAX one page at a time.
- Phase 3: remove old redirect-based behavior when stable.
- Validate each phase with manage.py check and user flow testing.

## 5) Dark Mode Rules
- Bootstrap `.btn-close m-0` uses a dark SVG by default — it is invisible on dark backgrounds. The global fix in `static/css/app.css` applies `filter: invert(1)` on `:root` (dark mode) and resets to default for `[data-theme="light"]`.
- Native browser date/month/time input icons (calendar, clock) must also be light on dark backgrounds. Apply `color-scheme: dark` to those input types under `:root` and `color-scheme: light` under `[data-theme="light"]`. Both rules live in `static/css/app.css`.
- Never rely on browser defaults for icon colors inside themed surfaces — always explicitly set `color-scheme` or `filter` where needed.

## 6) Guardrails Before Any New Edit
Before editing any page/app:
1. Read this file.
2. Reuse existing shared design patterns.
3. Keep message UX centered floating with 5-second auto-hide.
4. Prefer AJAX/API flow and avoid full page refresh after actions.
5. Keep changes incremental and backward-safe.
6. For navigation and forms, default to shared partial navigation behavior and only opt out intentionally.
7. **Never use `alert()`, `confirm()`, or `prompt()` anywhere in the project.** All confirmations (especially delete confirmations) must use a Bootstrap modal dialog. All process/result feedback must use `showStatus()`.
8. **Every list of records (experience, education, skills, etc.) must have three action buttons per entry: view (eye), edit (pen), delete (trash).** The view button opens a modal showing the full record details. The delete button opens a confirmation modal before submitting.

## 6) Record Action Button Pattern
Every entry list in the CV builder (and any future app) must follow this pattern:
- **View (eye icon):** `<button type="button" class="btn-view-entry" onclick="openViewById('prefix-{{ obj.pk }}')" title="View"><i class="fas fa-eye"></i></button>`
  - A hidden `<div id="view-data-prefix-{{ obj.pk }}" class="d-none" data-title="...">` per entry contains the formatted modal body.
  - `openViewById(pk)` is a global function defined in `base_editor.html`.
- **Edit (pen icon):** Link to `?edit={{ obj.pk }}` — uses class `btn-delete-entry`.
- **Delete (trash icon):** `<button type="button" class="btn-delete-entry" onclick="openDeleteModal(this)" data-label="{{ obj.name }}">` inside a `<form method="post">`.
  - `openDeleteModal(btn)` reads `data-label`, shows confirmation modal, and on confirm calls `form.requestSubmit()`.
  - Both modal helpers (`openViewById`, `openDeleteModal`) are defined once in `base_editor.html`.
- For compact chip/tag items (Skills, Languages), use the same three-button pattern with smaller inline styles.
