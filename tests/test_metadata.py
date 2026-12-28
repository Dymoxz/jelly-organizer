from pathlib import Path
from unittest.mock import MagicMock, patch

from jelly_organizer.compiler import compile_semantic_plan
from jelly_organizer.jellyfin import JellyfinClient
from jelly_organizer.metadata import MetadataResolver
from jelly_organizer.models import OrganizeIntent, SemanticPlan
from jelly_organizer.scanner import scan_library


def test_local_library_shortcut_avoids_network_calls() -> None:
    resolver = MetadataResolver(enabled=True)
    with patch("jelly_organizer.metadata.httpx.Client") as mock_http:
        res = resolver.resolve_year(
            title="Grey's Anatomy",
            media_type="show",
            existing_folders=["Greys.Anatomy.2005", "The.Bear.2022"],
        )
    assert res is not None
    assert res.year == 2005
    assert res.source == "local library"
    mock_http.assert_not_called()


def test_tvmaze_disambiguates_with_network_hint_and_caches() -> None:
    resolver = MetadataResolver(enabled=True)
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = [
        {
            "show": {
                "name": "Harry Potter",
                "premiered": "2026-12-25",
                "webChannel": {"name": "HBO Max"},
            }
        },
        {
            "show": {
                "name": "Harry Potter",
                "premiered": "2001-11-16",
                "network": {"name": "BBC"},
            }
        },
    ]

    with patch("jelly_organizer.metadata.httpx.Client") as mock_client_cls:
        mock_http = mock_client_cls.return_value.__enter__.return_value
        mock_http.get.return_value = mock_resp

        r1 = resolver.resolve_year(
            title="Harry Potter",
            media_type="show",
            filename_hint="shows/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.mkv",
        )
        r2 = resolver.resolve_year(
            title="Harry Potter",
            media_type="show",
            filename_hint="shows/Harry.Potter.S01E02.2160p.HMAX.WEB-DL.mkv",
        )

    assert r1 is not None and r2 is not None
    assert r1.year == 2026
    assert r1.source == "TVMaze"
    assert r1.ambiguous_alternatives == []  # HMAX uniquely matched HBO Max
    assert mock_http.get.call_count == 1  # Cached across episodes


def test_ambiguous_remake_picks_newest_and_reports_alternatives() -> None:
    resolver = MetadataResolver(enabled=True)
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = [
        {"show": {"name": "Avatar: The Last Airbender", "premiered": "2005-02-21", "network": {"name": "Nickelodeon"}}},
        {"show": {"name": "Avatar: The Last Airbender", "premiered": "2024-02-22", "webChannel": {"name": "Netflix"}}},
    ]

    with patch("jelly_organizer.metadata.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value.get.return_value = mock_resp
        res = resolver.resolve_year(
            title="Avatar: The Last Airbender",
            media_type="show",
            filename_hint="shows/Avatar.The.Last.Airbender.S01E01.1080p.mkv",
        )

    assert res is not None
    assert res.year == 2024
    assert res.ambiguous_alternatives == [2005]


def test_jellyfin_remote_search_tier_used_before_public_apis() -> None:
    jf = JellyfinClient(url="http://localhost:8096", api_key="token123")
    resolver = MetadataResolver(jellyfin=jf, enabled=True)

    with (
        patch.object(
            jf,
            "remote_search",
            return_value=[{"Name": "Marshals", "ProductionYear": 2026}],
        ) as mock_jf,
        patch("jelly_organizer.metadata.httpx.Client") as mock_public_http,
    ):
        res = resolver.resolve_year(title="Marshals", media_type="show")

    assert res is not None
    assert res.year == 2026
    assert res.source == "Jellyfin"
    mock_jf.assert_called_once_with("Marshals", "show")
    mock_public_http.assert_not_called()


def test_tmdb_tier_supports_v4_bearer_and_v3_key() -> None:
    v4_token = "eyJhbGciOiJIUzI1NiJ9." + "a" * 40
    resolver = MetadataResolver(tmdb_api_key=v4_token, enabled=True)
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "results": [{"title": "The Odyssey", "release_date": "2026-07-17"}]
    }

    with patch("jelly_organizer.metadata.httpx.Client") as mock_client_cls:
        mock_http = mock_client_cls.return_value.__enter__.return_value
        mock_http.get.return_value = mock_resp
        res = resolver.resolve_year(title="The Odyssey", media_type="movie")

    assert res is not None
    assert res.year == 2026
    assert res.source == "TMDB"
    assert mock_http.get.call_args.kwargs["headers"]["Authorization"] == f"Bearer {v4_token}"


