#!/usr/bin/env python3
"""Ex-Luck Lens: is a Solana pool's yield real, or three lucky days?

Pulls the most-traded Solana pools and 30 days of daily OHLCV from the CoinGecko
onchain API, reads each pool's real LP fee from its Solana account, and writes a
static HTML report plus a JSON file with every input and output.

Usage:
  python3 exluck_lens.py                      # top pools by 24h volume
  python3 exluck_lens.py --pools ADDR ADDR    # specific Solana pool addresses
  python3 exluck_lens.py --offline data.json  # re-render from a saved run

Environment (see .env.example):
  COINGECKO_PRO_API_KEY   Analyst / Lite / Pro key -> pro-api.coingecko.com
  COINGECKO_DEMO_API_KEY  free Demo key            -> api.coingecko.com
  (neither)               CoinGecko's keyless GeckoTerminal API, slower rate limit
  SOLANA_RPC_URL          default https://api.mainnet-beta.solana.com
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from exluck_core import DailyBar, complete_days, ex_luck
from solana_fees import SolanaRpc, pool_fee

HERE = Path(__file__).resolve().parent
USER_AGENT = "exluck-lens/0.1 (+longtail-hackathon)"


class CoinGecko:
    """Thin client for the CoinGecko onchain endpoints this tool uses."""

    def __init__(self):
        pro = os.environ.get("COINGECKO_PRO_API_KEY", "").strip()
        demo = os.environ.get("COINGECKO_DEMO_API_KEY", "").strip()
        if pro:
            self.base, self.headers, self.tier, self.pause = (
                "https://pro-api.coingecko.com/api/v3/onchain", {"x-cg-pro-api-key": pro}, "pro", 0.15)
        elif demo:
            self.base, self.headers, self.tier, self.pause = (
                "https://api.coingecko.com/api/v3/onchain", {"x-cg-demo-api-key": demo}, "demo", 2.1)
        else:
            self.base, self.headers, self.tier, self.pause = (
                "https://api.geckoterminal.com/api/v2", {}, "keyless", 2.2)

    def get(self, path: str, **params) -> dict:
        url = f"{self.base}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"accept": "application/json", "user-agent": USER_AGENT, **self.headers}
        for attempt in range(4):
            time.sleep(self.pause)
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 3:
                    time.sleep(15 * (attempt + 1))
                    continue
                raise
        raise RuntimeError("unreachable")

    def top_pools(self, pages: int) -> list:
        out = []
        for page in range(1, pages + 1):
            out += self.get("/networks/solana/pools", page=page, sort="h24_volume_usd_desc")["data"]
        return out

    def pool(self, address: str) -> dict:
        return self.get(f"/networks/solana/pools/{address}")["data"]

    def daily_bars(self, address: str, days: int) -> list:
        data = self.get(f"/networks/solana/pools/{address}/ohlcv/day", limit=days + 1, currency="usd")
        rows = data["data"]["attributes"]["ohlcv_list"]
        return [DailyBar(int(r[0]), float(r[1]), float(r[4]), float(r[5])) for r in rows]


def pool_summary(p: dict) -> dict:
    a = p["attributes"]
    return {
        "address": a["address"],
        "name": a["name"],
        "dex": p["relationships"]["dex"]["data"]["id"],
        "reserve_usd": float(a.get("reserve_in_usd") or 0),
        "volume_24h_usd": float((a.get("volume_usd") or {}).get("h24") or 0),
        "pool_created_at": a.get("pool_created_at"),
    }


def run(args) -> dict:
    cg = CoinGecko()
    rpc = SolanaRpc(os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"))
    now = int(time.time())
    print(f"CoinGecko tier: {cg.tier}", file=sys.stderr)

    if args.pools:
        raw = [cg.pool(a) for a in args.pools]
    else:
        raw = cg.top_pools(args.pages)
    candidates = [pool_summary(p) for p in raw]

    screened, rows = [], []
    for c in candidates:
        turnover = c["volume_24h_usd"] / c["reserve_usd"] if c["reserve_usd"] > 0 else float("inf")
        if not args.pools and c["reserve_usd"] < args.min_reserve:
            screened.append({**c, "reason": f"reserve < ${args.min_reserve:,.0f}", "turnover_24h": turnover})
            continue
        try:
            fee = pool_fee(rpc, c["address"])
        except Exception as e:  # RPC hiccup: keep the pool, mark the fee unknown
            print(f"fee lookup failed for {c['address']}: {e}", file=sys.stderr)
            fee = None
        bars = complete_days(cg.daily_bars(c["address"], args.days), now)[-args.days:]
        if len(bars) < args.days:
            screened.append({**c, "reason": f"only {len(bars)} complete days of history",
                             "turnover_24h": turnover})
            continue
        res = ex_luck(bars, c["reserve_usd"], c["volume_24h_usd"],
                      fee.lp_fee_rate if fee else None, args.top_k)
        rows.append({
            **c,
            "fee": None if fee is None else {
                "swap_fee_rate": fee.swap_fee_rate, "lp_fee_rate": fee.lp_fee_rate, "source": fee.source},
            "result": res.to_dict(),
            "bars": [b.__dict__ for b in bars],
        })
        print(f"  {c['name']:<24} {c['dex']:<14} luck_share={res.luck_share:.0%}", file=sys.stderr)

    return {
        "generated_at": dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(timespec="seconds"),
        "coingecko_tier": cg.tier,
        "params": {"days": args.days, "top_k": args.top_k, "min_reserve": args.min_reserve},
        "pools": rows,
        "screened_out": screened,
    }


# ---------- rendering ----------

def pct(x, digits=1):
    return "–" if x is None else f"{x * 100:,.{digits}f}%"


def usd(x):
    if x >= 1e9:
        return f"${x / 1e9:,.2f}B"
    if x >= 1e6:
        return f"${x / 1e6:,.2f}M"
    if x >= 1e3:
        return f"${x / 1e3:,.1f}k"
    return f"${x:,.2f}"


def sparkline(bars, lucky, w=150, h=34):
    vols = [b["volume_usd"] for b in bars]
    top = max(vols) or 1
    bw = w / len(vols)
    rects = []
    for i, b in enumerate(bars):
        bh = max(1.0, b["volume_usd"] / top * (h - 2))
        cls = "lucky" if b["ts"] in lucky else "bar"
        rects.append(f'<rect class="{cls}" x="{i * bw + 0.5:.1f}" y="{h - bh:.1f}" '
                     f'width="{max(bw - 1, 1):.1f}" height="{bh:.1f}"/>')
    return f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" ' \
           f'aria-label="daily volume, lucky days highlighted">{"".join(rects)}</svg>'


def headline_insight(rows, screened=(), scanned=0) -> str:
    with_apr = [r for r in rows if r["result"]["luck_multiple"]]
    shares = [r["result"]["luck_share"] for r in rows]
    if not rows:
        return "No pools passed the screen."
    k = rows[0]["result"]["top_k"]
    d = rows[0]["result"]["days"]
    parts = [f"Across {len(rows)} of Solana's most-traded pools, the {k} busiest days out of {d} "
             f"carried a median <b>{statistics.median(shares):.0%}</b> of all volume "
             f"(an even split would be {k / d:.0%})."]
    if with_apr:
        mults = [r["result"]["luck_multiple"] for r in with_apr]
        worst = max(with_apr, key=lambda r: r["result"]["luck_multiple"])
        parts.append(f"For the {len(with_apr)} pools whose fee we read onchain, the one-day headline APR "
                     f"was a median <b>{statistics.median(mults):.1f}×</b> the Ex-Luck APR; worst: "
                     f"{html.escape(worst['name'])} at {worst['result']['luck_multiple']:.1f}×.")
    thin = [s for s in screened if s["reason"].startswith("reserve")]
    if thin and scanned:
        vol = sum(s["volume_24h_usd"] for s in thin)
        res = sum(s["reserve_usd"] for s in thin)
        parts.append(f"Meanwhile <b>{len(thin)} of the top {scanned}</b> Solana pools by 24h volume hold under "
                     f"the reserve floor: {usd(vol)} of volume on {usd(res)} of liquidity, where any one-day "
                     f"APR is noise.")
    return " ".join(parts)


def render(report: dict) -> str:
    rows = sorted(report["pools"],
                  key=lambda r: (r["result"]["exluck_apr"] is None, -(r["result"]["exluck_apr"] or 0),
                                 -r["result"]["exluck_turnover"]))
    trs = []
    for r in rows:
        res = r["result"]
        fee = r["fee"]
        fee_cell = (f'{pct(fee["lp_fee_rate"], 3)}<div class="sub">{html.escape(fee["source"])}</div>'
                    if fee else '<span class="muted">not read · turnover only</span>')
        mult = res["luck_multiple"]
        mult_cls = "warn" if mult and mult >= 2 else ""
        trs.append(f"""<tr>
