"""The migration that adds seat_evidence_findings.first_found_at, named once
for every test file: a renumbering before a landing changes NUMBER here, the
two file names in backend/sql and the texts inside those files."""

import io
import os

NUMBER = "476"
NAME = NUMBER + "_finding_first_found.sql"
ROLLBACK_NAME = "rollback_" + NAME
TABLE, COLUMN = "seat_evidence_findings", "first_found_at"

_SQL = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql"))


def read(name=NAME):
    return io.open(os.path.join(_SQL, name), encoding="utf-8").read()
