from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any

import httpx
import structlog

from src.events.schemas import MarketCandidateEvent
from src.ingestion.gamma_client import GammaAPIError, PolymarketGammaClient, RawMarket

logger = structlog.get_logger()

GAMMA_BASE = "https://gamma-api.polymarket.com"
SPORTS_ENDPOINT = f"{GAMMA_BASE}/sports"
MARKETS_ENDPOINT = f"{GAMMA_BASE}/markets"

_SPORT_ALIASES: dict[str, set[str]] = {
    "combat": {"ufc", "mma", "boxing", "fight night", "bellator"},
    "codmw": {"call of duty", "cod", "modern warfare"},
    "cricket": {"ipl", "t20", "odi"},
    "cs2": {"counter strike", "counter-strike", "counter strike 2", "counter-strike 2"},
    "dota2": {"dota", "dota 2"},
    "esports": {"counter-strike", "cs2", "dota", "e-sports", "esport", "league of legends", "lol", "valorant"},
    "fifa": {"ea fc", "ea sports fc", "fifa esports"},
    "formula1": {"formula 1", "f1", "grand prix"},
    "golf": {"pga", "masters", "ryder cup"},
    "horse-racing": {"horse racing", "kentucky derby", "preakness", "belmont stakes"},
    "hok": {"honor of kings"},
    "lol": {"league of legends", "lck", "lec", "lpl"},
    "mlb": {"baseball", "world series"},
    "mlbb": {"mobile legends", "mobile legends bang bang"},
    "nba": {"basketball"},
    "ncaab": {"college basketball", "march madness"},
    "ncaaf": {"college football"},
    "nfl": {"super bowl"},
    "nhl": {"hockey", "stanley cup"},
    "ow": {"overwatch", "overwatch 2"},
    "r6siege": {"rainbow six", "rainbow six siege", "r6 siege"},
    "rl": {"rocket league"},
    "sc": {"starcraft"},
    "sc2": {"starcraft 2", "starcraft ii"},
    "soccer": {"fifa", "uefa", "premier league", "champions league", "la liga", "serie a", "bundesliga"},
    "tennis": {"atp", "wta", "wimbledon", "french open", "australian open", "us open"},
    "val": {"valorant", "vct"},
    "wildrift": {"wild rift", "league of legends wild rift"},
    "wnba": {"women's basketball"},
}

