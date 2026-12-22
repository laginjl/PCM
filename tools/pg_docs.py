"""Writes the two documents that must match the code: python tools/pg_docs.py"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from precisiongate import models
from precisiongate.services.access import MATRIX, ROLES


def dictionary() -> str:
    out = ["# Database dictionary", "", "Status: Implemented. Written from `precisiongate/models.py` by `tools/pg_docs.py`. Do not edit by hand.", "",
           "Rows of nine record tables can be added but not changed or removed on PostgreSQL (`migrations/versions/0002_append_only.py`).", ""]
    for t in sorted(models.Base.metadata.tables.values(), key=lambda t: t.name):
        out += [f"## {t.name}", "", "| Field | Type | Empty allowed | Points to |", "|---|---|---|---|"]
        out += [f"| {c.name} | {c.type} | {'yes' if c.nullable else 'no'} | {', '.join(f.target_fullname for f in c.foreign_keys)} |" for c in t.columns]
        out.append("")
    return "\n".join(out)


def matrix() -> str:
    out = ["# Role and permission matrix", "", "Status: Implemented and Tested. Written from `precisiongate/services/access.py` by `tools/pg_docs.py`. Do not edit by hand.", "",
           "Source: Charter Articles 23 and 24. A role counts only for its unit and the units below it, and only between its start and end dates.", "",
           "| Power | Roles |", "|---|---|"]
    out += [f"| {label} | {', '.join(name for key, name in ROLES.items() if key in roles)} |" for label, roles in MATRIX.values()]
    out += ["", "Extra rules held by the service that owns the record:", "",
            "* Nobody decides their own proposal or verifies their own entry.", "* Only the named owner of a unit signs its judgement.",
            "* Only the named person enters or verifies a KPI.", "* Nobody changes their own access.",
            "* The system administrator holds no governance power.", ""]
    return "\n".join(out)


if __name__ == "__main__":
    (ROOT / "docs/06_DATABASE_DICTIONARY.md").write_text(dictionary())
    (ROOT / "docs/07_ROLE_PERMISSION_MATRIX.md").write_text(matrix())
