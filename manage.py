#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys


def _ensure_homebrew_libs():
    """Let WeasyPrint find Homebrew's pango/gobject on macOS.

    `./manage.py` runs through /usr/bin/env, and macOS strips DYLD_* variables
    from protected binaries, so set the path here and re-exec once.
    """
    brew_lib = '/opt/homebrew/lib'
    if sys.platform != 'darwin' or not os.path.isdir(brew_lib):
        return
    paths = os.environ.get('DYLD_FALLBACK_LIBRARY_PATH', '').split(':')
    if brew_lib in paths:
        return
    os.environ['DYLD_FALLBACK_LIBRARY_PATH'] = ':'.join(filter(None, paths + [brew_lib]))
    os.execv(sys.executable, [sys.executable] + sys.argv)


def main():
    """Run administrative tasks."""
    _ensure_homebrew_libs()
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'PROJECT.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
