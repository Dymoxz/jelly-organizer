from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from jelly_organizer.cli import app
from jelly_organizer.models import OrganizeIntent, SemanticPlan

runner = CliRunner()


def test_cli_scan_and_ask_dry_run(media_root: Path, tmp_path: Path) -> None:
    scan_res = runner.invoke(
        app, ["scan", "--media-root", str(media_root)], env={"COLUMNS": "200"}
    )
    assert scan_res.exit_code == 0
    assert "Anomalies found:" in scan_res.stdout
    assert "Greys.Anatomy.S23E06" in scan_res.stdout

    fake_semantic = SemanticPlan(
        summary="Move Harry Potter loose episodes to Season.01",
        items=[
            OrganizeIntent(
                src="shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                media_type="show",
                title="Harry Potter",
                year=2026,
                season=1,
                reason="Place S01E01 into Season.01",
            )
        ],
    )

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {"message": {"content": fake_semantic.model_dump_json()}}

    with patch("jelly_organizer.planner.httpx.Client") as mock_http_cls:
        mock_http_cls.return_value.__enter__.return_value.post.return_value = mock_resp
        ask_res = runner.invoke(
            app,
            [
                "ask",
                "fix Harry Potter",
                "--dry-run",
                "--media-root",
                str(media_root),
                "--data-dir",
                str(tmp_path / "data"),
            ],
            env={"COLUMNS": "200"},
        )

    assert ask_res.exit_code == 0
    assert "Dry-run mode" in ask_res.stdout
    assert "Season.01" in ask_res.stdout
    # File must remain untouched in dry-run mode
    assert (
        media_root
        / "shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv"
    ).exists()


def test_cli_fix_shortcut_dry_run(media_root: Path, tmp_path: Path) -> None:
    fake_semantic = SemanticPlan(
        summary="Fix all items",
        items=[
            OrganizeIntent(
                src="shows/Harry.Potter.2026/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.DDP5.1.ENG.Atmos.ITA.H265-TBK.mkv",
                media_type="show",
                title="Harry Potter",
                year=2026,
                season=1,
            )
        ],
    )
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {"message": {"content": fake_semantic.model_dump_json()}}

    with patch("jelly_organizer.planner.httpx.Client") as mock_http_cls:
        mock_http_cls.return_value.__enter__.return_value.post.return_value = mock_resp
        res = runner.invoke(
            app,
            [
                "fix",
                "--dry-run",
                "--media-root",
                str(media_root),
                "--data-dir",
                str(tmp_path / "data"),
            ],
            env={"COLUMNS": "200"},
        )

    assert res.exit_code == 0
    assert "Dry-run mode" in res.stdout
    assert "Season.01" in res.stdout
