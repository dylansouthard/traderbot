import json
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Settings:
    alpaca_key: str
    alpaca_secret: str
    data_source: str
    max_series_points: int
    price_series_file: str
    symbol: str
    timeframe: str
    lookback_bars: int
    dry_run: bool

    fast_ma_bars: int
    slow_ma_bars: int
    max_data_age_hours:int

    target_invested_pct: float
    max_trades_per_day: int
    min_minutes_between_trades: int

    log_dir: str
    state_file: str
    agents: dict
    research_enabled: bool = False
    research_symbols: tuple[str, ...] = ()
    research_lookback_bars: int = 0
    research_context_points: int = 80
    research_context_mode: str = "dynamic"
    research_context_min_points: int = 60
    research_context_max_points: int = 150
    research_remote_endpoint: str = ""
    research_remote_timeout_seconds: int = 5
    research_data_dir: str = "data/research"
    research_log_dir: str = "logs/research"
    research_state_file: str = "data/research/state.json"
    research_legacy_series_file: str = "research_series.json"


def load_settings(config_path: str = "config.json") -> Settings:
    with open(config_path, "r") as f:
        cfg = json.load(f)

    key = os.getenv("ALPACA_PAPER_KEY")
    secret = os.getenv("ALPACA_PAPER_SECRET")

    if not key or not secret:
        raise ValueError("Missing ALPACA_PAPER_KEY / ALPACA_PAPER_SECRET in .env")

    agents_cfg = cfg.get("agents", {})

    # New expected structure:
    # "agents": {
    #   "pipeline": ["pilot"],
    #   "pilot": {"provider":"ollama", "model_key":"pilot", ...},
    #   "providers": {"ollama": {"base_url":"...", "models": {"pilot":"qwen..."}}}
    # }

    pipeline = agents_cfg.get("pipeline", [])
    if not isinstance(pipeline, list):
        raise ValueError("agents.pipeline must be a list of agent names")

    providers_cfg = agents_cfg.get("providers", {})
    if providers_cfg is None:
        providers_cfg = {}

    def resolve_agent_config(name: str, raw_cfg: dict) -> dict:
        # Copy so we don't mutate the original config dict.
        resolved = dict(raw_cfg)

        provider = str(resolved.get("provider", "")).strip()
        if not provider:
            raise ValueError(f"Agent '{name}' is missing 'provider'")

        prov = providers_cfg.get(provider, {}) if isinstance(providers_cfg, dict) else {}
        if isinstance(prov, dict):
            # Attach provider profile for downstream LLM plumbing (handlers read base_url, etc.)
            resolved["provider_profile"] = prov

        # Backward compatibility: if a concrete model is already provided, keep it.
        if "model" in resolved:
            return resolved

        # New shape: resolve model via providers.<provider>.models using model_key
        model_key = resolved.get("model_key")
        models = prov.get("models", {}) if isinstance(prov, dict) else {}

        if model_key is None:
            raise ValueError(f"Agent '{name}' is missing 'model_key' and 'model'")
        if model_key not in models:
            raise ValueError(
                f"Agent '{name}' model_key '{model_key}' not found in agents.providers.{provider}.models"
            )

        resolved["model"] = models[model_key]
        return resolved

    agent_configs: dict = {}
    for name in pipeline:
        if name not in agents_cfg:
            raise ValueError(f"Agent '{name}' listed in pipeline but no config found")

        raw_agent_cfg = agents_cfg[name]
        if not isinstance(raw_agent_cfg, dict):
            raise ValueError(f"Agent '{name}' config must be an object")

        agent_configs[name] = resolve_agent_config(name, raw_agent_cfg)

    agents = {
        "pipeline": pipeline,
        "configs": agent_configs
    }

    research_cfg = cfg.get("research", {}) or {}
    raw_research_symbols = research_cfg.get("symbols", [])
    if raw_research_symbols is None:
        raw_research_symbols = []
    if not isinstance(raw_research_symbols, list):
        raise ValueError("research.symbols must be a list")
    research_symbols = tuple(
        str(s).strip().upper()
        for s in raw_research_symbols
        if str(s).strip()
    )

    remote_endpoint_env = str(os.getenv("RESEARCH_REMOTE_ENDPOINT", "")).strip()
    remote_timeout_env = str(os.getenv("RESEARCH_REMOTE_TIMEOUT_SECONDS", "")).strip()
    if remote_timeout_env:
        try:
            remote_timeout_seconds = int(remote_timeout_env)
        except Exception as e:
            raise ValueError(f"Invalid RESEARCH_REMOTE_TIMEOUT_SECONDS: {e}")
    else:
        remote_timeout_seconds = int(research_cfg.get("remote_timeout_seconds", 5))

    return Settings(
        alpaca_key=key,
        alpaca_secret=secret,
        symbol=cfg["trading"]["symbol"],
        timeframe=cfg["data"]["timeframe"],
        lookback_bars=int(cfg["data"]["lookback_bars"]),
        dry_run=cfg["trading"]["dry_run"],
        data_source=str(cfg["data"].get("source", "local_series_from_latest_trade")),
        max_series_points=int(cfg["data"].get("max_series_points", 600)),
        price_series_file=cfg["logging"]["price_series_file"],
        fast_ma_bars=int(cfg["strategy"]["fast_ma_bars"]),
        slow_ma_bars=int(cfg["strategy"]["slow_ma_bars"]),
        max_data_age_hours=int(cfg["data"]["max_data_age_hours"]),

        target_invested_pct=float(cfg["risk"]["target_invested_pct"]),
        max_trades_per_day=int(cfg["risk"]["max_trades_per_day"]),
        min_minutes_between_trades=int(cfg["risk"]["min_minutes_between_trades"]),

        log_dir=cfg["logging"]["log_dir"],
        state_file=cfg["logging"]["state_file"],
        agents=agents,
        research_enabled=bool(research_cfg.get("enabled", False)),
        research_symbols=research_symbols,
        research_lookback_bars=int(research_cfg.get("lookback_bars", cfg["data"]["lookback_bars"])),
        research_context_points=int(research_cfg.get("context_points", 80)),
        research_context_mode=str(research_cfg.get("context_mode", "dynamic")).strip().lower(),
        research_context_min_points=int(research_cfg.get("context_min_points", 60)),
        research_context_max_points=int(research_cfg.get("context_max_points", 150)),
        research_remote_endpoint=remote_endpoint_env,
        research_remote_timeout_seconds=remote_timeout_seconds,
        research_data_dir=str(research_cfg.get("data_dir", "data/research")),
        research_log_dir=str(research_cfg.get("log_dir", "logs/research")),
        research_state_file=str(research_cfg.get("state_file", "data/research/state.json")),
        research_legacy_series_file=str(research_cfg.get("series_file", "research_series.json"))
    )
