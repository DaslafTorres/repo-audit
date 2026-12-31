from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "repo_audit" / "static"


def test_hidden_attribute_wins_over_flex_rows() -> None:
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")

    # Lobby controls and the approval row rely on the hidden attribute. A
    # display rule on .row would otherwise override it and expose them.
    assert re.search(r"\[hidden\]\s*\{[^}]*display:\s*none\s*!important", css)
    assert 'id="approval" class="row" hidden' in html
    assert 'id="access-form" class="row" hidden' in html
