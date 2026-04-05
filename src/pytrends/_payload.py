from __future__ import annotations

import json
from collections.abc import Sequence
from itertools import product
from typing import Any, Literal, cast

from ._utils import BASE_TRENDS_URL


class PayloadMixin:
    mode: Literal['alpha', 'non-alpha']
    geo: str | list[str]
    hl: str
    tz: int
    kw_list: list[str]
    token_payload: dict[str, Any]
    interest_over_time_widget: dict[str, Any]
    interest_by_region_widget: dict[str, Any]
    related_topics_widget_list: list[dict[str, Any]]
    related_queries_widget_list: list[dict[str, Any]]

    def _legacy_request(
        self,
        url: str,
        method: str = 'get',
        trim_chars: int = 0,
        **kwargs: Any,
    ) -> Any:
        raise NotImplementedError

    def build_payload(
        self,
        kw_list: Sequence[str],
        cat: int = 0,
        timeframe: str | Sequence[str] = 'today 5-y',
        geo: str | Sequence[str] = '',
        gprop: str = '',
    ) -> None:
        if gprop not in ['', 'images', 'news', 'youtube', 'froogle']:
            raise ValueError('gprop must be empty (web), images, news, youtube, or froogle')

        self.kw_list = list(kw_list)

        if self.mode == 'alpha':
            resolved_geo = geo if geo else self.geo
            if isinstance(resolved_geo, str):
                self.geo = resolved_geo
                geo_values: list[str] = [resolved_geo]
            else:
                geo_values = [str(item) for item in resolved_geo]
                self.geo = list(geo_values)

            if isinstance(timeframe, str):
                timeframe_values = [timeframe] * (len(self.kw_list) * len(geo_values))
            else:
                timeframe_values = [str(item) for item in timeframe]

            comparison_items: list[dict[str, str]] = []
            index = 0
            for geo_code in geo_values:
                for keyword in self.kw_list:
                    tf = timeframe_values[index] if index < len(timeframe_values) else timeframe_values[-1]
                    comparison_items.append({'keyword': keyword, 'geo': geo_code, 'timeframe': tf})
                    index += 1

            self.token_payload = {
                'request': {
                    'language': self.hl,
                    'timeZone': self.tz,
                    'category': cat,
                    'property': gprop,
                    'comparisonItems': comparison_items,
                }
            }
            self._tokens()
            return

        resolved_geo = geo if geo else self.geo
        if isinstance(resolved_geo, str):
            legacy_geo_values: list[str] = [resolved_geo]
            self.geo = resolved_geo
        else:
            legacy_geo_values = [str(item) for item in resolved_geo]
            self.geo = list(legacy_geo_values)

        legacy_comparison_items: list[dict[str, str]] = []
        request_data: dict[str, Any] = {'comparisonItem': legacy_comparison_items, 'category': cat, 'property': gprop}
        self.token_payload = {'hl': self.hl, 'tz': self.tz, 'req': request_data}

        if not isinstance(timeframe, str):
            timeframes = list(timeframe)
            for index, (kw, geo_code) in enumerate(product(self.kw_list, legacy_geo_values)):
                legacy_comparison_items.append({'keyword': kw, 'time': timeframes[index], 'geo': geo_code})
        else:
            for kw, geo_code in product(self.kw_list, legacy_geo_values):
                legacy_comparison_items.append({'keyword': kw, 'time': timeframe, 'geo': geo_code})

        self.token_payload['req'] = json.dumps(request_data)
        self._tokens()

    def _tokens(self) -> None:
        if self.mode == 'alpha':
            request_payload = cast(dict[str, Any], self.token_payload.get('request', {}))
            self.interest_over_time_widget = {'request': dict(request_payload)}
            self.interest_by_region_widget = {'request': dict(request_payload)}
            self.related_topics_widget_list = [{'request': dict(request_payload)}]
            self.related_queries_widget_list = [{'request': dict(request_payload)}]
            return

        widget_dicts = self._legacy_request(
            url=f'{BASE_TRENDS_URL}/api/explore',
            method='post',
            params=self.token_payload,
            trim_chars=4,
        )['widgets']

        first_region_token = True
        self.related_queries_widget_list[:] = []
        self.related_topics_widget_list[:] = []

        for widget in widget_dicts:
            if widget['id'] == 'TIMESERIES':
                self.interest_over_time_widget = widget
            if widget['id'] == 'GEO_MAP' and first_region_token:
                self.interest_by_region_widget = widget
                first_region_token = False
            if 'RELATED_TOPICS' in widget['id']:
                self.related_topics_widget_list.append(widget)
            if 'RELATED_QUERIES' in widget['id']:
                self.related_queries_widget_list.append(widget)
