"""Read the ANA_* environment variables that name every input and output of the analysis scripts.

There is deliberately no default: an unset variable stops the script and names the variable.
Standard library only, Python 3.9.
"""
from __future__ import annotations

import os


def require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit("%s is not set" % name)
    return value
