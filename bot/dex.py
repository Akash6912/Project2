import time
import requests
from dataclasses import dataclass
from typing import Dict, Optional
from web3 import Web3
from eth_account.signers.local import LocalAccount
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type


ZERO_EX_BASE_URL = "https://base.api.0x.org"
SWAP_QUOTE_PATH = "/swap/v1/quote"
TOKENS_PATH = "/swap/v1/tokens"

# Base mainnet chain id
BASE_CHAIN_ID = 8453


@dataclass
class SwapQuote:
    to: str
    data: str
    value: int
    gas: Optional[int]
    gas_price: Optional[int]
    buy_amount: int
    sell_amount: int
    allowance_target: Optional[str]
    estimated_price_impact: Optional[float]


class DexClient:
    def __init__(self, web3: Web3, signer: LocalAccount, request_timeout_seconds: int = 20):
        self.web3 = web3
        self.signer = signer
        self.taker_address = Web3.to_checksum_address(signer.address)
        self.session = requests.Session()
        self.timeout = request_timeout_seconds

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=0.5, min=0.5, max=4), reraise=True,
           retry=retry_if_exception_type((requests.RequestException,)) )
    def get_quote(self, sell_token: str, buy_token: str, sell_amount_wei: int, slippage_bps: int) -> SwapQuote:
        params = {
            "sellToken": sell_token,
            "buyToken": buy_token,
            "sellAmount": str(sell_amount_wei),
            "takerAddress": self.taker_address,
            "slippagePercentage": str(slippage_bps / 10000),
        }
        url = ZERO_EX_BASE_URL + SWAP_QUOTE_PATH
        resp = self.session.get(url, params=params, timeout=self.timeout)
        if resp.status_code != 200:
            raise requests.RequestException(f"0x quote error {resp.status_code}: {resp.text}")
        q = resp.json()
        return SwapQuote(
            to=q["to"],
            data=q["data"],
            value=int(q.get("value", "0")),
            gas=int(q.get("gas", 0)) if q.get("gas") else None,
            gas_price=int(q.get("gasPrice", 0)) if q.get("gasPrice") else None,
            buy_amount=int(q["buyAmount"]),
            sell_amount=int(q["sellAmount"]),
            allowance_target=q.get("allowanceTarget"),
            estimated_price_impact=float(q.get("estimatedPriceImpact", 0)) if q.get("estimatedPriceImpact") is not None else None,
        )

    def submit_swap(self, quote: SwapQuote) -> str:
        nonce = self.web3.eth.get_transaction_count(self.taker_address)
        tx: Dict = {
            "to": Web3.to_checksum_address(quote.to),
            "data": quote.data,
            "value": quote.value,
            "nonce": nonce,
            "chainId": BASE_CHAIN_ID,
            "gas": quote.gas or 500000,
        }
        # Use node suggested gas price if not provided
        if quote.gas_price:
            tx["gasPrice"] = quote.gas_price
        else:
            tx["gasPrice"] = self.web3.eth.gas_price

        signed = self.signer.sign_transaction(tx)
        tx_hash = self.web3.eth.send_raw_transaction(signed.rawTransaction)
        return tx_hash.hex()


class TokenResolver:
    def __init__(self, request_timeout_seconds: int = 20):
        self.session = requests.Session()
        self.timeout = request_timeout_seconds
        self._cache: Dict[str, Dict] = {}
        self._loaded_at: float = 0

    def _ensure_loaded(self):
        now = time.time()
        if self._cache and (now - self._loaded_at) < 300:
            return
        url = ZERO_EX_BASE_URL + TOKENS_PATH
        resp = self.session.get(url, timeout=self.timeout)
        if resp.status_code != 200:
            raise requests.RequestException(f"0x tokens error {resp.status_code}: {resp.text}")
        records = resp.json().get("records", [])
        cache: Dict[str, Dict] = {}
        for r in records:
            address = Web3.to_checksum_address(r["address"]) if Web3.is_address(r["address"]) else r["address"]
            r_std = {"symbol": r.get("symbol"), "address": address, "decimals": r.get("decimals", 18), "name": r.get("name")}
            if r_std["symbol"]:
                cache[r_std["symbol"].lower()] = r_std
            cache[address.lower()] = r_std
        self._cache = cache
        self._loaded_at = now

    def resolve(self, symbol_or_address: str) -> Optional[Dict]:
        self._ensure_loaded()
        key = symbol_or_address.strip().lower()
        if key in ("eth", "weth"):
            # Special handling; 0x accepts ETH pseudo address or WETH address
            return {"symbol": key.upper(), "address": "ETH", "decimals": 18, "name": "Ether"}
        if Web3.is_address(key):
            key = Web3.to_checksum_address(key).lower()
        return self._cache.get(key)