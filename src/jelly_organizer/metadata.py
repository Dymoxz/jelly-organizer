from __future__ import annotations

import re
from typing import Literal

import httpx

from jelly_organizer.jellyfin import JellyfinClient
from jelly_organizer.models import MetadataCandidate, YearLookupResult

_USER_AGENT = "jelly-organizer/0.1 (self-hosted Jellyfin organizer)"
_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_FOLDER_YEAR_RE = re.compile(r"^(.+)\.((?:19|20)\d{2})$")
_APOSTROPHE_RE = re.compile(r"['’`]")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_NETWORK_TAGS: dict[str, set[str]] = {
    "hmax": {"hbo", "hbo max", "max"},
    "max": {"hbo", "hbo max", "max"},
    "hbo": {"hbo", "hbo max", "max"},
    "atv": {"apple tv", "apple tv+"},
    "atvp": {"apple tv", "apple tv+"},
    "amzn": {"amazon", "prime video", "amazon prime video"},
    "nf": {"netflix"},
    "dsnp": {"disney", "disney+"},
    "pcok": {"peacock"},
    "pmtp": {"paramount", "paramount+"},
    "hulu": {"hulu"},
    "bbc": {"bbc", "bbc one", "bbc two", "bbc iplayer"},
    "amc": {"amc", "amc+"},
    "fx": {"fx", "fx on hulu"},
}

_FILM_INCLUDE_WORDS = ("film", "movie", "motion picture", "animated feature")
_FILM_EXCLUDE_WORDS = (
    "soundtrack",
    "film score",
    "album",
    "video game",
    "novel",
    "book",
    "television series",
    "tv series",
    "miniseries",
    "song",
    "franchise",
    "character",
)


def _norm_title(text: str) -> str:
    cleaned = _APOSTROPHE_RE.sub("", text.strip().lower())
    return _NON_ALNUM_RE.sub(" ", cleaned).strip()


def _parse_year(raw: object) -> int | None:
    if isinstance(raw, int) and 1900 <= raw <= 2099:
        return raw
    if isinstance(raw, str):
        # Handle Wikidata '+1993-10-15T00:00:00Z' as well as ISO dates '2026-12-25'
        match = re.search(r"((?:19|20)\d{2})", raw)
        if match:
            return int(match.group(1))
    return None


def _extract_network_hints(filename_hint: str) -> set[str]:
    if not filename_hint:
        return set()
    tokens = {tok for tok in _NON_ALNUM_RE.split(filename_hint.lower()) if tok}
    hints: set[str] = set()
    for tag, names in _NETWORK_TAGS.items():
        if tag in tokens:
            hints.update(names)
    return hints


def _select_best_candidate(
    title: str,
    candidates: list[MetadataCandidate],
    filename_hint: str = "",
) -> YearLookupResult | None:
    if not candidates:
        return None

    target_norm = _norm_title(title)
    network_hints = _extract_network_hints(filename_hint)

    exact = [c for c in candidates if _norm_title(c.title) == target_norm]
    pool = exact if exact else candidates

    def _matches_network(cand: MetadataCandidate) -> bool:
        if not network_hints or not cand.network:
            return False
        net_low = cand.network.strip().lower()
        return any(h in net_low or net_low in h for h in network_hints)

    network_matched = [c for c in pool if _matches_network(c)]
    chosen_pool = network_matched if network_matched else pool

    # Prefer the most recent release year among top-ranked matches
    chosen_pool_sorted = sorted(chosen_pool, key=lambda c: c.year, reverse=True)
    best = chosen_pool_sorted[0]

    # Report alternative distinct years if exact title matched multiple years and network didn't uniquely narrow it
    alt_years: list[int] = []
    if not network_matched or len({c.year for c in network_matched}) > 1:
        alt_years = sorted({c.year for c in pool if c.year != best.year}, reverse=True)

    return YearLookupResult(
        year=best.year,
        canonical_title=best.title,
        source=best.source,
        ambiguous_alternatives=alt_years,
    )


