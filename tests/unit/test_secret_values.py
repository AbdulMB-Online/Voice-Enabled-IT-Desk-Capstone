from pydantic import SecretStr

from deskagent.settings import Section, secret_values


class Key(Section):
    token: SecretStr


class Holder(Section):
    direct: SecretStr
    absent: SecretStr | None = None
    nested: Key
    listed: list[Key]
    named: dict[str, Key]


def test_secret_values_finds_secrets_at_every_depth() -> None:
    holder = Holder(
        direct=SecretStr("a"),
        nested=Key(token=SecretStr("b")),
        listed=[Key(token=SecretStr("c"))],
        named={"x": Key(token=SecretStr("d"))},
    )

    found = [secret.get_secret_value() for secret in secret_values(holder)]

    assert found == ["a", "b", "c", "d"]
