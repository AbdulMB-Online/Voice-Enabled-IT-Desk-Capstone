import pytest


@pytest.fixture
def only_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """WebRTC over loopback. Left to itself, the library asks a public server for our address."""

    def refused(*_: object) -> None:
        raise AssertionError("an outside server would have been asked for our address")

    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda **_: ["127.0.0.1"])
    monkeypatch.setattr("aiortc.rtcicetransport.RTCIceGatherer.getDefaultIceServers", refused)
