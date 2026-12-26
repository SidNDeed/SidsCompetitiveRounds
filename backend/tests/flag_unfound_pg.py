"""The migration that adds seat_evidence_findings.unfound_rev and unfound_at,
named once for every test file: a renumbering before a landing changes NUMBER
here, the two file names in backend/sql and the texts inside those files."""

import io
import os

NUMBER = "478"
NAME = NUMBER + "_flag_unfound.sql"
ROLLBACK_NAME = "rollback_" + NAME

_SQL = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql"))


def read(name=NAME):
    return io.open(os.path.join(_SQL, name), encoding="utf-8").read()