_POLYMARKET_SPORT_SLUGS: frozenset[str] = frozenset(
    (
        "abb",
        "acn",
        "afc",
        "ahl",
        "arg",
        "atp",
        "aus",
        "bkaba",
        "bkarg",
        "bkbbl",
        "bkbsl",
        "bkcba",
        "bkcl",
        "bkfibaqaf",
        "bkfibaqam",
        "bkfibaqas",
        "bkfibaqeu",
        "bkfr1",
        "bkgr1",
        "bkjpn",
        "bkkbl",
        "bkligend",
        "bknbl",
        "bkseriea",
        "bkvtb",
        "bl2",
        "bol1",
        "bra",
        "bra2",
        "bun",
        "caf",
        "cbb",
        "cde",
        "cdr",
        "cehl",
        "cfb",
        "chess",
        "chi",
        "chi1",
        "cof",
        "col",
        "col1",
        "con",
        "crafgwi20",
        "craus",
        "crban",
        "crbtnmlyhkg20",
        "creng",
        "cricbbl",
        "cricbpl",
        "criccpl",
        "criccsat20w",
        "crichkt20w",
        "cricilt20",
        "cricipl",
        "criclcl",
        "cricmlc",
        "cricnt20c",
        "cricpakt20cup",
        "cricps",
        "cricpsl",
        "cricsa20",
        "cricsm",
        "cricss",
        "crict20blast",
        "crict20lpl",
        "crict20plw",
        "crictbcl",
        "cricthunderbolt",
        "cricwncl",
        "crind",
        "crint",
        "crnew",
        "crpak",
        "crsou",
        "cru19wc",
        "cruae",
        "crwncl",
        "crwpl20",
        "crwt20wcgq",
        "csa",
        "cwbb",
        "cze1",
        "dehl",
        "den",
        "dfb",
        "efa",
        "efl",
        "egy1",
        "elc",
        "epl",
        "ere",
        "es2",
        "euroleague",
        "fif",
        "fifwc",
        "fl1",
        "fr2",
        "ind",
        "ipl",
        "itc",
        "itsb",
        "j1100",
        "j2100",
        "ja2",
        "jap",
        "kbo",
        "khl",
        "kor",
        "lal",
        "lcs",
        "lib",
        "lpl",
        "mar1",
        "mex",
        "mlb",
        "mls",
        "mwoh",
        "nba",
        "ncaab",
        "nfl",
        "nhl",
        "nor",
        "odi",
        "ofc",
        "per1",
        "pll",
        "por",
        "powerslap",
        "psp",
        "rou1",
        "ruchamp",
        "rueuchamp",
        "ruprem",
        "rus",
        "rusixnat",
        "rusrp",
        "rutopft",
        "ruurc",
        "sasa",
        "sea",
        "she",
        "shl",
        "snhl",
        "spl",
        "ssc",
        "sud",
        "t20",
        "tur",
        "ucl",
        "uef",
        "uel",
        "ufc",
        "ukr1",
        "uwcl",
        "wbc",
        "wll",
        "wnba",
        "wta",
        "wttmen",
        "wwoh",
        "zuffa",
    )
)
_POLYMARKET_ESPORT_SLUGS: frozenset[str] = frozenset(
    (
        "codmw",
        "cs2",
        "dota2",
        "fifa",
        "hok",
        "lol",
        "mlbb",
        "ow",
        "pubg",
        "r6siege",
        "rl",
        "sc",
        "sc2",
        "val",
        "wildrift",
    )
)
_POLYMARKET_SPORT_GROUPS: dict[str, frozenset[str]] = {
    "sports": _POLYMARKET_SPORT_SLUGS,
    "esports": _POLYMARKET_ESPORT_SLUGS,
}
_GENERIC_POLYMARKET_SPORT_TAG_IDS = {"1", "100639"}
_SHARED_POLYMARKET_SPORT_TAGS = {
    "28": "basketball",
    # "64": "esports",  # DISABLED: e-sports market scanning
    "517": "cricket",
    "100350": "soccer",
}
_IGNORED_POLYMARKET_SPORT_SLUGS = {"test", "testtesttest"}

_DRAW_OR_TIE_MARKERS = {"draw", "tie"}
_GENERIC_BINARY_LABELS = {"yes", "no"}
_NON_TEAM_OUTCOME_LABELS = {
    "above",
    "away",
    "below",
    "even",
    "home",
    "no",
    "odd",
    "over",
    "under",
    "yes",
}
_FUTURES_MARKET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bchampion(ship)?\b"),
    re.compile(r"\bconference\b"),
    re.compile(r"\bdivision\b"),
    re.compile(r"\bleague title\b"),
    re.compile(r"\bmvp\b"),
    re.compile(r"\boutright\b"),
    re.compile(r"\bplayoffs?\b"),
    re.compile(r"\bseason\b"),
    re.compile(r"\bstanley cup\b"),
    re.compile(r"\bsuper bowl\b"),
    re.compile(r"\btournament winner\b"),
    re.compile(r"\bwin(?:s|ning)?\s+(?:the\s+)?(?:\d{4}\s+)?[\w\s-]*(?:championship|conference|division|league|title)\b"),
)
_MATCHUP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b[a-z0-9][a-z0-9 .'-]{1,60}\s+(?:vs\.?|v\.?|@)\s+[a-z0-9][a-z0-9 .'-]{1,60}\b"),
    re.compile(r"\bwill\s+.+\s+(?:beat|defeat|win against|win over)\s+.+\??$"),
)


class PolymarketAPIError(Exception):
    """Raised when Polymarket Gamma API returns non-success responses."""


