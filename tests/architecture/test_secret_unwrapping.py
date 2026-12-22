import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "deskagent"


def unwraps_a_secret(source: str) -> bool:
    return any(
        isinstance(node, ast.Attribute) and node.attr == "get_secret_value"
        for node in ast.walk(ast.parse(source))
    )


def test_unwraps_a_secret_finds_a_call() -> None:
    assert unwraps_a_secret("key = settings.api_key.get_secret_value()")


def test_get_secret_value_is_used_only_by_adapters() -> None:
    offenders = [
        str(path.relative_to(PACKAGE))
        for path in PACKAGE.rglob("*.py")
        if path.relative_to(PACKAGE).parts[0] != "adapters"
        and unwraps_a_secret(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
