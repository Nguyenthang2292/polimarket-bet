graph TB

    %% ─── Entry Points ────────────────────────────────────────────────────
    subgraph ENTRY["Entry Points"]
        MS["main_sync()"]
        MA["main() [async]"]
    end

    %% ─── Env / Config helpers ────────────────────────────────────────────
    subgraph ENV["Environment & Config"]
        VE["_validate_env()"]
        FLAGS["_str_flag / _int_env / _float_env\n_normalize_int / _normalize_float"]
        UHG["_use_headless_grok()"]
        UHGem["_use_headless_gemini()"]
        RSI["_resolve_scan_interval()"]
        RWH["_resolve_web_client_headless()"]
        RPDIR["_resolve_profile_dir()"]
        RCPATH["_resolve_cookie_path()"]
        RGET["_resolve_grok_extract_timeout_sec()"]
        RGST["_resolve_gemini_search_timeout_sec()"]
    end

    %% ─── Take Profit Config ──────────────────────────────────────────────
    subgraph TP_CFG["Take-Profit Config"]
        LCC["_load_control_config_payload()\n← control_config.yaml"]
        RTPC["_resolve_take_profit_runtime_config()"]
        RFSE["_resolve_fast_scan_enabled()"]
        COERCE["_coerce_bool()"]
    end

    %% ─── Market Filter ───────────────────────────────────────────────────
    subgraph MKTFILTER["Esport Market Filter"]
        SLUGS["_HEADLESS_DISABLED_ESPORT_SLUGS\n(frozenset ~40 slugs)"]
        IEM["_is_headless_esport_market()"]
        HSOMC["_HeadlessSportsOnlyMarketClient\n.fetch_sports_markets()"]
    end

    %% ─── Service Builders ────────────────────────────────────────────────
    subgraph BUILDERS["Service Builders"]
        BES["_build_enrichment_service()"]
        BDR["_build_dynamo_reader()"]
        BOOF["_build_open_orders_fetcher()"]
    end

    %% ─── Enrichment Clients (built inside BES) ───────────────────────────
    subgraph ENRICH["EnrichmentService (built by _build_enrichment_service)"]
        direction TB
        GrokAPI["GrokClient\n[API mode]"]
        GrokWeb["GrokWebClient\n[Browser mode]"]
        GemAPI["GeminiTextClient /\nRotatingGeminiClient\n[API mode]"]
        GemWeb["GeminiWebClient\n[Browser mode]"]
        WSM["WebSessionManager\n(grok / gemini)"]
        DG["DataGatherer"]
        DSE["DualSignalExtractor"]
        SIG["SignalExtractor"]
        SERP["SerpApiClient"]
        PYT["PyTrendsAdapter"]
        PROV_CB["ProviderCircuitBreaker"]
        ES["EnrichmentService"]
    end

    %% ─── Take-Profit Execution ───────────────────────────────────────────
    subgraph EXEC["Trade Execution (Take-Profit)"]
        TR["TradesReader"]
        PAP["PositionsApiProvider"]
        CLOB["CLOBClient"]
        OB["SignedOrderBuilder"]
        MCE["MarketCloseExecutor"]
        PTPS["PositionTakeProfitService"]
    end

    %% ─── Live Trading Runtime ────────────────────────────────────────────
    subgraph RUNTIME["Live Trading Runtime"]
        LTR["LiveTradingRuntime\n.start() / .stop()"]
        PPQ["PrefilterPriorityQueue"]
        MSS["MarketSnapshotStore"]
        FS["FastScanner"]
        FSCTL["_run_fast_scan_controller() [async]"]
        CANCEL_FS["_cancel_fast_scan_task()"]
    end

    %% ─── Event Bus ───────────────────────────────────────────────────────
    subgraph BUS_GRP["Event Bus"]
        BUS["AppEventBus"]
        DBL["_drain_bus_loop() [async]"]
        LS["_log_signal()  ← LIVE_SIGNAL_EVENT"]
        LST["_log_status() ← LIVE_STATUS"]
    end

    %% ─── Telegram ────────────────────────────────────────────────────────
    subgraph TG["Telegram Integration"]
        NOT["TelegramNotifier"]
        TB["TelegramBridge\n.attach(bus)\n.run_summary_loop()"]
        TCL["TelegramCommandListener\n.run(stop_event)"]
        BLCH["_build_live_command_handlers()\n/scan_now /provider_reset\n/live_status /balance /help"]
        MSC["_maybe_set_live_bot_commands()"]
        SFA["_send_startup_failure_alert()"]
        TCID["_resolve_telegram_chat_id()"]
        TCLE["_telegram_command_listener_enabled()"]
    end

    %% ─── Auth ────────────────────────────────────────────────────────────
    AUTH["_resolve_polymarket_l2_auth_address()\n(signer vs funder mismatch check)"]
    ISIG["_install_signal_handlers()"]

    %% ══════════════════ EDGES ═══════════════════════════════════════

    MS -->|"load_env / configure_logging"| MA
    MS --> NOT
    MS --> VE
    VE --> FLAGS
    VE --> UHG
    VE --> UHGem

    MA --> BUS_GRP
    MA --> BUILDERS
    MA --> MKTFILTER
    MA --> EXEC
    MA --> RUNTIME
    MA --> TG
    MA --> TP_CFG
    MA --> ISIG
    MA --> AUTH

    %% Config flow into builders
    UHG --> BES
    UHGem --> BES
    RWH --> WSM
    RPDIR --> WSM
    RCPATH --> WSM
    RGET --> DSE
    RGST --> DG

    %% Enrichment internal wiring
    BES --> GrokAPI
    BES --> GrokWeb
    BES --> GemAPI
    BES --> GemWeb
    GrokWeb --> WSM
    GemWeb --> WSM
    DG --> SERP
    DG --> PYT
    DG --> GrokAPI
    DG --> GemAPI
    DSE --> SIG
    ES --> DG
    ES --> DSE
    ES --> PROV_CB

    %% Builders → Runtime
    BES --> ES
    ES --> LTR
    BDR --> LTR
    BOOF --> TR
    TR --> PTPS
    HSOMC --> LTR

    %% TP Execution chain
    RTPC --> PTPS
    RTPC --> MCE
    LCC --> RTPC
    COERCE --> RTPC
    PTPS --> MCE
    MCE --> CLOB
    MCE --> OB
    PTPS --> PAP

    %% Runtime
    LTR --> PPQ
    LTR --> FS
    FS --> MSS
    FS --> PPQ
    FSCTL --> FS
    FSCTL --> CANCEL_FS
    RFSE --> FSCTL
    LCC --> RFSE

    %% Event Bus
    BUS --> DBL
    BUS --> LS
    BUS --> LST
    BUS --> TB

    %% Telegram wiring
    BLCH --> TCL
    MSC --> NOT
    TB --> NOT
    TCL --> NOT
    TCID --> TCL
    TCLE --> TCL
    SFA --> NOT
    LTR --> BLCH