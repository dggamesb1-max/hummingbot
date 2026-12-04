"""Trading venue catalog (DEX via Gateway + CEX via user API)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Venue:
    id: str
    label: str
    chain_network: str
    connector: str
    gateway_chain: str  # ethereum | solana | "" for cex
    wallet_kind: str  # evm | solana | cex
    chain_tag: str  # bsc | ethereum | base | solana | binance
    native_symbol: str
    default_base: str
    default_quote: str
    explorer_tx: str
    deposit_hint: str
    venue_kind: str = "dex"  # dex | cex
    enabled: bool = True

    @property
    def is_cex(self) -> bool:
        return self.venue_kind == "cex"

    @property
    def is_dex(self) -> bool:
        return self.venue_kind == "dex"


DEFAULT_VENUE_ID = "bsc_pancake"

_VENUES: dict[str, Venue] = {
    "bsc_pancake": Venue(
        id="bsc_pancake",
        label="BSC · PancakeSwap",
        chain_network="ethereum-bsc",
        connector="pancakeswap",
        gateway_chain="ethereum",
        wallet_kind="evm",
        chain_tag="bsc",
        native_symbol="BNB",
        default_base="WBNB",
        default_quote="USDT",
        explorer_tx="https://bscscan.com/tx/",
        deposit_hint="请充 BSC 网络 BNB / USDT（BEP20）",
        enabled=True,
    ),
    "eth_uniswap": Venue(
        id="eth_uniswap",
        label="ETH · Uniswap",
        chain_network="ethereum-mainnet",
        connector="uniswap",
        gateway_chain="ethereum",
        wallet_kind="evm",
        chain_tag="ethereum",
        native_symbol="ETH",
        default_base="WETH",
        default_quote="USDT",
        explorer_tx="https://etherscan.io/tx/",
        deposit_hint="请充 Ethereum 主网 ETH / USDT（ERC20）；EVM 地址与 BSC/Base 相同，切勿混链",
        enabled=True,
    ),
    "base_uniswap": Venue(
        id="base_uniswap",
        label="Base · Uniswap",
        chain_network="ethereum-base",
        connector="uniswap",
        gateway_chain="ethereum",
        wallet_kind="evm",
        chain_tag="base",
        native_symbol="ETH",
        default_base="WETH",
        default_quote="USDC",
        explorer_tx="https://basescan.org/tx/",
        deposit_hint="请充 Base 网络 ETH / USDC；EVM 地址与 BSC/ETH 相同，切勿混链",
        enabled=True,
    ),
    "sol_jupiter": Venue(
        id="sol_jupiter",
        label="Solana · Jupiter",
        chain_network="solana-mainnet-beta",
        connector="jupiter",
        gateway_chain="solana",
        wallet_kind="solana",
        chain_tag="solana",
        native_symbol="SOL",
        default_base="SOL",
        default_quote="USDC",
        explorer_tx="https://solscan.io/tx/",
        deposit_hint="请充 Solana 主网 SOL / USDC（独立 Sol 地址，与 EVM 不同）",
        enabled=True,
    ),
    "binance_spot": Venue(
        id="binance_spot",
        label="Binance · 现货",
        chain_network="",
        connector="binance",
        gateway_chain="",
        wallet_kind="cex",
        chain_tag="binance",
        native_symbol="BNB",
        default_base="BTC",
        default_quote="USDT",
        explorer_tx="https://www.binance.com/en/my/wallet/account/main",
        deposit_hint="资金在您的 Binance 账户。绑定 API 后可在本页交易/网格/提现到白名单。",
        venue_kind="cex",
        enabled=True,
    ),
}


def get_venue(venue_id: str | None) -> Venue:
    vid = (venue_id or DEFAULT_VENUE_ID).strip()
    v = _VENUES.get(vid)
    if v and v.enabled:
        return v
    if v and not v.enabled:
        return _VENUES[DEFAULT_VENUE_ID]
    return _VENUES[DEFAULT_VENUE_ID]


def require_venue(venue_id: str) -> Venue:
    vid = (venue_id or "").strip()
    v = _VENUES.get(vid)
    if not v:
        raise ValueError(f"未知交易场所：{venue_id}")
    if not v.enabled:
        raise ValueError(f"交易场所暂未开放：{v.label}")
    return v


def list_enabled_venues() -> list[Venue]:
    return [v for v in _VENUES.values() if v.enabled]


def list_venues_by_kind(kind: str) -> list[Venue]:
    k = (kind or "").strip().lower()
    if k not in ("dex", "cex"):
        return []
    return [v for v in list_enabled_venues() if v.venue_kind == k]


def default_venue_for_kind(kind: str) -> Venue:
    k = (kind or "").strip().lower()
    if k == "cex":
        for v in list_venues_by_kind("cex"):
            return v
        raise ValueError("暂无可用的交易所 CEX 场所")
    for v in list_venues_by_kind("dex"):
        if v.id == DEFAULT_VENUE_ID:
            return v
    dex = list_venues_by_kind("dex")
    if dex:
        return dex[0]
    raise ValueError("暂无可用的链上 DEX 场所")


def list_all_venues() -> list[Venue]:
    return list(_VENUES.values())


def venue_gateway_kwargs(venue: Venue) -> dict:
    return {
        "chain_network": venue.chain_network,
        "connector": venue.connector,
    }


def binance_symbol(base: str, quote: str) -> str:
    b = (base or "").strip().upper().replace("WBNB", "BNB").replace("WETH", "ETH")
    q = (quote or "").strip().upper()
    return f"{b}{q}"