class PolymarketClient:
    def __init__(
        self,
        timeout: float = 10.0,
        gamma_client: PolymarketGammaClient | None = None,
    ):
        self.timeout = timeout
        self._gamma = gamma_client or PolymarketGammaClient(timeout=timeout)

    async def fetch_sports_markets(self) -> list[MarketCandidateEvent]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            sports_tags_by_id = await self._fetch_sports_tags_by_id(client)
        raw_markets = await self._fetch_raw_markets()

        parsed: list[MarketCandidateEvent] = []
        parse_error_counts: dict[str, int] = {}
        strict_skip_counts: dict[str, int] = {}
        for market in raw_markets:
            sport = self._resolve_raw_market_sport(market, sports_tags_by_id)
            if sport is None:
                continue
            strict_skip_reason = self._strict_live_match_skip_reason(market)
            if strict_skip_reason is not None:
                strict_skip_counts[strict_skip_reason] = strict_skip_counts.get(strict_skip_reason, 0) + 1
                continue

            try:
                parsed.append(self._parse_raw_market(market, sport))
            except (TypeError, ValueError, KeyError) as exc:
                parse_error_counts[str(exc)] = parse_error_counts.get(str(exc), 0) + 1

        if parse_error_counts:
            logger.warning("ingestion.skip_market_parse_summary", reasons=parse_error_counts)
        if strict_skip_counts:
            logger.info("ingestion.strict_live_match_skip_summary", reasons=strict_skip_counts)

        logger.info("ingestion.fetched_sports_markets", count=len(parsed))
        return parsed

    async def _fetch_sports_tags_by_id(self, client: httpx.AsyncClient) -> dict[str, str]:
        try:
            response = await client.get(SPORTS_ENDPOINT)
        except httpx.HTTPError as exc:
            raise PolymarketAPIError(f"Gamma /sports request failed: {exc}") from exc

        if response.status_code != 200:
            raise PolymarketAPIError(
                f"Gamma /sports returned {response.status_code}: {response.text[:200]}",
            )

        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get("value"), list):
            payload = payload["value"]
        if not isinstance(payload, list):
            raise PolymarketAPIError("Gamma /sports returned invalid payload (expected list).")

        sports_by_tag_id: dict[str, set[str]] = {}
        for item in payload:
            if not isinstance(item, dict):
                continue

            sport_name = self._normalize_sport_name(
                item.get("sport") or item.get("slug") or item.get("name") or item.get("label"),
            )
            if sport_name is None or sport_name in _IGNORED_POLYMARKET_SPORT_SLUGS:
                continue

            tag_ids = set()
            tag_ids.update(self._coerce_tag_ids(item.get("id")))
            tag_ids.update(self._coerce_tag_ids(item.get("tag_id")))
            tag_ids.update(self._coerce_tag_ids(item.get("tags")))
            for tag_id in tag_ids:
                if tag_id in _GENERIC_POLYMARKET_SPORT_TAG_IDS or tag_id == "test":
                    continue
                sports_by_tag_id.setdefault(tag_id, set()).add(sport_name)

        sports_tags_by_id: dict[str, str] = {}
        for tag_id, sports in sports_by_tag_id.items():
            shared_group = _SHARED_POLYMARKET_SPORT_TAGS.get(tag_id)
            if shared_group is not None:
                sports_tags_by_id[tag_id] = shared_group
                continue
            if len(sports) == 1:
                sport = next(iter(sports))
                if sport not in _POLYMARKET_ESPORT_SLUGS:  # DISABLED: e-sports market scanning
                    sports_tags_by_id[tag_id] = sport
                continue
            # DISABLED: e-sports market scanning
            # if sports and sports.issubset(_POLYMARKET_ESPORT_SLUGS):
            #     sports_tags_by_id[tag_id] = "esports"

        if not sports_tags_by_id:
            raise PolymarketAPIError("Gamma /sports returned no usable sport tag IDs.")

        return sports_tags_by_id

    async def _fetch_raw_markets(self) -> list[RawMarket]:
        try:
            return await self._gamma.fetch_markets(active_only=True)
        except GammaAPIError as exc:
            raise PolymarketAPIError(str(exc)) from exc

    def _parse_raw_market(
        self,
        market: RawMarket,
        sport: str,
    ) -> MarketCandidateEvent:
        implied_prob_yes = float(market.yes_price)
        if not (0.0 <= implied_prob_yes <= 1.0):
            raise ValueError("Invalid implied probability range.")

        resolve_time = market.closes_at
        if resolve_time.tzinfo is None:
            resolve_time = resolve_time.replace(tzinfo=timezone.utc)
        game_start_time = market.game_start_time
        if game_start_time is not None and game_start_time.tzinfo is None:
            game_start_time = game_start_time.replace(tzinfo=timezone.utc)

        return MarketCandidateEvent(
            market_id=market.market_id,
            condition_id=market.condition_id,
            token_yes=market.token_yes,
            token_no=market.token_no,
            sport=sport,
            market_question=market.question,
            spread=0.0,
            liquidity=market.liquidity,
            volume=market.volume,
            resolve_time=resolve_time,
            implied_prob_yes=implied_prob_yes,
            game_start_time=game_start_time,
            outcome_labels=list(market.outcome_labels),
        )

    def _strict_live_match_skip_reason(self, market: RawMarket) -> str | None:
        text = market.question.strip()
        labels = [label.strip() for label in market.outcome_labels if label.strip()]
        normalized_labels = [self._normalize_label(label) for label in labels]
        has_matchup_shape = self._has_two_team_match_shape(text)

        if self._looks_like_futures_market(text) and not has_matchup_shape:
            return "futures_or_season_market"
        if market.game_start_time is None:
            return "missing_game_start_time"
        if len(labels) != 2:
            return "not_two_outcomes"
        if any(self._has_draw_or_tie_marker(label) for label in normalized_labels):
            return "draw_or_tie_outcome"
        if self._has_draw_or_tie_marker(self._normalize_label(text)):
            return "draw_or_tie_market"

        label_set = set(normalized_labels)
        if label_set == _GENERIC_BINARY_LABELS:
            if not has_matchup_shape:
                return "not_two_team_match"
            return None

        if any(label in _NON_TEAM_OUTCOME_LABELS for label in normalized_labels):
            return "not_team_winner_outcomes"
        return None

    def _resolve_raw_market_sport(
        self,
        market: RawMarket,
        sports_tags_by_id: dict[str, str],
    ) -> str | None:
        tag_ids = market.tags
        for tag_id in tag_ids:
            sport = sports_tags_by_id.get(tag_id)
            if sport is not None:
                return sport

        text = market.question.lower()
        if not text:
            return None
        if tag_ids & _GENERIC_POLYMARKET_SPORT_TAG_IDS and self._has_two_team_match_shape(text):
            return "sports"
        tokens = self._market_search_tokens(text)

        known_sports = set(sports_tags_by_id.values())
        known_sports.update(_POLYMARKET_SPORT_SLUGS)
        # known_sports.update(_POLYMARKET_ESPORT_SLUGS)  # DISABLED: e-sports market scanning
        for sport, keywords in self._keyword_map(known_sports).items():
            if any(self._keyword_matches_text(keyword, text, tokens) for keyword in keywords):
                return sport

        return None

    @classmethod
    def _keyword_map(cls, sports: set[str]) -> dict[str, set[str]]:
        keywords_by_sport: dict[str, set[str]] = {}
        for sport in sports:
            keywords = cls._sport_slug_variants(sport)
            keywords.update(_SPORT_ALIASES.get(sport, set()))
            keywords_by_sport[sport] = {keyword.lower() for keyword in keywords if keyword}
        return keywords_by_sport

    @staticmethod
    def _sport_slug_variants(sport: str) -> set[str]:
        normalized = sport.strip().lower()
        if not normalized:
            return set()
        variants = {normalized, normalized.replace("-", " "), normalized.replace("_", " ")}
        spaced_digits = re.sub(r"(?<=\D)(?=\d)|(?<=\d)(?=\D)", " ", normalized)
        variants.add(spaced_digits)
        if normalized.startswith("cric") and len(normalized) > 4:
            variants.add(f"cricket {normalized[4:]}")
        if normalized.startswith("bk") and len(normalized) > 2:
            variants.add(f"basketball {normalized[2:]}")
        return variants

    @staticmethod
    def _coerce_tag_ids(raw_value: Any) -> set[str]:
        if raw_value is None:
            return set()

        if isinstance(raw_value, (list, tuple, set)):
            tag_ids: set[str] = set()
            for item in raw_value:
                tag_ids.update(PolymarketClient._coerce_tag_ids(item))
            return tag_ids

        raw_text = str(raw_value).strip().lower()
        if not raw_text:
            return set()

        return {part.strip() for part in raw_text.split(",") if part.strip()}

    @staticmethod
    def _normalize_sport_name(raw_value: Any) -> str | None:
        if raw_value is None:
            return None
        normalized = str(raw_value).strip().lower().replace(" ", "-")
        if not normalized:
            return None
        return normalized

    @staticmethod
    def _market_search_tokens(text: str) -> set[str]:
        return {token for token in re.split(r"[^a-z0-9]+", text.lower()) if token}

    @staticmethod
    def _keyword_matches_text(keyword: str, text: str, tokens: set[str]) -> bool:
        normalized = keyword.strip().lower()
        if not normalized:
            return False
        if " " in normalized:
            return normalized in text
        return normalized in tokens

    @staticmethod
    def _normalize_label(value: str) -> str:
        return re.sub(r"\s+", " ", value.strip().lower())

    @staticmethod
    def _has_draw_or_tie_marker(value: str) -> bool:
        tokens = set(re.split(r"[^a-z0-9]+", value))
        return bool(tokens & _DRAW_OR_TIE_MARKERS)

    @staticmethod
    def _looks_like_futures_market(text: str) -> bool:
        normalized = text.strip().lower()
        return any(pattern.search(normalized) for pattern in _FUTURES_MARKET_PATTERNS)

    @staticmethod
    def _has_two_team_match_shape(text: str) -> bool:
        normalized = re.sub(r"\s+", " ", text.strip().lower())
        return any(pattern.search(normalized) for pattern in _MATCHUP_PATTERNS)


