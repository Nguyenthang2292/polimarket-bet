# mypy: disable-error-code=import-untyped
from __future__ import annotations

import importlib
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from itertools import product
from typing import Any, cast
from urllib.parse import quote

from ._utils import (
    BASE_TRENDS_URL,
    _first_non_empty,
    _split_bracketed_list,
    _unix_to_datetime_utc,
)

try:
    pd: Any = importlib.import_module('pandas')
except ModuleNotFoundError as _pandas_exc:
    raise ModuleNotFoundError(
        "pandas is required for Google Trends support. "
        "Install it with: pip install pandas"
    ) from _pandas_exc


class TrendsApiMixin:
    def _unsupported_non_alpha(self, method_name: str) -> None:
        raise NotImplementedError(
            f"{method_name} is unavailable in non-alpha mode because Google removed the legacy endpoint. "
            "Use mode='alpha' with Google Trends API (Alpha) credentials, or a third-party provider."
        )

    def _default_block(self, req_json: Mapping[str, Any]) -> Mapping[str, Any]:
        default_block = req_json.get('default')
        if isinstance(default_block, Mapping):
            return cast(Mapping[str, Any], default_block)
        return req_json

    def interest_over_time(self) -> Any:
        if self.mode == 'alpha':
            payload = cast(dict[str, Any], self.interest_over_time_widget.get('request', {}))
            req_json = self._alpha_request('interest_over_time', payload=payload, method='post')
            default_block = self._default_block(cast(Mapping[str, Any], req_json))
            timeline = _first_non_empty(default_block.get('timelineData'), default_block.get('points'))
            if not isinstance(timeline, Sequence) or isinstance(timeline, (str, bytes)):
                return pd.DataFrame()

            rows: list[dict[str, Any]] = []
            for raw in timeline:
                if not isinstance(raw, Mapping):
                    continue
                item = cast(Mapping[str, Any], raw)
                values = item.get('value')
                row: dict[str, Any] = {
                    kw: int(values[idx]) if isinstance(values, Sequence) and idx < len(values) else 0
                    for idx, kw in enumerate(self.kw_list)
                }
                row['isPartial'] = bool(_first_non_empty(item.get('isPartial'), item.get('partial')))
                raw_time = _first_non_empty(item.get('time'), item.get('timestamp'), item.get('date'))
                if raw_time is None:
                    continue
                if str(raw_time).isdigit():
                    row['date'] = _unix_to_datetime_utc(raw_time)
                else:
                    row['date'] = datetime.fromisoformat(str(raw_time).replace('Z', '+00:00'))
                rows.append(row)

            if not rows:
                return pd.DataFrame()
            return pd.DataFrame(rows).set_index('date').sort_index()

        payload = {
            'req': json.dumps(self.interest_over_time_widget['request']),
            'token': str(self.interest_over_time_widget['token']),
            'tz': self.tz,
        }
        req_json = self._legacy_request(
            url=f'{BASE_TRENDS_URL}/api/widgetdata/multiline',
            method='get',
            trim_chars=5,
            params=payload,
        )
        df = pd.DataFrame(req_json['default']['timelineData'])
        if df.empty:
            return df

        df['date'] = [_unix_to_datetime_utc(v) for v in cast(list[object], df['time'].tolist())]
        df = df.set_index(['date']).sort_index()
        result_df = pd.DataFrame(
            [_split_bracketed_list(v) for v in cast(list[object], df['value'].tolist())],
            index=df.index,
        )
        for idx, (kw, g) in enumerate(product(self.kw_list, cast(list[str], self.geo))):
            name = kw if len(cast(list[str], self.geo)) == 1 else (kw, g)
            result_df[name] = result_df[idx].astype('int')
            del result_df[idx]

        if 'isPartial' in df:
            result_df['isPartial'] = [str(v).lower().find('true') != -1 for v in df['isPartial']]
        else:
            result_df['isPartial'] = False
        return result_df

    def multirange_interest_over_time(self) -> Any:
        if self.mode == 'alpha':
            payload = cast(dict[str, Any], self.interest_over_time_widget.get('request', {}))
            req_json = self._alpha_request('multirange_interest_over_time', payload=payload, method='post')
            default_block = self._default_block(cast(Mapping[str, Any], req_json))
            timeline = _first_non_empty(default_block.get('timelineData'), default_block.get('points'))
            if not isinstance(timeline, Sequence) or isinstance(timeline, (str, bytes)):
                return pd.DataFrame()
            return pd.json_normalize(list(timeline))

        payload = {
            'req': json.dumps(self.interest_over_time_widget['request']),
            'token': str(self.interest_over_time_widget['token']),
            'tz': self.tz,
        }
        req_json = self._legacy_request(
            url=f'{BASE_TRENDS_URL}/api/widgetdata/multirange',
            method='get',
            trim_chars=5,
            params=payload,
        )
        df = pd.DataFrame(req_json['default']['timelineData'])
        if df.empty:
            return df
        return pd.json_normalize(df['columnData'].tolist())

    def interest_by_region(
        self,
        resolution: str = 'COUNTRY',
        inc_low_vol: bool = False,
        inc_geo_code: bool = False,
    ) -> Any:
        if self.mode == 'alpha':
            payload = cast(dict[str, Any], self.interest_by_region_widget.get('request', {})).copy()
            payload['resolution'] = resolution
            payload['includeLowSearchVolumeGeos'] = inc_low_vol
            req_json = self._alpha_request('interest_by_region', payload=payload, method='post')
            default_block = self._default_block(cast(Mapping[str, Any], req_json))
            geo_rows = _first_non_empty(default_block.get('geoMapData'), default_block.get('regions'))
            if not isinstance(geo_rows, Sequence) or isinstance(geo_rows, (str, bytes)):
                return pd.DataFrame()

            rows: list[dict[str, Any]] = []
            for raw in geo_rows:
                if not isinstance(raw, Mapping):
                    continue
                item = cast(Mapping[str, Any], raw)
                row: dict[str, Any] = {'geoName': _first_non_empty(item.get('geoName'), item.get('region'))}
                values = item.get('value')
                for idx, kw in enumerate(self.kw_list):
                    row[kw] = int(values[idx]) if isinstance(values, Sequence) and idx < len(values) else 0
                if inc_geo_code:
                    row['geoCode'] = _first_non_empty(item.get('geoCode'), item.get('regionCode'))
                rows.append(row)
            if not rows:
                return pd.DataFrame()
            return pd.DataFrame(rows).set_index('geoName').sort_index()

        region_payload: dict[str, Any] = {}
        if self.geo == '':
            self.interest_by_region_widget['request']['resolution'] = resolution
        elif self.geo == 'US' and resolution in ['DMA', 'CITY', 'REGION']:
            self.interest_by_region_widget['request']['resolution'] = resolution

        self.interest_by_region_widget['request']['includeLowSearchVolumeGeos'] = inc_low_vol
        region_payload['req'] = json.dumps(self.interest_by_region_widget['request'])
        region_payload['token'] = self.interest_by_region_widget['token']
        region_payload['tz'] = self.tz
        req_json = self._legacy_request(
            url=f'{BASE_TRENDS_URL}/api/widgetdata/comparedgeo',
            method='get',
            trim_chars=5,
            params=region_payload,
        )
        df = pd.DataFrame(req_json['default']['geoMapData'])
        if df.empty:
            return df

        geo_column = 'geoCode' if 'geoCode' in df.columns else 'coordinates'
        df = df[['geoName', geo_column, 'value']].set_index(['geoName']).sort_index()
        result_df = pd.DataFrame(
            [_split_bracketed_list(v) for v in cast(list[object], df['value'].tolist())],
            index=df.index,
        )
        if inc_geo_code:
            result_df[geo_column] = df[geo_column]
        for idx, kw in enumerate(self.kw_list):
            result_df[kw] = result_df[idx].astype('int')
            del result_df[idx]
        return result_df

    def related_topics(self) -> dict[str, dict[str, Any]]:
        if self.mode == 'alpha':
            payload = cast(dict[str, Any], self.token_payload.get('request', {}))
            req_json = self._alpha_request('related_topics', payload=payload, method='post')
            ranked = self._default_block(cast(Mapping[str, Any], req_json)).get('rankedList', [])
            top_df = None
            rising_df = None
            if isinstance(ranked, Sequence) and len(ranked) > 0:
                try:
                    top_df = pd.json_normalize(cast(Mapping[str, Any], ranked[0])['rankedKeyword'], sep='_')
                except Exception:
                    top_df = None
            if isinstance(ranked, Sequence) and len(ranked) > 1:
                try:
                    rising_df = pd.json_normalize(cast(Mapping[str, Any], ranked[1])['rankedKeyword'], sep='_')
                except Exception:
                    rising_df = None
            key = self.kw_list[0] if self.kw_list else ''
            return {key: {'rising': rising_df, 'top': top_df}}

        related_payload: dict[str, Any] = {}
        result_dict: dict[str, dict[str, Any]] = {}
        for request_json in self.related_topics_widget_list:
            try:
                kw = request_json['request']['restriction']['complexKeywordsRestriction']['keyword'][0]['value']
            except KeyError:
                kw = ''
            related_payload['req'] = json.dumps(request_json['request'])
            related_payload['token'] = request_json['token']
            related_payload['tz'] = self.tz
            req_json = self._legacy_request(
                url=f'{BASE_TRENDS_URL}/api/widgetdata/relatedsearches',
                method='get',
                trim_chars=5,
                params=related_payload,
            )
            try:
                df_top = pd.json_normalize(req_json['default']['rankedList'][0]['rankedKeyword'], sep='_')
            except Exception:
                df_top = None
            try:
                df_rising = pd.json_normalize(req_json['default']['rankedList'][1]['rankedKeyword'], sep='_')
            except Exception:
                df_rising = None
            result_dict[kw] = {'rising': df_rising, 'top': df_top}
        return result_dict

    def related_queries(self) -> dict[str, dict[str, Any]]:
        payload = cast(dict[str, Any], self.token_payload.get('request', {}))
        if self.mode == 'alpha':
            req_json = self._alpha_request('related_queries', payload=payload, method='post')
        else:
            request_json = (
                self.related_queries_widget_list[0]
                if self.related_queries_widget_list
                else {'request': {}, 'token': ''}
            )
            payload = {'req': json.dumps(request_json['request']), 'token': request_json['token'], 'tz': self.tz}
            req_json = self._legacy_request(
                url=f'{BASE_TRENDS_URL}/api/widgetdata/relatedsearches',
                method='get',
                trim_chars=5,
                params=payload,
            )

        ranked = self._default_block(cast(Mapping[str, Any], req_json)).get('rankedList', [])
        top_df = None
        rising_df = None
        if isinstance(ranked, Sequence) and len(ranked) > 0:
            try:
                top_df = pd.DataFrame(cast(Mapping[str, Any], ranked[0])['rankedKeyword'])[['query', 'value']]
            except Exception:
                top_df = None
        if isinstance(ranked, Sequence) and len(ranked) > 1:
            try:
                rising_df = pd.DataFrame(cast(Mapping[str, Any], ranked[1])['rankedKeyword'])[['query', 'value']]
            except Exception:
                rising_df = None
        key = self.kw_list[0] if self.kw_list else ''
        return {key: {'top': top_df, 'rising': rising_df}}

    def trending_searches(self, pn: str = 'united_states') -> Any:
        if self.mode == 'non-alpha':
            self._unsupported_non_alpha('trending_searches')
        req_json = self._alpha_request(
            'trending_searches',
            payload={'geo': pn, 'language': self.hl, 'timeZone': self.tz},
            method='post',
        )
        rows = _first_non_empty(
            self._default_block(cast(Mapping[str, Any], req_json)).get('trendingSearches'),
            self._default_block(cast(Mapping[str, Any], req_json)).get('items'),
        )
        return pd.DataFrame(list(rows)) if isinstance(rows, Sequence) and not isinstance(rows, (str, bytes)) else pd.DataFrame()

    def today_searches(self, pn: str = 'US') -> Any:
        if self.mode == 'non-alpha':
            self._unsupported_non_alpha('today_searches')
        req_json = self._alpha_request(
            'today_searches',
            payload={'geo': pn, 'language': self.hl, 'timeZone': self.tz},
            method='post',
        )
        items = _first_non_empty(
            self._default_block(cast(Mapping[str, Any], req_json)).get('todaySearches'),
            self._default_block(cast(Mapping[str, Any], req_json)).get('items'),
        )
        if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
            return pd.Series(dtype='object')
        return pd.Series([
            str(_first_non_empty(item.get('title'), item.get('query'), ''))
            if isinstance(item, Mapping) else str(item)
            for item in items
        ])

    def realtime_trending_searches(self, pn: str = 'US', cat: str = 'all', count: int = 300) -> Any:
        if self.mode == 'non-alpha':
            self._unsupported_non_alpha('realtime_trending_searches')
        req_json = self._alpha_request(
            'realtime_trending_searches',
            payload={'geo': pn, 'category': cat, 'maxResults': count, 'language': self.hl, 'timeZone': self.tz},
            method='post',
        )
        rows = _first_non_empty(
            self._default_block(cast(Mapping[str, Any], req_json)).get('trendingStories'),
            self._default_block(cast(Mapping[str, Any], req_json)).get('items'),
        )
        if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
            return pd.DataFrame(columns=['entityNames', 'title'])
        out = []
        for row in rows:
            if isinstance(row, Mapping):
                out.append({
                    'entityNames': _first_non_empty(row.get('entityNames'), row.get('entities'), []),
                    'title': _first_non_empty(row.get('title'), row.get('headline'), ''),
                })
        return pd.DataFrame(out)

    def top_charts(self, date: int | str, hl: str = 'en-US', tz: int = 300, geo: str = 'GLOBAL') -> Any:
        try:
            parsed_date = int(date)
        except (TypeError, ValueError) as exc:
            raise ValueError('The date must be a year with format YYYY.') from exc
        if self.mode == 'non-alpha':
            self._unsupported_non_alpha('top_charts')
        req_json = self._alpha_request(
            'top_charts',
            payload={'year': parsed_date, 'language': hl, 'timeZone': tz, 'geo': geo},
            method='post',
        )
        rows = _first_non_empty(
            self._default_block(cast(Mapping[str, Any], req_json)).get('listItems'),
            self._default_block(cast(Mapping[str, Any], req_json)).get('items'),
        )
        return pd.DataFrame(list(rows)) if isinstance(rows, Sequence) and not isinstance(rows, (str, bytes)) else None

    def suggestions(self, keyword: str) -> Any:
        if self.mode == 'alpha':
            req_json = self._alpha_request(
                'suggestions',
                payload={'keyword': keyword, 'language': self.hl, 'timeZone': self.tz},
                method='post',
            )
            topics = _first_non_empty(
                self._default_block(cast(Mapping[str, Any], req_json)).get('topics'),
                self._default_block(cast(Mapping[str, Any], req_json)).get('suggestions'),
            )
            return list(topics) if isinstance(topics, Sequence) and not isinstance(topics, (str, bytes)) else []

        kw_param = quote(keyword)
        req_json = self._legacy_request(
            url=f'{BASE_TRENDS_URL}/api/autocomplete/{kw_param}',
            params={'hl': self.hl},
            method='get',
            trim_chars=5,
        )
        return req_json['default']['topics']

    def categories(self) -> Any:
        if self.mode == 'alpha':
            return self._alpha_request(
                'categories',
                payload={'language': self.hl, 'timeZone': self.tz},
                method='get',
            )
        return self._legacy_request(
            url=f'{BASE_TRENDS_URL}/api/explore/pickers/category',
            params={'hl': self.hl},
            method='get',
            trim_chars=5,
        )

    def get_historical_interest(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError(
            'This method is removed. Use interest_over_time() in alpha/non-alpha mode instead.'
        )
