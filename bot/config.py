import os
from typing import List, Optional
from pydantic import BaseModel, Field


class Settings(BaseModel):
    telegram_bot_token: str = Field(..., alias="TELEGRAM_BOT_TOKEN")
    base_rpc_url: str = Field(..., alias="BASE_RPC_URL")
    wallet_private_key: str = Field(..., alias="WALLET_PRIVATE_KEY")
    wallet_address: Optional[str] = Field(None, alias="WALLET_ADDRESS")
    allowed_user_ids: List[int] = Field(default_factory=list, alias="ALLOWED_USER_IDS")
    slippage_bps: int = Field(default=100, alias="SLIPPAGE_BPS")  # 100 = 1%
    request_timeout_seconds: int = Field(default=20, alias="REQUEST_TIMEOUT_SECONDS")

    class Config:
        populate_by_name = True


def load_settings() -> Settings:
    # Parse ALLOWED_USER_IDS from comma-separated env
    raw_allowed = os.getenv("ALLOWED_USER_IDS", "").strip()
    allowed_ids: List[int] = []
    if raw_allowed:
        for item in raw_allowed.split(","):
            item = item.strip()
            if item:
                try:
                    allowed_ids.append(int(item))
                except ValueError:
                    continue

    data = {
        "TELEGRAM_BOT_TOKEN": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "BASE_RPC_URL": os.getenv("BASE_RPC_URL", ""),
        "WALLET_PRIVATE_KEY": os.getenv("WALLET_PRIVATE_KEY", ""),
        "WALLET_ADDRESS": os.getenv("WALLET_ADDRESS"),
        "ALLOWED_USER_IDS": allowed_ids,
        "SLIPPAGE_BPS": int(os.getenv("SLIPPAGE_BPS", "100")),
        "REQUEST_TIMEOUT_SECONDS": int(os.getenv("REQUEST_TIMEOUT_SECONDS", "20")),
    }
    return Settings(**data)