"""The page script as one text: static/projects.js, static/js/*.js and static/app.js in the order index.html loads them
(app.js last). Checks that read the script read all of it, so code can move between the files without a check losing
sight of it. Files are read with Path.read_text, which the front-end mutants in conftest.py patch."""
import re

from yfinder.config import STATIC_DIR


def script_paths():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return [STATIC_DIR / name for name in re.findall(r'<script src="static/((?:js/)?[\w.-]+\.js)"', html)]


def front_end_js():
    return "\n".join(p.read_text(encoding="utf-8") for p in script_paths())