<td><a href="https://www.geckoterminal.com/solana/pools/{r['address']}" rel="noopener">{html.escape(r['name'])}</a>
  <div class="sub">{html.escape(r['dex'])} · <code>{r['address'][:4]}…{r['address'][-4:]}</code></div></td>
<td class="n">{usd(r['reserve_usd'])}</td>
<td>{fee_cell}</td>
<td class="n">{pct(res['headline_apr'])}</td>
<td class="n">{pct(res['mean_apr'])}</td>
<td class="n strong">{pct(res['exluck_apr'])}</td>
<td class="n {mult_cls}">{'–' if mult is None else f'{mult:.1f}×'}</td>
<td class="n">{pct(res['luck_share'], 0)}</td>
<td class="n">{res['exluck_turnover']:.2f}×</td>
<td class="n">{pct(res['price_change'])}<div class="sub">IL ≥ {pct(-res['full_range_il'], 2)}</div></td>
<td>{sparkline(r['bars'], set(res['lucky_days']))}</td>
</tr>""")
    scr = "".join(
        f"<li>{html.escape(s['name'])} ({html.escape(s['dex'])}): {usd(s['volume_24h_usd'])} 24h volume on "
        f"{usd(s['reserve_usd'])} reserve, {html.escape(s['reason'])}</li>"
        for s in report["screened_out"][:25])
    p = report["params"]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ex-Luck Lens</title>
<style>
:root{{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#6b6a65;--line:#e4e1d8;--accent:#2f6b4f;--warn:#a4441b;--lucky:#d08a2c;--bar:#9db8a8}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151614;--fg:#ecebe6;--muted:#a3a29b;--line:#2d2e2a;--accent:#7fc4a0;--warn:#f08a5d;--lucky:#e8a94b;--bar:#4f6e5d}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 ui-sans-serif,system-ui,-apple-system,sans-serif;margin:0;padding:24px 16px}}
main{{max-width:1180px;margin:0 auto}} h1{{font-size:28px;margin:0 0 4px}} .lede{{color:var(--muted);margin:0 0 20px;max-width:760px}}
.insight{{border-left:3px solid var(--accent);padding:10px 14px;margin:0 0 22px;max-width:860px}}
.wrap{{overflow-x:auto}} td:first-child{{min-width:150px}} table{{border-collapse:collapse;width:100%;min-width:980px}}
th,td{{border-bottom:1px solid var(--line);padding:8px 8px;text-align:left;vertical-align:top}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);font-weight:600}}
.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}} .strong{{font-weight:700}}
.warn{{color:var(--warn);font-weight:700}} .sub{{font-size:12px;color:var(--muted)}} .muted{{color:var(--muted);font-size:13px}}
a{{color:var(--accent)}} code{{font-size:12px}} .spark .bar{{fill:var(--bar)}} .spark .lucky{{fill:var(--lucky)}}
details{{margin-top:22px}} footer{{margin-top:28px;font-size:13px;color:var(--muted)}}
</style></head><body><main>
<h1>Ex-Luck Lens</h1>
<p class="lede">Pool dashboards annualise one day of fees. We recompute each Solana pool's fee APR over
{p['days']} complete days with its {p['top_k']} busiest days removed, using fees read from the pool's own
Solana account. If a yield only exists on lucky days, an LP should not plan on it.</p>
<p class="insight">{headline_insight(rows, report["screened_out"], len(rows) + len(report["screened_out"]))}</p>
<p class="sub">Pool data: Powered by <a href="https://www.coingecko.com/en/api" rel="noopener">CoinGecko API</a> ·
LP fees: Solana mainnet accounts</p>
<div class="wrap"><table>
<thead><tr><th>Pool</th><th class="n">Reserve</th><th>LP fee (onchain)</th><th class="n">Headline APR<br>(24h)</th>
<th class="n">{p['days']}d mean APR</th><th class="n">Ex-Luck APR</th><th class="n">Headline ÷<br>Ex-Luck</th>
<th class="n">Top-{p['top_k']} share</th><th class="n">Ex-Luck daily<br>turnover</th><th class="n">{p['days']}d price</th>
<th>Daily volume <span class="sub">(orange = removed)</span></th></tr></thead>
<tbody>{''.join(trs)}</tbody></table></div>
<details><summary>Screened out ({len(report['screened_out'])})</summary><ul>{scr}</ul>
<p class="sub">Pools below the reserve floor are where one-day APRs are most misleading: volume many times the
reserve usually means wash trading or a just-launched token.</p></details>
<details><summary>Method and limits</summary><ul>
<li>Ex-Luck APR = mean daily LP fees without the top {p['top_k']} volume days ÷ reserve × 365.</li>
<li>LP fee = swap fee minus protocol / fund cuts, decoded from the Orca Whirlpool or Raydium CLMM account on
Solana mainnet. Other pool programs show turnover only; we do not guess fees.</li>
<li>Reserve is today's value from CoinGecko for every day in the window (no reserve history), so a pool whose
TVL grew recently shows a lower APR than LPs earned earlier.</li>
<li>IL shown is for a full-range 50/50 position; concentrated ranges lose more when price leaves the range.</li>
<li>Generated {html.escape(report['generated_at'])} · CoinGecko access tier: {html.escape(report['coingecko_tier'])}.</li>
</ul></details>
<footer>Pools, volume, reserves and OHLCV: Powered by <a href="https://www.coingecko.com/en/api" rel="noopener">CoinGecko API</a>
(onchain endpoints). LP fee rates read from Solana mainnet accounts. Not investment advice.</footer>
</main></body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pools", nargs="*", help="Solana pool addresses (skips the top-pools scan)")
    ap.add_argument("--pages", type=int, default=2, help="pages of top pools to scan (20 per page)")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--min-reserve", type=float, default=250_000)
    ap.add_argument("--out", default=str(HERE / "out"))
    ap.add_argument("--offline", help="re-render a saved report.json without network calls")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = json.loads(Path(args.offline).read_text()) if args.offline else run(args)
    if not args.offline:
        (out / "report.json").write_text(json.dumps(report, indent=1))
    (out / "index.html").write_text(render(report))
    print(f"wrote {out / 'index.html'} ({len(report['pools'])} pools)", file=sys.stderr)


if __name__ == "__main__":
    main()
