"""The party games' shared base cannot send mail, stores no email addresses,
and keeps to the house rules its screens depend on.

Every party game seats people through these modules, so the guard Bullshit
Quiz carries (tests/test_bsroster_guards.py) is here once for all three:
none of them reaches the mailer, by source or in a clean interpreter (the
reasoning in docs/ROLL_CALL_DO_NOT_SEND.md), and the store has no column an
address could live in.

The frontend half: the shared stylesheet takes its colours from the toon
tokens only (docs/PARTY_GAMES.md §3.1), and the shared script never writes
HTML from a string, so a player's words only ever arrive as text.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULES = ("partyseats", "partybank", "partyserver")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
            names += [alias.name for alias in node.names]
    return names


@pytest.mark.parametrize("module", MODULES)
def test_source_does_not_import_the_mailer(module):
    path = REPO / "backend" / f"{module}.py"
    hits = [n for n in _imports(path) if "mailer" in n.split(".")]
    assert not hits, (f"backend/{module}.py reaches the mailer: {hits}. "
                      "Read docs/ROLL_CALL_DO_NOT_SEND.md.")


@pytest.mark.parametrize("module", MODULES)
def test_importing_does_not_pull_in_the_mailer(module):
    probe = (f"import sys; import backend.{module}; "
             "print('backend.mailer' in sys.modules)")
    result = subprocess.run([sys.executable, "-c", probe], cwd=REPO,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False", (
        f"importing backend.{module} drags in the mailer. "
        "Read docs/ROLL_CALL_DO_NOT_SEND.md.")


def test_the_store_keeps_no_email_addresses(monkeypatch):
    from backend.partybank import PromptBank
    from backend.partyseats import SeatStore

    monkeypatch.setenv("RELAY_GUARDTEST_DB", ":memory:")
    store = SeatStore("guardtest", code_length=4)
    PromptBank(store, per_seat=2, validate=dict)
    db = store.connect()
    tables = [row["name"] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert {"seat", "setting", "prompt", "deck_note"} <= set(tables)
    for table in tables:
        columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        assert not any("mail" in c for c in columns), (table, columns)
    store.close()


def test_the_shared_stylesheet_uses_only_toon_colours():
    css = (REPO / "frontend" / "party.css").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", body), "literal hex colour in party.css"
    assert not re.findall(r"\brgba?\(|\bhsla?\(", body), "literal colour in party.css"


def test_the_shared_script_never_writes_html():
    js = (REPO / "frontend" / "party-common.js").read_text(encoding="utf-8")
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in js, f"party-common.js uses {sink}"
