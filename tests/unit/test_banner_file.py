"""The notice that needs no outside service (VOI-17)."""

import json
from pathlib import Path

import pytest

from deskagent.adapters.files.banner import FileBanner
from deskagent.contracts import IncidentRef
from deskagent.ports import StoreUnavailable

MAIL, WIFI = IncidentRef("INC-1"), IncidentRef("INC-2")


async def test_banner_file_lists_every_incident_shown(tmp_path: Path) -> None:
    banner = FileBanner(tmp_path / "banner.json")
    await banner.show(MAIL, "Mail is down.")
    await banner.show(WIFI, "Wi-Fi is down.")

    assert json.loads((tmp_path / "banner.json").read_text("utf-8")) == {
        "INC-1": "Mail is down.",
        "INC-2": "Wi-Fi is down.",
    }


async def test_banner_file_keeps_what_an_earlier_process_showed(tmp_path: Path) -> None:
    await FileBanner(tmp_path / "banner.json").show(MAIL, "Mail is down.")
    await FileBanner(tmp_path / "banner.json").show(WIFI, "Wi-Fi is down.")

    assert list(json.loads((tmp_path / "banner.json").read_text("utf-8"))) == ["INC-1", "INC-2"]


async def test_banner_that_cannot_be_written_says_so(tmp_path: Path) -> None:
    with pytest.raises(StoreUnavailable):
        await FileBanner(tmp_path / "gone" / "banner.json").show(MAIL, "Mail is down.")


async def test_banner_file_that_is_damaged_is_started_again(tmp_path: Path) -> None:
    (tmp_path / "banner.json").write_text("{", "utf-8")

    await FileBanner(tmp_path / "banner.json").show(MAIL, "Mail is down.")

    assert list(json.loads((tmp_path / "banner.json").read_text("utf-8"))) == ["INC-1"]