class MetadataResolver:
    """Free multi-tier release-year resolver with per-run caching.

    Tier 0: Local existing library folders (offline, instant)
    Tier 1: Jellyfin built-in RemoteSearch API (free, reuses JELLYFIN_API_KEY)
    Tier 2: TMDB API (optional free personal key via TMDB_API_KEY)
    Tier 3: Zero-key public APIs — TVMaze (shows) & Wikidata (movies)
    """

    def __init__(
        self,
        jellyfin: JellyfinClient | None = None,
        tmdb_api_key: str = "",
        enabled: bool = True,
        timeout: float = 10.0,
    ) -> None:
        self.jellyfin = jellyfin
        self.tmdb_api_key = tmdb_api_key.strip()
        self.enabled = enabled
        self.timeout = timeout
        self._cache: dict[tuple[str, str, tuple[str, ...]], YearLookupResult | None] = {}

    def active_providers(self) -> list[str]:
        providers = ["Local"]
        if not self.enabled:
            return providers
        if self.jellyfin and self.jellyfin.is_configured:
            providers.append("Jellyfin")
        if self.tmdb_api_key:
            providers.append("TMDB")
        providers.append("TVMaze/Wikidata")
        return providers

    def _lookup_local(
        self,
        title: str,
        existing_folders: list[str],
    ) -> YearLookupResult | None:
        target_norm = _norm_title(title)
        matches: list[MetadataCandidate] = []
        for folder in existing_folders:
            m = _FOLDER_YEAR_RE.match(folder)
            if not m:
                continue
            base, yr_str = m.group(1), m.group(2)
            if _norm_title(base) == target_norm:
                matches.append(
                    MetadataCandidate(
                        title=base.replace(".", " "),
                        year=int(yr_str),
                        source="local library",
                    )
                )
        return _select_best_candidate(title, matches)

    def _lookup_jellyfin(
        self, title: str, media_type: Literal["movie", "show"]
    ) -> list[MetadataCandidate]:
        if not self.jellyfin or not self.jellyfin.is_configured:
            return []
        raw_items = self.jellyfin.remote_search(title, media_type)
        candidates: list[MetadataCandidate] = []
        for item in raw_items:
            name = item.get("Name")
            year = _parse_year(item.get("ProductionYear")) or _parse_year(item.get("PremiereDate"))
            if name and year:
                candidates.append(
                    MetadataCandidate(title=str(name), year=year, source="Jellyfin")
                )
        return candidates

    def _lookup_tmdb(
        self, title: str, media_type: Literal["movie", "show"]
    ) -> list[MetadataCandidate]:
        if not self.tmdb_api_key:
            return []
        endpoint = "tv" if media_type == "show" else "movie"
        url = f"https://api.themoviedb.org/3/search/{endpoint}"
        headers = {"Accept": "application/json", "User-Agent": _USER_AGENT}
        params: dict[str, str] = {"query": title, "language": "en-US"}

        # Support both TMDB v4 Bearer tokens and v3 query API keys
        if len(self.tmdb_api_key) > 40 or self.tmdb_api_key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {self.tmdb_api_key}"
        else:
            params["api_key"] = self.tmdb_api_key

        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=5.0)) as client:
                resp = client.get(url, headers=headers, params=params)
                resp.raise_for_status()
                results = resp.json().get("results", [])
        except Exception:
            return []

        name_key = "name" if media_type == "show" else "title"
        date_key = "first_air_date" if media_type == "show" else "release_date"
        candidates: list[MetadataCandidate] = []
        for item in results[:10]:
            name = item.get(name_key)
            year = _parse_year(item.get(date_key))
            if name and year:
                candidates.append(MetadataCandidate(title=str(name), year=year, source="TMDB"))
        return candidates

    def _lookup_tvmaze(self, title: str) -> list[MetadataCandidate]:
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=5.0)) as client:
                resp = client.get(
                    "https://api.tvmaze.com/search/shows",
                    params={"q": title},
                    headers={"User-Agent": _USER_AGENT},
                )
                resp.raise_for_status()
                rows = resp.json()
        except Exception:
            return []

        candidates: list[MetadataCandidate] = []
        for row in rows[:10]:
            show = row.get("show") or {}
            name = show.get("name")
            year = _parse_year(show.get("premiered"))
            net_obj = show.get("webChannel") or show.get("network") or {}
            network = net_obj.get("name") if isinstance(net_obj, dict) else None
            if name and year:
                candidates.append(
                    MetadataCandidate(
                        title=str(name),
                        year=year,
                        source="TVMaze",
                        network=str(network) if network else None,
                    )
                )
        return candidates

    def _lookup_wikidata_movie(self, title: str) -> list[MetadataCandidate]:
        headers = {"User-Agent": _USER_AGENT}
        try:
            with httpx.Client(timeout=httpx.Timeout(self.timeout, connect=5.0)) as client:
                resp = client.get(
                    "https://www.wikidata.org/w/api.php",
                    params={
                        "action": "wbsearchentities",
                        "search": title,
                        "language": "en",
                        "format": "json",
                        "limit": "8",
                    },
                    headers=headers,
                )
                resp.raise_for_status()
                entries = resp.json().get("search", [])

                film_entries: list[tuple[str, str, int | None]] = []
                needs_claims: list[str] = []
                for entry in entries:
                    qid = entry.get("id")
                    label = entry.get("label") or ""
                    desc = (entry.get("description") or "").lower()
                    if not qid or not label:
                        continue
                    if any(bad in desc for bad in _FILM_EXCLUDE_WORDS):
                        continue
                    if not any(good in desc for good in _FILM_INCLUDE_WORDS):
                        continue
                    desc_year = _parse_year(desc)
                    film_entries.append((qid, label, desc_year))
                    if desc_year is None:
                        needs_claims.append(qid)

                claim_years: dict[str, int] = {}
                if needs_claims:
                    ent_resp = client.get(
                        "https://www.wikidata.org/w/api.php",
                        params={
                            "action": "wbgetentities",
                            "ids": "|".join(needs_claims[:5]),
                            "props": "claims",
                            "format": "json",
                        },
                        headers=headers,
                    )
                    ent_resp.raise_for_status()
                    entities = ent_resp.json().get("entities", {})
                    for qid, ent in entities.items():
                        p577 = ent.get("claims", {}).get("P577", [])
                        years = []
                        for claim in p577:
                            val = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
                            yr = _parse_year(val.get("time") if isinstance(val, dict) else None)
                            if yr:
                                years.append(yr)
                        if years:
                            claim_years[qid] = min(years)
        except Exception:
            return []

        candidates: list[MetadataCandidate] = []
        for qid, label, desc_year in film_entries:
            year = desc_year or claim_years.get(qid)
            if year:
                candidates.append(
                    MetadataCandidate(title=label, year=year, source="Wikidata")
                )
        return candidates

    def resolve_year(
        self,
        title: str,
        media_type: Literal["movie", "show"],
        existing_folders: list[str] | None = None,
        filename_hint: str = "",
    ) -> YearLookupResult | None:
        """Resolve a missing release year using the free multi-tier waterfall."""
        # Tier 0: Local existing library folder match (instant, offline)
        if existing_folders:
            local_hit = self._lookup_local(title, existing_folders)
            if local_hit is not None:
                return local_hit

        if not self.enabled:
            return None

        hints = tuple(sorted(_extract_network_hints(filename_hint)))
        cache_key = (media_type, _norm_title(title), hints)
        if cache_key in self._cache:
            return self._cache[cache_key]

        result: YearLookupResult | None = None

        # Tier 1: Jellyfin built-in RemoteSearch (free, zero extra API keys)
        jf_candidates = self._lookup_jellyfin(title, media_type)
        if jf_candidates:
            result = _select_best_candidate(title, jf_candidates, filename_hint)

        # Tier 2: Optional free TMDB API
        if result is None and self.tmdb_api_key:
            tmdb_candidates = self._lookup_tmdb(title, media_type)
            if tmdb_candidates:
                result = _select_best_candidate(title, tmdb_candidates, filename_hint)

        # Tier 3: Zero-key public APIs (TVMaze for shows, Wikidata for movies)
        if result is None:
            if media_type == "show":
                public_candidates = self._lookup_tvmaze(title)
            else:
                public_candidates = self._lookup_wikidata_movie(title)
            if public_candidates:
                result = _select_best_candidate(title, public_candidates, filename_hint)

        self._cache[cache_key] = result
        return result
