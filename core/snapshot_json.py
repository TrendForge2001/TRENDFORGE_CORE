"""Strict JSON persistence encoding."""

import json


def serialise(snapshot):
    return json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
