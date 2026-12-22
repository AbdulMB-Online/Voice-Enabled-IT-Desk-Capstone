from pathlib import Path

import pytest

from deskagent.settings import CONFIG_DIR, Mode, accepted_variables, load_settings

URL = "http://127.0.0.1:8770"
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("mode", list(Mode))
def test_shipped_config_loads_for_every_mode(mode: Mode) -> None:
    assert load_settings(mode=mode, service_url=URL).mode is mode


@pytest.mark.parametrize("path", sorted(CONFIG_DIR.glob("*.yaml")), ids=lambda p: p.name)
def test_shipped_config_sets_no_service_url(path: Path) -> None:
    assert "url:" not in path.read_text(encoding="utf-8")


def test_env_example_lists_every_accepted_variable_without_a_value() -> None:
    lines = (ROOT / "env.example").read_text(encoding="utf-8").splitlines()

    listed = [line for line in lines if line and not line.startswith("#")]

    assert listed == [f"{name}=" for name in accepted_variables()]
