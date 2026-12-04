import re

from eth_account import Account

# EVM address checksum validation helper
_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
_SOL_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def generate_evm_wallet() -> tuple[str, str]:
    """Return (address, private_key_hex_with_0x)."""
    Account.enable_unaudited_hdwallet_features()
    acct = Account.create()
    return acct.address, acct.key.hex()


def generate_solana_wallet() -> tuple[str, str]:
    """Return (pubkey_base58, secret_base58) for Gateway solana wallet/add."""
    from solders.keypair import Keypair
    import base58

    kp = Keypair()
    address = str(kp.pubkey())
    secret = base58.b58encode(bytes(kp)).decode("ascii")
    return address, secret


def is_evm_address(addr: str) -> bool:
    return bool(addr and _ADDR_RE.match(addr.strip()))


def is_solana_address(addr: str) -> bool:
    return bool(addr and _SOL_RE.match(addr.strip()))


def normalize_address(addr: str) -> str:
    a = addr.strip()
    if not _ADDR_RE.match(a):
        raise ValueError("invalid EVM address")
    try:
        return Account.to_checksum_address(a)
    except Exception:
        return a
