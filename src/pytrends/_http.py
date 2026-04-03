# mypy: ignore-errors
from __future__ import annotations

import importlib
import json
from collections.abc import Mapping
from typing import Any, Literal

from . import exceptions
from ._utils import BASE_TRENDS_URL

requests: Any = importlib.import_module('requests')
HTTPAdapter: Any = importlib.import_module('requests.adapters').HTTPAdapter
Retry: Any = importlib.import_module('urllib3.util.retry').Retry

_ERROR_CODES = (500, 502, 504, 429)


class HttpMixin:
    mode: Literal['alpha', 'non-alpha']
    requests_args: dict[str, Any]
    hl: str
    timeout: tuple[float, float]
    proxies: list[str]
    proxy_index: int
    retries: int
    backoff_factor: float
    alpha_endpoints: dict[str, str]
    alpha_base_url: str
    alpha_api_key: str
    alpha_bearer_token: str
    headers: dict[str, str]
    cookies: dict[str, str]

    def GetGoogleCookie(self: Any) -> dict[str, str]:
        if self.mode == 'alpha':
            return {}

        while True:
            if 'proxies' in self.requests_args:
                try:
                    cookies = requests.get(
                        f'{BASE_TRENDS_URL}/explore/?geo={self.hl[-2:]}',
                        timeout=self.timeout,
                        **self.requests_args,
                    ).cookies.items()
                    return {key: value for key, value in cookies if key == 'NID'}
                except Exception:
                    continue

            proxy: dict[str, str] | None = {'https': self.proxies[self.proxy_index]} if self.proxies else None
            try:
                cookies = requests.get(
                    f'{BASE_TRENDS_URL}/explore/?geo={self.hl[-2:]}',
                    timeout=self.timeout,
                    proxies=proxy,
                    **self.requests_args,
                ).cookies.items()
                return {key: value for key, value in cookies if key == 'NID'}
            except requests.exceptions.ProxyError:
                if len(self.proxies) > 1:
                    self.proxies.remove(self.proxies[self.proxy_index])
                else:
                    raise

    def GetNewProxy(self: Any) -> None:
        if not self.proxies:
            return
        if self.proxy_index < (len(self.proxies) - 1):
            self.proxy_index += 1
        else:
            self.proxy_index = 0

    def _build_session(self: Any) -> Any:
        session = requests.session()
        if self.retries > 0 or self.backoff_factor > 0:
            retry = Retry(
                total=self.retries,
                read=self.retries,
                connect=self.retries,
                backoff_factor=self.backoff_factor,
                status_forcelist=_ERROR_CODES,
                allowed_methods=frozenset(['GET', 'POST']),
            )
            session.mount('https://', HTTPAdapter(max_retries=retry))
        return session

    def _endpoint_url(self: Any, endpoint_key: str) -> str:
        endpoint = self.alpha_endpoints.get(endpoint_key)
        if not endpoint:
            raise ValueError(f'Missing Alpha endpoint mapping for {endpoint_key!r}')
        if endpoint.startswith('http://') or endpoint.startswith('https://'):
            return endpoint
        return f'{self.alpha_base_url}/{endpoint.lstrip("/")}'

    def _alpha_request(
        self: Any,
        endpoint_key: str,
        payload: Mapping[str, Any] | None = None,
        method: str = 'post',
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        session = self._build_session()
        url = self._endpoint_url(endpoint_key)

        query_params: dict[str, Any] = dict(params or {})
        if self.alpha_api_key:
            query_params.setdefault('key', self.alpha_api_key)

        headers = dict(self.headers)
        if self.alpha_bearer_token:
            headers['authorization'] = f'Bearer {self.alpha_bearer_token}'

        call_kwargs: dict[str, Any] = dict(self.requests_args)
        call_kwargs['headers'] = headers
        call_kwargs['timeout'] = self.timeout
        if self.proxies and 'proxies' not in call_kwargs:
            call_kwargs['proxies'] = {'https': self.proxies[self.proxy_index]}

        if method == 'post':
            response = session.post(url, params=query_params, json=dict(payload or {}), **call_kwargs)
        else:
            merged_params = dict(query_params)
            if payload:
                merged_params.update(payload)
            response = session.get(url, params=merged_params, **call_kwargs)

        if self.proxies:
            self.GetNewProxy()

        if response.status_code == 429:
            raise exceptions.TooManyRequestsError.from_response(response)
        if response.status_code < 200 or response.status_code >= 300:
            raise exceptions.ResponseError.from_response(response)

        try:
            return response.json()
        except Exception as exc:
            raise exceptions.ResponseError(
                f'Google Trends API (Alpha) returned a non-JSON response: {exc}',
                response,
            ) from exc

    def _legacy_request(
        self: Any,
        url: str,
        method: str = 'get',
        trim_chars: int = 0,
        **kwargs: Any,
    ) -> Any:
        session = self._build_session()
        session.headers.update(self.headers)

        if self.proxies:
            self.cookies = self.GetGoogleCookie()
            session.proxies.update({'https': self.proxies[self.proxy_index]})

        if method == 'post':
            response = session.post(url, timeout=self.timeout, cookies=self.cookies, **kwargs, **self.requests_args)
        else:
            response = session.get(url, timeout=self.timeout, cookies=self.cookies, **kwargs, **self.requests_args)

        content_type = response.headers.get('Content-Type', '')
        is_json_like = (
            'application/json' in content_type
            or 'application/javascript' in content_type
            or 'text/javascript' in content_type
        )

        if response.status_code == 200 and is_json_like:
            content = response.text[trim_chars:]
            if self.proxies:
                self.GetNewProxy()
            return json.loads(content)

        if response.status_code == 429:
            raise exceptions.TooManyRequestsError.from_response(response)
        raise exceptions.ResponseError.from_response(response)
