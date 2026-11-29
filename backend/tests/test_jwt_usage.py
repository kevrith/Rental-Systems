"""Guards the reason CI ignores PYSEC-2026-4298 in python-jose.

That flaw lets a forged token through only when the caller does not say which
signing algorithms it accepts, so every `jwt.decode` in the app has to.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


def decode_calls() -> list[tuple[str, ast.Call]]:
    calls = []
    for path in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "decode"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "jwt"
            ):
                calls.append((f"{path.relative_to(APP)}:{node.lineno}", node))
    return calls


def test_every_token_check_names_its_algorithms() -> None:
    calls = decode_calls()

    assert calls, "no jwt.decode calls found; update this test if the library changed"
    unrestricted = [where for where, call in calls if "algorithms" not in {k.arg for k in call.keywords}]
    assert unrestricted == []
