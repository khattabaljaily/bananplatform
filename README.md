# THEHUB

THEHUB is a Django-based multi-tools platform.

Current status:
- The platform now uses a single custom app: `encryption_tool`.
- Home, encryption, learning, practice, history, and chat are all served by the same app.

## Project Structure

- `PROJECT/`: Django project configuration (settings, root urls, wsgi/asgi).
- `apps/encryption_tool/`: Home + encryption features + chat and related pages.

## Routing

- `/`: THEHUB platform home.
- `/translate/`, `/learn/`, `/practice/`, ...: encryption_tool routes.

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
2. Place it under `apps/` and add it to `INSTALLED_APPS`.
3. Add app URLs under `PROJECT/urls.py`.
4. Add a card/link from the home page to that tool.