def test_wikidata_movie_lookup_filters_non_films_and_parses_p577() -> None:
    resolver = MetadataResolver(enabled=True)

    search_resp = MagicMock()
    search_resp.raise_for_status.return_value = None
    search_resp.json.return_value = {
        "search": [
            {"id": "Q1", "label": "Inception", "description": "2010 film soundtrack album"},
            {"id": "Q25188", "label": "Inception", "description": "science fiction film directed by Christopher Nolan"},
        ]
    }
    claims_resp = MagicMock()
    claims_resp.raise_for_status.return_value = None
    claims_resp.json.return_value = {
        "entities": {
            "Q25188": {
                "claims": {
                    "P577": [
                        {"mainsnak": {"datavalue": {"value": {"time": "+2010-07-16T00:00:00Z"}}}},
                        {"mainsnak": {"datavalue": {"value": {"time": "+2011-01-01T00:00:00Z"}}}},
                    ]
                }
            }
        }
    }

    with patch("jelly_organizer.metadata.httpx.Client") as mock_client_cls:
        mock_http = mock_client_cls.return_value.__enter__.return_value
        mock_http.get.side_effect = [search_resp, claims_resp]
        res = resolver.resolve_year(title="Inception", media_type="movie")

    assert res is not None
    assert res.year == 2010
    assert res.source == "Wikidata"


def test_compiler_resolves_missing_and_hallucinated_years_via_resolver(tmp_path: Path) -> None:
    root = tmp_path / "jellyfin"
    ep = root / "shows/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.mkv"
    ep.parent.mkdir(parents=True)
    ep.write_text("ep1", encoding="utf-8")
    (root / "movies").mkdir()

    snap = scan_library(root)
    resolver = MetadataResolver(enabled=True)

    # Case 1: LLM returns year=None
    semantic_null = SemanticPlan(
        summary="Organize Harry Potter",
        items=[
            OrganizeIntent(
                src="shows/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.mkv",
                media_type="show",
                title="Harry Potter",
                year=None,
                season=1,
            )
        ],
    )
    # Case 2: Small LLM hallucinates year=2001 even though 2001 is not in filename or library
    semantic_guessed = SemanticPlan(
        summary="Organize Harry Potter",
        items=[
            OrganizeIntent(
                src="shows/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.mkv",
                media_type="show",
                title="Harry Potter",
                year=2001,
                season=1,
            )
        ],
    )

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = [
        {"show": {"name": "Harry Potter", "premiered": "2026-12-25", "webChannel": {"name": "HBO Max"}}}
    ]

    with patch("jelly_organizer.metadata.httpx.Client") as mock_client_cls:
        mock_client_cls.return_value.__enter__.return_value.get.return_value = mock_resp
        plan1 = compile_semantic_plan(semantic_null, snap, root, resolver=resolver)
        plan2 = compile_semantic_plan(semantic_guessed, snap, root, resolver=resolver)

    expected_dst = "shows/Harry.Potter.2026/Season.01/Harry.Potter.S01E01.2160p.HMAX.WEB-DL.mkv"
    assert plan1.operations[0].dst == expected_dst
    assert "(year 2026 via TVMaze)" in plan1.operations[0].reason
    assert plan2.operations[0].dst == expected_dst
