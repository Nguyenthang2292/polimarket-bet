from __future__ import annotations

from typing import cast

import structlog

from src.live_trading.headless_mod.config import (
    _float_env,
    _int_env,
    _resolve_cookie_path,
    _resolve_deepseek_key_string,
    _resolve_gemini_key_string,
    _resolve_gemini_search_timeout_sec,
    _resolve_grok_extract_timeout_sec,
    _resolve_profile_dir,
    _resolve_web_client_headless,
    _sentiment_pipeline_enabled,
    _use_headless_twitter,
    _use_headless_gemini,
    _use_headless_grok,
)

logger = structlog.get_logger()


def _build_enrichment_service():
    from src.config import settings
    from src.enrichment.data_gatherer import DataGatherer
    from src.enrichment.deepseek_text_client import DeepSeekTextClient
    from src.enrichment.dual_signal_extractor import DualSignalExtractor
    from src.enrichment.enrichment_service import EnrichmentService
    from src.enrichment.fallback_llm_client import FallbackLLMClient
    from src.enrichment.gemini_text_client import GeminiTextClient
    from src.enrichment.gemini_web_client import GeminiWebClient
    from src.enrichment.grok_client import GrokClient
    from src.enrichment.grok_web_client import GrokWebClient
    from src.enrichment.protocols import GeminiLike, GrokLike
    from src.enrichment.provider_breaker_instances import build_circuit_breaker
    from src.enrichment.pytrends_adapter import PyTrendsAdapter
    from src.enrichment.rotating_deepseek_client import RotatingDeepSeekClient
    from src.enrichment.rotating_gemini_client import RotatingGeminiClient
    from src.enrichment.serp_client import SerpApiClient
    from src.enrichment.signal_extractor import SignalExtractor
    from src.enrichment.web_session_manager import WebSessionManager

    class _NullPublisher:
        def publish(self, _event: object) -> None:
            return None

    deepseek_key_string = _resolve_deepseek_key_string()
    gemini_key_string = _resolve_gemini_key_string()

    gemini_api_client = None
    if not _use_headless_gemini():
        gemini_fallback_client = (
            RotatingGeminiClient.from_key_string(
                gemini_key_string,
                model=str(settings.gemini_text_model),
            )
            if gemini_key_string and "," in gemini_key_string
            else GeminiTextClient(
                api_key=gemini_key_string,
                model=str(settings.gemini_text_model),
            )
            if gemini_key_string
            else None
        )
        deepseek_primary_client = (
            RotatingDeepSeekClient.from_key_string(
                deepseek_key_string,
                model=str(getattr(settings, "deepseek_text_model", "auto")),
                base_url=str(getattr(settings, "deepseek_base_url", "https://api.deepseek.com")),
                flash_model=str(getattr(settings, "deepseek_flash_model", "deepseek-v4-flash")),
                pro_model=str(getattr(settings, "deepseek_pro_model", "deepseek-v4-pro")),
                timeout=float(getattr(settings, "deepseek_timeout", 70.0)),
            )
            if deepseek_key_string and "," in deepseek_key_string
            else DeepSeekTextClient(
                api_key=deepseek_key_string,
                model=str(getattr(settings, "deepseek_text_model", "auto")),
                base_url=str(getattr(settings, "deepseek_base_url", "https://api.deepseek.com")),
                flash_model=str(getattr(settings, "deepseek_flash_model", "deepseek-v4-flash")),
                pro_model=str(getattr(settings, "deepseek_pro_model", "deepseek-v4-pro")),
                timeout=float(getattr(settings, "deepseek_timeout", 70.0)),
            )
            if deepseek_key_string
            else None
        )
        gemini_api_client = (
            FallbackLLMClient(
                deepseek_primary_client,
                gemini_fallback_client,
                primary_name="deepseek",
                fallback_name="gemini",
            )
            if deepseek_primary_client is not None
            else gemini_fallback_client
        )

    grok_api_client = None
    if not _use_headless_grok():
        grok_api_client = GrokClient(
            api_key=settings.grok_api_key,
            base_url=settings.grok_base_url,
            timeout=settings.grok_timeout,
            max_retries=settings.grok_max_retries,
        )

    grok_client = grok_api_client
    if _use_headless_grok():
        grok_session = WebSessionManager(
            provider="grok",
            cookie_path=_resolve_cookie_path("grok"),
            profile_dir=_resolve_profile_dir("grok"),
            base_url="https://grok.com",
            headless=_resolve_web_client_headless(),
            stealth=True,
            conv_cleanup_every_n=_int_env("CONV_CLEANUP_EVERY_N", 20),
            conv_keep_last_n=_int_env("CONV_KEEP_LAST_N", 3),
        )
        grok_client = GrokWebClient(
            session_manager=grok_session,
            fallback_client=None,
            response_timeout_sec=_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0),
        )

    gemini_client = gemini_api_client
    if _use_headless_gemini():
        gemini_session = WebSessionManager(
            provider="gemini",
            cookie_path=_resolve_cookie_path("gemini"),
            profile_dir=_resolve_profile_dir("gemini"),
            base_url="https://gemini.google.com",
            headless=_resolve_web_client_headless(),
            stealth=True,
            conv_cleanup_every_n=_int_env("CONV_CLEANUP_EVERY_N", 20),
            conv_keep_last_n=_int_env("CONV_KEEP_LAST_N", 3),
        )
        gemini_client = GeminiWebClient(
            session_manager=gemini_session,
            fallback_client=None,
            response_timeout_sec=_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0),
        )

    serp_client = SerpApiClient(
        api_key=settings.serpapi_api_key,
        max_results=settings.serpapi_max_results,
        timeout=settings.serpapi_timeout,
    )
    pytrends_adapter = PyTrendsAdapter(
        alpha_api_key=settings.google_trends_alpha_api_key,
        alpha_bearer_token=settings.google_trends_alpha_bearer_token,
    )
    provider_circuit = build_circuit_breaker() if settings.provider_circuit_enabled else None

    data_gatherer = DataGatherer(
        serp_client=serp_client,
        grok_client=cast(GrokLike, grok_client),
        pytrends_adapter=pytrends_adapter,
        gemini_client=cast(GeminiLike | None, gemini_client),
        grok_search_max_results=settings.grok_search_max_results,
        serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
        serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
        provider_circuit=provider_circuit,
        gemini_search_timeout_sec=_resolve_gemini_search_timeout_sec(),
        gemini_search_fail_fast=_use_headless_gemini(),
        grok_fallback_fail_fast=_use_headless_grok(),
    )
    gemini_extractor = SignalExtractor(
        gemini_client=cast(GeminiLike, gemini_client),
        provider_circuit=provider_circuit,
    )
    extractor = DualSignalExtractor(
        gemini_extractor=gemini_extractor,
        grok_client=cast(GrokLike, grok_client),
        grok_search_max_results=settings.grok_search_max_results,
        grok_extract_timeout_sec=_resolve_grok_extract_timeout_sec(),
        provider_circuit=provider_circuit,
    )
    return EnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        publisher=_NullPublisher(),
        table=None,
        event_bus=None,
        signal_cache_ttl_sec=settings.signal_cache_ttl_sec,
        enrichment_backoff_ttl_sec=settings.enrichment_backoff_ttl_sec,
        provider_circuit=provider_circuit,
    )


