# mypy: disable-error-code=import-untyped
from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any, Literal, cast

from ._http import HttpMixin
from ._payload import PayloadMixin
from ._trends import TrendsApiMixin
from ._utils import BASE_TRENDS_URL, TrendMode


class TrendReq(HttpMixin, PayloadMixin, TrendsApiMixin):
    GET_METHOD = 'get'
    POST_METHOD = 'post'

    GENERAL_URL = f'{BASE_TRENDS_URL}/api/explore'
    INTEREST_OVER_TIME_URL = f'{BASE_TRENDS_URL}/api/widgetdata/multiline'
    MULTIRANGE_INTEREST_OVER_TIME_URL = f'{BASE_TRENDS_URL}/api/widgetdata/multirange'
    INTEREST_BY_REGION_URL = f'{BASE_TRENDS_URL}/api/widgetdata/comparedgeo'
    RELATED_QUERIES_URL = f'{BASE_TRENDS_URL}/api/widgetdata/relatedsearches'
    TRENDING_SEARCHES_URL = f'{BASE_TRENDS_URL}/hottrends/visualize/internal/data'
    TOP_CHARTS_URL = f'{BASE_TRENDS_URL}/api/topcharts'
    SUGGESTIONS_URL = f'{BASE_TRENDS_URL}/api/autocomplete/'
    CATEGORIES_URL = f'{BASE_TRENDS_URL}/api/explore/pickers/category'
    TODAY_SEARCHES_URL = f'{BASE_TRENDS_URL}/api/dailytrends'
    REALTIME_TRENDING_SEARCHES_URL = f'{BASE_TRENDS_URL}/api/realtimetrends'

    DEFAULT_ALPHA_BASE_URL = 'https://trends.googleapis.com'
    ENDPOINT_ENV_PREFIX = 'GOOGLE_TRENDS_ALPHA_ENDPOINT_'
    DEFAULT_ALPHA_ENDPOINTS: dict[str, str] = {
        'interest_over_time': '/v1alpha/interestOverTime:query',
        'multirange_interest_over_time': '/v1alpha/interestOverTime:queryMultiRange',
        'interest_by_region': '/v1alpha/interestByRegion:query',
        'related_topics': '/v1alpha/relatedTopics:query',
        'related_queries': '/v1alpha/relatedQueries:query',
        'trending_searches': '/v1alpha/trendingSearches:query',
        'today_searches': '/v1alpha/todaySearches:query',
        'realtime_trending_searches': '/v1alpha/realtimeTrendingSearches:query',
        'top_charts': '/v1alpha/topCharts:query',
        'suggestions': '/v1alpha/suggestions:query',
        'categories': '/v1alpha/categories:list',
    }

    ERROR_CODES = (500, 502, 504, 429)

    def __init__(
        self,
        hl: str = 'en-US',
        tz: int = 360,
        geo: str = '',
        timeout: tuple[float, float] = (2, 5),
        proxies: Sequence[str] | str | None = None,
        retries: int = 0,
        backoff_factor: float = 0,
        requests_args: Mapping[str, Any] | None = None,
        mode: TrendMode = 'auto',
        alpha_base_url: str | None = None,
        alpha_api_key: str | None = None,
        alpha_bearer_token: str | None = None,
        alpha_endpoints: Mapping[str, str] | None = None,
    ) -> None:
        self.google_rl = 'You have reached your quota limit. Please try again later.'
        self.results: Any = None
        self.tz = tz
        self.hl = hl
        self.geo = geo
        self.kw_list: list[str] = []
        self.timeout = timeout

        if not proxies:
            self.proxies: list[str] = []
        elif isinstance(proxies, str):
            self.proxies = [proxies]
        else:
            self.proxies = list(proxies)

        self.retries = retries
        self.backoff_factor = backoff_factor
        self.proxy_index = 0
        self.requests_args: dict[str, Any] = dict(requests_args or {})

        self.headers: dict[str, str] = {'accept-language': self.hl}
        extra_headers = self.requests_args.pop('headers', None)
        if isinstance(extra_headers, Mapping):
            for key, value in cast(Mapping[object, object], extra_headers).items():
                self.headers[str(key)] = str(value)

        self.alpha_base_url = (
            alpha_base_url
            or os.getenv('GOOGLE_TRENDS_ALPHA_BASE_URL')
            or self.DEFAULT_ALPHA_BASE_URL
        ).rstrip('/')
        resolved_alpha_api_key = alpha_api_key if alpha_api_key is not None else os.getenv('GOOGLE_TRENDS_ALPHA_API_KEY', '')
        resolved_alpha_bearer_token = (
            alpha_bearer_token
            if alpha_bearer_token is not None
            else os.getenv('GOOGLE_TRENDS_ALPHA_BEARER_TOKEN', '')
        )
        self.alpha_api_key: str = resolved_alpha_api_key
        self.alpha_bearer_token: str = resolved_alpha_bearer_token
        self.alpha_endpoints: dict[str, str] = dict(self.DEFAULT_ALPHA_ENDPOINTS)
        for key in list(self.alpha_endpoints.keys()):
            env_key = f'{self.ENDPOINT_ENV_PREFIX}{key.upper()}'
            env_value = os.getenv(env_key)
            if env_value:
                self.alpha_endpoints[key] = env_value
        if alpha_endpoints:
            for key, value in alpha_endpoints.items():
                self.alpha_endpoints[str(key)] = str(value)

        has_alpha_credentials = bool(self.alpha_api_key or self.alpha_bearer_token)
        raw_mode = (mode or os.getenv('GOOGLE_TRENDS_MODE', 'auto')).lower()
        if raw_mode not in ('auto', 'alpha', 'non-alpha'):
            raise ValueError("mode must be one of: 'auto', 'alpha', 'non-alpha'")

        if raw_mode == 'auto':
            self.mode: Literal['alpha', 'non-alpha'] = 'alpha' if has_alpha_credentials else 'non-alpha'
        elif raw_mode == 'alpha':
            if not has_alpha_credentials:
                raise ValueError(
                    "mode='alpha' requires GOOGLE_TRENDS_ALPHA_API_KEY or GOOGLE_TRENDS_ALPHA_BEARER_TOKEN"
                )
            self.mode = 'alpha'
        else:
            self.mode = 'non-alpha'

        self.token_payload: dict[str, Any] = {}
        self.interest_over_time_widget: dict[str, Any] = {}
        self.interest_by_region_widget: dict[str, Any] = {}
        self.related_topics_widget_list: list[dict[str, Any]] = []
        self.related_queries_widget_list: list[dict[str, Any]] = []

        self.cookies: dict[str, str] = {}
        if self.mode == 'non-alpha':
            self.cookies = self.GetGoogleCookie()
