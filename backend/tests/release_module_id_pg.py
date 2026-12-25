"""The migration that adds mod_release_digests.module_id and file_length, named
once for every test file: a renumbering before a landing changes NUMBER here,
the two file names in backend/sql and the texts inside those files."""

import io
import os
import re

NUMBER = "523"
NAME = NUMBER + "_release_module_id.sql"
ROLLBACK_NAME = "rollback_" + NAME
TABLE = "mod_release_digests"

_SQL = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql"))


def read(name=NAME):
    return io.open(os.path.join(_SQL, name), encoding="utf-8").read()


def block():
    """The file's one DO block, for a rig that sends one statement at a time."""
    (found,) = re.findall(r"^DO \$module_id\$.*?^\$module_id\$;", read(), re.S | re.M)
    return found


def prereq():
    """The table as 368 writes it (read out of that file), with one release registered before the columns."""
    (made,) = re.findall(r"CREATE TABLE IF NOT EXISTS mod_release_digests \(.*?\n\);", read("368_seat_evidence.sql"),
                         re.S)
    return (made + "\nINSERT INTO mod_release_digests (version, variant, commit_sha, dll_sha256) "
            "VALUES ('1.0', 'standalone', 'abc', repeat('a', 64));")
