"""Central configuration, loaded from environment (see .env.example).

In production these values would be sourced from AWS Secrets Manager / SSM
Parameter Store; the env-based loader here is the documented local seam.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ARBBOT_", env_file=".env", extra="ignore")

    # Data source
    data_source: Literal["live", "mock"] = "mock"

    # Storage
    pg_dsn: str = "postgresql://arbbot:arbbot@localhost:5432/arbbot"
    redis_url: str = "redis://localhost:6379/0"

    # Bus
    bus_backend: Literal["redis", "kafka"] = "redis"
    bus_market_stream: str = "arbbot.markets"
    bus_opp_stream: str = "arbbot.opportunities"

    # Exchange endpoints
    kalshi_base: str = "https://api.elections.kalshi.com/trade-api/v2"
    poly_gamma_base: str = "https://gamma-api.polymarket.com"
    poly_clob_base: str = "https://clob.polymarket.com"

    # Ingestion
    ingest_interval_secs: int = 30
    max_markets: int = 200
    kalshi_rps: float = 8.0
    poly_rps: float = 8.0

    # Embeddings / FAISS
    embed_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embed_dim: int = 384
    faiss_path: str = "/data/faiss/markets.index"
    ann_topk: int = 10

    # Matching / validation
    min_similarity: float = 0.55
    min_confidence: float = 0.80

    # Arbitrage thresholds
    min_net_edge: float = 0.01
    target_size: float = 100.0
    kalshi_fee: float = 0.0
    poly_fee: float = 0.0

    # Risk limits
    max_position_size: float = 500.0
    max_daily_loss: float = 250.0
    max_market_exposure: float = 1000.0
    max_exchange_exposure: float = 5000.0
    kill_switch_key: str = "arbbot:kill_switch"

    # API / observability
    api_port: int = 8000
    log_level: str = "INFO"
    strategy: str = "cross_exchange_binary"


@lru_cache
def get_settings() -> Settings:
    return Settings()