def _build_sentiment_service():
    from src.config import settings
    from src.enrichment.deepseek_text_client import DeepSeekTextClient
    from src.enrichment.fallback_llm_client import FallbackLLMClient
    from src.enrichment.provider_breaker_instances import build_circuit_breaker
    from src.enrichment.gemini_text_client import GeminiTextClient
    from src.enrichment.gemini_web_client import GeminiWebClient
    from src.enrichment.rotating_deepseek_client import RotatingDeepSeekClient
    from src.enrichment.rotating_gemini_client import RotatingGeminiClient
    from src.enrichment.web_session_manager import WebSessionManager
    from src.sentiment.comprehend_client import ComprehendClient
    from src.sentiment.reddit_api_client import RedditAPIClient
    from src.sentiment.rss_feed_client import RSSFeedClient
    from src.sentiment.sentiment_data_gatherer import SentimentDataGatherer
    from src.sentiment.sentiment_enrichment_service import SentimentEnrichmentService
    from src.sentiment.sentiment_signal_extractor import SentimentSignalExtractor
    from src.sentiment.twitter_web_client import TwitterWebClient

    if not _sentiment_pipeline_enabled():
        return None

    deepseek_key_string = _resolve_deepseek_key_string()
    gemini_key_string = _resolve_gemini_key_string()
    if _use_headless_gemini():
        gemini_session = WebSessionManager(
            provider="gemini",
            cookie_path=_resolve_cookie_path("gemini"),
            profile_dir=_resolve_profile_dir("gemini"),
            base_url="https://gemini.google.com",
            headless=_resolve_web_client_headless(),
            stealth=True,
            conv_cleanup_every_n=_int_env("CONV_CLEANUP_EVERY_N", 20),
            conv_keep_last_n=_int_env("CONV_KEEP_LAST_N", 3),
        )
        gemini_client = GeminiWebClient(
            session_manager=gemini_session,
            fallback_client=None,
            response_timeout_sec=_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0),
        )
    else:
        gemini_fallback_client = (
            RotatingGeminiClient.from_key_string(
                gemini_key_string,
                model=str(settings.gemini_text_model),
            )
            if gemini_key_string and "," in gemini_key_string
            else GeminiTextClient(
                api_key=gemini_key_string,
                model=str(settings.gemini_text_model),
            )
            if gemini_key_string
            else None
        )
        deepseek_primary_client = (
            RotatingDeepSeekClient.from_key_string(
                deepseek_key_string,
                model=str(getattr(settings, "deepseek_text_model", "auto")),
                base_url=str(getattr(settings, "deepseek_base_url", "https://api.deepseek.com")),
                flash_model=str(getattr(settings, "deepseek_flash_model", "deepseek-v4-flash")),
                pro_model=str(getattr(settings, "deepseek_pro_model", "deepseek-v4-pro")),
                timeout=float(getattr(settings, "deepseek_timeout", 70.0)),
            )
            if deepseek_key_string and "," in deepseek_key_string
            else DeepSeekTextClient(
                api_key=deepseek_key_string,
                model=str(getattr(settings, "deepseek_text_model", "auto")),
                base_url=str(getattr(settings, "deepseek_base_url", "https://api.deepseek.com")),
                flash_model=str(getattr(settings, "deepseek_flash_model", "deepseek-v4-flash")),
                pro_model=str(getattr(settings, "deepseek_pro_model", "deepseek-v4-pro")),
                timeout=float(getattr(settings, "deepseek_timeout", 70.0)),
            )
            if deepseek_key_string
            else None
        )
        gemini_client = (
            FallbackLLMClient(
                deepseek_primary_client,
                gemini_fallback_client,
                primary_name="deepseek",
                fallback_name="gemini",
            )
            if deepseek_primary_client is not None
            else gemini_fallback_client
        )

    provider_circuit = build_circuit_breaker() if settings.provider_circuit_enabled else None
    twitter_client = None
    if _use_headless_twitter():
        twitter_session = WebSessionManager(
            provider="twitter",
            cookie_path=_resolve_cookie_path("twitter"),
            profile_dir=_resolve_profile_dir("twitter"),
            base_url="https://twitter.com",
            headless=_resolve_web_client_headless(),
            stealth=True,
            conv_cleanup_every_n=_int_env("CONV_CLEANUP_EVERY_N", 20),
            conv_keep_last_n=_int_env("CONV_KEEP_LAST_N", 3),
        )
        twitter_client = TwitterWebClient(
            session_manager=twitter_session,
            response_timeout_sec=_float_env("WEB_CLIENT_TIMEOUT_SEC", 90.0),
            provider_circuit=provider_circuit,
        )

    data_gatherer = SentimentDataGatherer(
        twitter_client=twitter_client,
        reddit_client=RedditAPIClient(provider_circuit=provider_circuit),
        rss_client=RSSFeedClient(provider_circuit=provider_circuit),
        max_texts_total=getattr(settings, "sentiment_max_texts_total", 40),
    )
    comprehend_client = ComprehendClient(
        region=str(getattr(settings, "aws_region", "us-west-2")),
        language_code=str(getattr(settings, "comprehend_language_code", "en")),
        provider_circuit=provider_circuit,
    )
    extractor = SentimentSignalExtractor(
        comprehend_client=comprehend_client,
        gemini_client=gemini_client,
    )
    return SentimentEnrichmentService(
        data_gatherer=data_gatherer,
        extractor=extractor,
        provider_circuit=provider_circuit,
        signal_cache_ttl_sec=getattr(settings, "signal_cache_ttl_sec", 300.0),
    )


