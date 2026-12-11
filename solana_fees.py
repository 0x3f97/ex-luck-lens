"""Read a pool's real LP fee rate straight from its Solana account.

Only pool programs whose account layout we decode and check are supported. For any
other program the fee is reported as unknown and the report shows turnover only, so
no APR in the report rests on a guessed fee.

Supported:
  Orca Whirlpools  whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc
      Whirlpool: fee_rate u16 @45 (hundredths of a bp), protocol_fee_rate u16 @47 (bp of fee)
  Raydium CLMM     CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK
      PoolState: amm_config pubkey @9
      AmmConfig: protocol_fee_rate u32 @43, trade_fee_rate u32 @47, fund_fee_rate u32 @53
      (all in millionths)
"""
from __future__ import annotations

import base64
import json
import struct
import urllib.request
from dataclasses import dataclass
from typing import Optional

ORCA_WHIRLPOOL = "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc"
RAYDIUM_CLMM = "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK"
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


@dataclass(frozen=True)
class PoolFee:
    program: str
    swap_fee_rate: float   # what the trader pays
    lp_fee_rate: float     # what reaches LPs after protocol / fund cuts
    source: str            # human-readable provenance


def b58encode(raw: bytes) -> str:
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


class SolanaRpc:
    def __init__(self, url: str, timeout: float = 20.0):
        self.url = url
        self.timeout = timeout

    def account(self, pubkey: str, length: int = 96) -> tuple:
        body = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "getAccountInfo",
            "params": [pubkey, {"encoding": "base64",
                                "dataSlice": {"offset": 0, "length": length}}],
        }).encode()
        req = urllib.request.Request(self.url, data=body,
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            value = json.load(resp)["result"]["value"]
        if value is None:
            raise LookupError(f"account not found: {pubkey}")
        return value["owner"], base64.b64decode(value["data"][0])


def decode_whirlpool(data: bytes) -> tuple:
    fee_rate, protocol_bp = struct.unpack_from("<HH", data, 45)
    swap = fee_rate / 1_000_000
    return swap, swap * (1 - protocol_bp / 10_000)


def decode_raydium_amm_config(data: bytes) -> tuple:
    protocol, trade = struct.unpack_from("<II", data, 43)
    (fund,) = struct.unpack_from("<I", data, 53)
    swap = trade / 1_000_000
    return swap, swap * (1 - (protocol + fund) / 1_000_000)


def pool_fee(rpc: SolanaRpc, pool_address: str) -> Optional[PoolFee]:
    owner, data = rpc.account(pool_address)
    if owner == ORCA_WHIRLPOOL:
        swap, lp = decode_whirlpool(data)
        return PoolFee(owner, swap, lp, "Orca Whirlpool account")
    if owner == RAYDIUM_CLMM:
        cfg = b58encode(data[9:41])
        cfg_owner, cfg_data = rpc.account(cfg)
        if cfg_owner != RAYDIUM_CLMM:
            return None
        swap, lp = decode_raydium_amm_config(cfg_data)
        return PoolFee(owner, swap, lp, f"Raydium CLMM AmmConfig {cfg[:4]}…")
    return None
