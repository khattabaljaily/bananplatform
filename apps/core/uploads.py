import os
import re


def display_name(stored_name):
    """An uploaded file's name as the user chose it: no storage folders, and no
    random suffix Django adds to duplicate names (MyPassPort_WEqeHC5.pdf -> MyPassPort.pdf)."""
    name = os.path.basename(stored_name or '')
    m = re.search(r'_([A-Za-z0-9]{7})(\.\w+)$', name)
    if m:
        tag = m.group(1)
        looks_random = any(c.isdigit() for c in tag) or sum(c.isupper() for c in tag) >= 2
        if looks_random and not tag.isdigit():
            name = name[:m.start()] + m.group(2)
    return name