def _build_dynamo_reader():
    from src.config import settings

    try:
        from src.gui.models.dynamo_reader import DynamoReader

        return DynamoReader(
            table_prefix=settings.dynamodb_table_prefix,
            region=settings.aws_region,
            polymarket_host=settings.polymarket_host,
            polymarket_api_key=settings.polymarket_api_key,
            polymarket_api_secret=settings.polymarket_api_secret,
            polymarket_api_passphrase=settings.polymarket_api_passphrase,
            polymarket_funder_address=settings.polymarket_funder_address,
            polymarket_private_key=settings.polymarket_private_key,
            polymarket_signature_type=settings.polymarket_signature_type,
            polygon_rpc_url=settings.polygon_rpc_url,
        )
    except Exception as exc:
        logger.warning("headless.dynamo_reader_unavailable", error=str(exc))
        return None


def _build_open_orders_fetcher():
    from src.config import settings

    try:
        from src.gui.models.open_orders_fetcher import OpenOrdersFetcher

        return OpenOrdersFetcher.from_runtime_settings(settings)
    except Exception as exc:
        logger.warning("headless.open_orders_fetcher_unavailable", error=str(exc))
        return None


def _resolve_polymarket_l2_auth_address(*, private_key: str, configured_funder_address: str) -> str:
    signer_address = ""
    normalized_funder = str(configured_funder_address or "").strip()
    normalized_private_key = str(private_key or "").strip()
    if normalized_private_key:
        try:
            from eth_account import Account

            signer_address = str(Account.from_key(normalized_private_key).address).strip()
        except Exception as exc:
            logger.warning("headless.polymarket_signer_address_resolve_failed", error=str(exc))
            signer_address = ""

    if (
        signer_address
        and normalized_funder
        and signer_address.lower() != normalized_funder.lower()
    ):
        logger.warning(
            "headless.polymarket_auth_address_mismatch",
            configured_funder_address=normalized_funder,
            signer_address=signer_address,
            selected_address=signer_address,
        )

    return signer_address or normalized_funder
