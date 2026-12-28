from unittest.mock import MagicMock, patch

from jelly_organizer.jellyfin import JellyfinClient


def test_jellyfin_skips_when_api_key_blank() -> None:
    client = JellyfinClient(url="http://localhost:8096", api_key="")
    ok, msg = client.trigger_refresh()
    assert ok is False
    assert "not configured" in msg


def test_jellyfin_triggers_refresh_with_headers() -> None:
    client = JellyfinClient(url="http://localhost:8096/", api_key="secret-token")

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None

    with patch("jelly_organizer.jellyfin.httpx.Client") as mock_client_cls:
        mock_http = mock_client_cls.return_value.__enter__.return_value
        mock_http.post.return_value = mock_resp

        ok, msg = client.trigger_refresh()

    assert ok is True
    assert "Triggered" in msg
    mock_http.post.assert_called_once()
    call_args = mock_http.post.call_args
    assert call_args.args[0] == "http://localhost:8096/Library/Refresh"
    assert call_args.kwargs["headers"]["X-Emby-Token"] == "secret-token"
