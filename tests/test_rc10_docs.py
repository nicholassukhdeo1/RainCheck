import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_rc10_c29_agent_handoffs_agree_on_current_project_facts():
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    db_source = (ROOT / "src" / "db.py").read_text(encoding="utf-8")
    current_version = int(re.search(r"^SCHEMA_VERSION = (\d+)$", db_source, re.M).group(1))
    for document in (agents, claude):
        # Both handoffs name the code as the schema source of truth, and any
        # version number they do state matches it, so they cannot go stale.
        assert "SCHEMA_VERSION" in document
        stated = {int(n) for n in re.findall(r"schema version (\d+)", document.lower())}
        assert stated <= {current_version}, stated
        assert "merged" in document.lower()
        assert "seed input" in document.lower()
        assert "jobs read" in document.lower()
        assert "from the database" in document.lower()
