# THEHUB

THEHUB is a Django-based multi-tools platform.

Current status:
- The existing encryption tool remains available in the `translator` app.
- A new platform entry app `hub` is added to host and list all tools.
- Future ideas can be implemented as separate Django apps and registered in the hub.

## Project Structure

- `remaz/`: Django project configuration (settings, root urls, wsgi/asgi).
- `hub/`: Platform home and tools catalog.
- `translator/`: Current encryption, translation flow, file processing, and chat features.

## Routing

- `/hub/`: THEHUB platform home.
- `/`: existing translator tool routes (kept for compatibility).

## First-Time Setup

1. Install dependencies:

	pip install -r requirements.txt

2. Ensure database config in `secrets.json` points to your MySQL database (already set to `thehub`).

3. Run migrations:

	python manage.py migrate

4. Optional admin user:

	python manage.py createsuperuser

5. Start server:

	python manage.py runserver

## Scaling Pattern

For each new tool idea:

1. Create a new app.
2. Add it to `INSTALLED_APPS`.
3. Add app URLs under `remaz/urls.py`.
4. Add a card/link from `hub` home to that tool.
