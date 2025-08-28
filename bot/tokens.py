from typing import Optional
from web3 import Web3

# Native ETH pseudo-address commonly used by aggregators
NATIVE_ETH = "ETH"


def is_address(s: str) -> bool:
    try:
        return Web3.is_address(s)
    except Exception:
        return False


def to_checksum(address: str) -> str:
    return Web3.to_checksum_address(address)