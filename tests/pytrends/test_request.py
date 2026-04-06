from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.pytrends import _http as _pytrends_http
from src.pytrends import exceptions
from src.pytrends.request import TrendReq


def make_alpha_trend(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> TrendReq:
    monkeypatch.delenv('GOOGLE_TRENDS_ALPHA_API_KEY', raising=False)
    monkeypatch.delenv('GOOGLE_TRENDS_ALPHA_BEARER_TOKEN', raising=False)
    return TrendReq(alpha_api_key='test-api-key', **kwargs)


def make_non_alpha_trend(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> TrendReq:
    monkeypatch.delenv('GOOGLE_TRENDS_ALPHA_API_KEY', raising=False)
    monkeypatch.delenv('GOOGLE_TRENDS_ALPHA_BEARER_TOKEN', raising=False)
    monkeypatch.setattr(TrendReq, 'GetGoogleCookie', lambda self: {'NID': 'cookie'})
    kwargs.setdefault('mode', 'non-alpha')
    return TrendReq(**kwargs)


def test_mode_auto_without_credentials_uses_non_alpha(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_non_alpha_trend(monkeypatch, mode='auto')
    assert trend.mode == 'non-alpha'


def test_mode_alpha_requires_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv('GOOGLE_TRENDS_ALPHA_API_KEY', raising=False)
    monkeypatch.delenv('GOOGLE_TRENDS_ALPHA_BEARER_TOKEN', raising=False)
    with pytest.raises(ValueError, match="mode='alpha' requires"):
        TrendReq(mode='alpha')


def test_mode_auto_with_env_key_uses_alpha(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('GOOGLE_TRENDS_ALPHA_API_KEY', 'env-key')
    trend = TrendReq(mode='auto')
    assert trend.mode == 'alpha'
    assert trend.alpha_api_key == 'env-key'


def test_get_new_proxy_wraps_index(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch, proxies=['a', 'b', 'c'])
    trend.proxy_index = 1
    trend.GetNewProxy()
    assert trend.proxy_index == 2
    trend.GetNewProxy()
    assert trend.proxy_index == 0


def test_endpoint_url_honors_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('GOOGLE_TRENDS_ALPHA_ENDPOINT_INTEREST_OVER_TIME', '/v1alpha/custom:interestOverTime')
    trend = make_alpha_trend(monkeypatch)
    assert trend._endpoint_url('interest_over_time').endswith('/v1alpha/custom:interestOverTime')


def test_alpha_request_post_success(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch, alpha_bearer_token='abc-token')
    session = MagicMock()
    session.post.return_value = MagicMock(status_code=200, json=lambda: {'ok': True})
    monkeypatch.setattr(_pytrends_http, 'requests', MagicMock(session=lambda: session))

    payload = trend._alpha_request('suggestions', payload={'keyword': 'bitcoin'})
    assert payload == {'ok': True}
    kwargs = session.post.call_args.kwargs
    assert kwargs['params']['key'] == 'test-api-key'
    assert kwargs['headers']['authorization'] == 'Bearer abc-token'


def test_alpha_request_get_success(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch)
    session = MagicMock()
    session.get.return_value = MagicMock(status_code=200, json=lambda: {'children': [{'id': 1}]})
    monkeypatch.setattr(_pytrends_http, 'requests', MagicMock(session=lambda: session))
    payload = trend._alpha_request('categories', method=TrendReq.GET_METHOD)
    assert payload['children'][0]['id'] == 1


def test_alpha_request_raises_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch)
    session = MagicMock()
    session.post.return_value = MagicMock(status_code=429)
    monkeypatch.setattr(_pytrends_http, 'requests', MagicMock(session=lambda: session))
    with pytest.raises(exceptions.TooManyRequestsError):
        trend._alpha_request('suggestions', payload={'keyword': 'btc'})

    session.post.return_value = MagicMock(status_code=503)
    with pytest.raises(exceptions.ResponseError):
        trend._alpha_request('suggestions', payload={'keyword': 'btc'})


def test_build_payload_sets_alpha_request_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch)
    trend.build_payload(['bitcoin', 'ethereum'], geo='US', timeframe='today 12-m', cat=3)
    payload = trend.token_payload['request']
    assert payload['category'] == 3
    assert len(payload['comparisonItems']) == 2
    assert payload['comparisonItems'][0]['keyword'] == 'bitcoin'


def test_interest_over_time_builds_dataframe(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch)
    trend.build_payload(['bitcoin'], geo='US', timeframe='today 12-m')
    monkeypatch.setattr(
        trend,
        '_alpha_request',
        MagicMock(
            return_value={
                'default': {
                    'timelineData': [
                        {'time': '1704153600', 'value': [20], 'isPartial': [True]},
                        {'time': '1704067200', 'value': [10], 'isPartial': [False]},
                    ]
                }
            }
        ),
    )
    result = trend.interest_over_time()
    assert list(result['bitcoin']) == [10, 20]


def test_interest_by_region_builds_dataframe(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch)
    trend.build_payload(['bitcoin'], geo='US')
    monkeypatch.setattr(
        trend,
        '_alpha_request',
        MagicMock(return_value={'default': {'geoMapData': [{'geoName': 'Canada', 'geoCode': 'CA', 'value': [42]}]}}),
    )
    result = trend.interest_by_region(inc_geo_code=True)
    assert result.loc['Canada', 'bitcoin'] == 42
    assert result.loc['Canada', 'geoCode'] == 'CA'


def test_related_queries_parses_ranked_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch)
    trend.build_payload(['bitcoin'], geo='US')
    monkeypatch.setattr(
        trend,
        '_alpha_request',
        MagicMock(
            return_value={
                'default': {
                    'rankedList': [
                        {'rankedKeyword': [{'query': 'btc', 'value': 100}]},
                        {'rankedKeyword': [{'query': 'bitcoin price', 'value': 80}]},
                    ]
                }
            }
        ),
    )
    result = trend.related_queries()
    assert 'bitcoin' in result
    assert list(result['bitcoin']['top'].columns) == ['query', 'value']


def test_non_alpha_unsupported_endpoints_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_non_alpha_trend(monkeypatch)
    with pytest.raises(NotImplementedError):
        trend.trending_searches()
    with pytest.raises(NotImplementedError):
        trend.today_searches()
    with pytest.raises(NotImplementedError):
        trend.realtime_trending_searches()
    with pytest.raises(NotImplementedError):
        trend.top_charts(2024)


def test_non_alpha_suggestions_and_categories_use_legacy(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_non_alpha_trend(monkeypatch)
    legacy_mock = MagicMock(return_value={'default': {'topics': [{'title': 'Bitcoin'}]}})
    monkeypatch.setattr(trend, '_legacy_request', legacy_mock)
    suggestions = trend.suggestions('foo bar')
    assert suggestions == [{'title': 'Bitcoin'}]
    assert 'foo%20bar' in legacy_mock.call_args.kwargs['url']

    monkeypatch.setattr(trend, '_legacy_request', MagicMock(return_value={'children': [{'id': 1}]}))
    categories = trend.categories()
    assert categories == {'children': [{'id': 1}]}


def test_get_historical_interest_raises_not_implemented(monkeypatch: pytest.MonkeyPatch) -> None:
    trend = make_alpha_trend(monkeypatch)
    with pytest.raises(NotImplementedError, match='removed'):
        trend.get_historical_interest()


def test_response_error_factory_still_works() -> None:
    response = SimpleNamespace(status_code=503)
    err = exceptions.ResponseError.from_response(response)
    assert '503' in str(err)
    assert err.response is response
