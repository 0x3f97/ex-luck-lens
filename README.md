# Ex-Luck Lens

**Is a Solana pool's yield real, or three lucky days?**

Pool dashboards annualise one day of fees. Ex-Luck Lens recomputes each Solana pool's
fee APR over 30 complete days with its 3 busiest days removed, using the LP fee read
straight from the pool's own Solana account. It also flags the pools that sit at the
top of the volume charts with almost no liquidity behind them.

Entry for the CoinGecko × Superteam **Long Tail** hackathon, *Analytics, Data & Media* track.

**Demo video (2:07):** https://0x3f97.github.io/ex-luck-lens/demo/ (direct file: https://0x3f97.github.io/ex-luck-lens/demo/ex-luck-lens-demo.mp4)

**Live sample report:** https://0x3f97.github.io/ex-luck-lens/sample/ (the saved run in `sample/`).

![Ex-Luck table](docs/screenshot-table.png)
![Screened-out pools](docs/screenshot-screened.png)

## What it found (sample run, 2026-12-11 12:59 UTC, `sample/`)

- Across the 9 liquid pools that passed the screen, the 3 busiest days out of 30
  carried a median **27%** of all volume (an even split would be 10%).
- Luck runs both ways. On this day the big pools had a quiet 24h, so their one-day
  headline APR *understated* the 30-day yield: SOL / USDC (Orca) showed 57.0% headline
  against a 77.2% Ex-Luck APR (median headline ÷ Ex-Luck across the 5 pools whose fee
  we read onchain: **0.7×**).
- The smaller pools went the other way: cbBTC / WBTC (Orca) showed **38.7%** headline
  but **13.4%** Ex-Luck (**2.9×**), and WBTC / SOL (Orca) 98.7% vs 55.3% (1.8×).
- **30 of the top 40** Solana pools by 24h volume had under $250k of reserve:
  $498M of volume on $777k of liquidity. TENEO / SOL reported $40.5M of 24h volume
  on a $0.29 reserve.

## Run it

Python 3.9+, standard library only.

```bash
cp .env.example .env        # optional: add a CoinGecko key
set -a; . ./.env; set +a    # or export the variables yourself
python3 exluck_lens.py      # scans the top 40 pools, ~2 min keyless, seconds with a key
open out/index.html
```

Options: `--pools ADDR ...` for specific pools, `--days 30`, `--top-k 3`,
`--min-reserve 250000`, `--pages 2`, `--offline sample/report.json` to re-render a
saved run with no network calls.

Tests: `python3 -m pytest test_exluck_core.py` (math and account decoders).

## How CoinGecko API is used

CoinGecko data drives every number in the report:

| Endpoint | Used for |
|---|---|
| `GET /onchain/networks/solana/pools?sort=h24_volume_usd_desc` | the pool universe, 24h volume, current reserve, DEX |
| `GET /onchain/networks/solana/pools/{address}` | the same fields for pools passed with `--pools` |
| `GET /onchain/networks/solana/pools/{address}/ohlcv/day` | 30 complete days of USD volume and price, for the Ex-Luck APR, top-3 share and price move / impermanent loss |

The client uses `pro-api.coingecko.com` with `COINGECKO_PRO_API_KEY` (hackathon
Analyst key), `api.coingecko.com` with `COINGECKO_DEMO_API_KEY`, or CoinGecko's
keyless GeckoTerminal API (same schema) when no key is set. Every page that shows the
data carries "Powered by CoinGecko API" with a link, above the table and in the footer,
following the CoinGecko attribution guide.

## How Solana is used

The LP fee is not guessed. For each pool the tool calls `getAccountInfo` on Solana
mainnet, checks the owning program and decodes the fee from the account:

- **Orca Whirlpools** (`whirLbMi…`): `fee_rate` and `protocol_fee_rate` from the
  Whirlpool account.
- **Raydium CLMM** (`CAMMCzo5…`): the pool's `amm_config` key, then `trade_fee_rate`,
  `protocol_fee_rate` and `fund_fee_rate` from that AmmConfig account.

LP fee = swap fee minus the protocol and fund cuts. Pools on other programs show
turnover only, so no APR in the report rests on an assumed fee.

## Method and limits

- Ex-Luck APR = mean daily LP fees without the top 3 volume days ÷ reserve × 365.
  Headline APR = 24h volume × LP fee ÷ reserve × 365.
- The current, still-open UTC day is dropped; only complete days count.
- CoinGecko gives today's reserve, not reserve history, so today's reserve is the
  denominator for every day. A pool whose TVL grew recently will show a lower APR
  than LPs earned earlier in the window.
- Impermanent loss shown is for a full-range 50/50 position, a lower bound for
  concentrated ranges.

## What was built from 1 Dec

Everything in this directory was written in December 2026 for this hackathon. The
Ex-Luck idea (report results with the luckiest days removed) comes from how our team
reports its own strategy performance; none of that internal code is included here.

## Files

- `exluck_lens.py`: CoinGecko client, pipeline and HTML report
- `exluck_core.py`: Ex-Luck math (pure functions)
- `solana_fees.py`: Solana RPC client and Orca / Raydium fee decoders
- `test_exluck_core.py`: tests
- `sample/`: a saved run (`report.json` with every input, `index.html`)

Powered by [CoinGecko API](https://www.coingecko.com/en/api). Not investment advice.

License: MIT