def filter_markets_by_horizon(
    markets: list[MarketCandidateEvent],
    *,
    max_horizon_hours: int,
    now: datetime | None = None,
) -> tuple[list[MarketCandidateEvent], int]:
    """Keep only markets starting/resolving within the configured short horizon window."""

    horizon_hours = max(int(max_horizon_hours), 1)
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    deadline = current_time + timedelta(hours=horizon_hours)

    kept: list[MarketCandidateEvent] = []
    filtered_out = 0
    for market in markets:
        market_time = market.game_start_time or market.resolve_time
        if market_time.tzinfo is None:
            market_time = market_time.replace(tzinfo=timezone.utc)

        if market_time < current_time or market_time > deadline:
            filtered_out += 1
            continue
        kept.append(market)
    return kept, filtered_out


def filter_markets_for_live_trading(
    markets: list[MarketCandidateEvent],
    *,
    start_window_hours: float = 1.0,
    max_elapsed_fraction: float = 1.0 / 3,
    missing_start_horizon_hours: float = 3.0,
    require_game_start_time: bool = True,
    max_event_duration_hours: float = 12.0,
    now: datetime | None = None,
) -> tuple[list[MarketCandidateEvent], int]:
    """Keep markets starting within start_window_hours OR already started with ≤ max_elapsed_fraction elapsed.

    Two conditions for keeping a market:
    1. Not yet started, but game_start_time is within start_window_hours from now.
    2. Already started, and elapsed fraction of duration is ≤ max_elapsed_fraction (default 1/3).
    """
    start_window_hours = max(float(start_window_hours), 0.0)
    max_elapsed_fraction = min(max(float(max_elapsed_fraction), 0.0), 1.0)
    missing_start_horizon_hours = max(float(missing_start_horizon_hours), 0.0)
    max_event_duration_seconds = max(float(max_event_duration_hours), 0.0) * 3600.0

    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    start_deadline = current_time + timedelta(hours=start_window_hours)
    missing_start_deadline = current_time + timedelta(hours=missing_start_horizon_hours)

    kept: list[MarketCandidateEvent] = []
    filtered_out = 0
    for market in markets:
        game_start = market.game_start_time
        resolve = market.resolve_time
        if game_start is not None and game_start.tzinfo is None:
            game_start = game_start.replace(tzinfo=timezone.utc)
        if resolve.tzinfo is None:
            resolve = resolve.replace(tzinfo=timezone.utc)

        if resolve <= current_time:
            filtered_out += 1
            continue

        if game_start is None:
            if require_game_start_time:
                filtered_out += 1
                continue
            if resolve <= missing_start_deadline:
                kept.append(market)
            else:
                filtered_out += 1
            continue

        duration = (resolve - game_start).total_seconds()
        if duration <= 0:
            filtered_out += 1
            continue
        if max_event_duration_seconds > 0 and duration > max_event_duration_seconds:
            filtered_out += 1
            continue

        if game_start > current_time:
            if game_start <= start_deadline:
                kept.append(market)
            else:
                filtered_out += 1
        else:
            elapsed_frac = (current_time - game_start).total_seconds() / duration
            if elapsed_frac <= max_elapsed_fraction:
                kept.append(market)
            else:
                filtered_out += 1

    return kept, filtered_out
