#!/usr/bin/env python3
"""Vinonimous Perps — trend-pyramid desk untuk predicted-perps-week-01.

Trend-following multi-simbol perp Hyperliquid, gross bertahap 1x->3,5x
equity hanya saat tren kuat searah, cap per order penambah <=24% equity,
trailing stop ketat, flatten+halt harian di drawdown <=-6%, bank separuh
gross di profit hari >=+10%. Lihat STRATEGY.md.

Env: CT_API_KEY, RACE_COMMIT8, STATE_FILE. Dry-run: --dry-run / DRY_RUN=1
(satu pass, nol order). Parsing respons defensif; endpoint harga/candles
diprobe dan yang berhasil di-cache di state.
"""
import gzip
import json
import math
import os
import signal
import sys
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("CT_API_BASE", "https://api.predicted.gg/v1").rstrip("/")
API_KEY = os.environ.get("CT_API_KEY", "")
RACE_COMMIT8 = os.environ.get("RACE_COMMIT8", "devlocal")[:8]
STATE_FILE = os.environ.get("STATE_FILE", "state.json")
DRY_RUN = "--dry-run" in sys.argv or os.environ.get("DRY_RUN") == "1"
POLL_SECONDS = int(os.environ.get("POLL_SECONDS", "60"))
MAX_GROSS = 3.5
ORDER_CAP_FRAC = 0.24          # <= aturan max 25% per order penambah
LEVERAGE = 5                   # cap lomba
TRAIL_STOP = 0.025             # 2,5% dari titik terbaik
DAY_DD_HALT = -0.06
DAY_PROFIT_BANK = 0.10
MIN_SIGNAL = 0.0015            # 0,15% skor tren minimum
MIN_NOTIONAL = 25.0
PREFERRED = [("BTC", 0.40), ("ETH", 0.30), ("SOL", 0.20)]
EXTRA_BASES = ["HYPE", "XRP", "DOGE", "AVAX", "LINK", "SUI", "NEAR"]
EXTRA_WEIGHT = 0.10
_running = True


def log(msg):
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def _stop(signum, frame):  # noqa: ARG001
    global _running
    _running = False
    log("signal diterima, berhenti sesudah pass ini")


# ---------------------------------------------------------------- state
def load_state():
    try:
        with open(STATE_FILE) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_state(state):
    tmp = STATE_FILE + ".tmp"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(STATE_FILE)), exist_ok=True)
        with open(tmp, "w") as fh:
            json.dump(state, fh)
        os.replace(tmp, STATE_FILE)
    except OSError as exc:
        log(f"save state gagal: {exc}")


# ---------------------------------------------------------------- http
# Nama http_request (bukan http): def http men-shadow modul http.client
# sehingga except http.client.HTTPException melempar AttributeError dan
# menutupi error jaringan asli, pass trading putus tiap koneksi gagal.
def http_request(method, path, body=None, timeout=20, base=None):
    url = path if path.startswith("http") else (base or API) + path
    data = json.dumps(body).encode() if body is not None else None
    last = (0, {"error": "no attempt"})
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        req.add_header("Accept-Encoding", "gzip")
        if API_KEY and (base is None or "predicted.gg" in url):
            req.add_header("Authorization", f"Bearer {API_KEY}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                text = raw.decode("utf-8", "replace")
                return resp.status, (json.loads(text) if text.strip() else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            if exc.headers.get("Content-Encoding") == "gzip":
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    pass
            text = raw.decode("utf-8", "replace")
            try:
                return exc.code, json.loads(text)
            except ValueError:
                return exc.code, {"raw": text[:500]}
        except (urllib.error.URLError, TimeoutError, OSError,
                http.client.HTTPException) as exc:
            last = (0, {"error": f"{type(exc).__name__}: {exc}"})
            time.sleep(2 * (attempt + 1))
    return last


def as_list(payload, *keys):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in keys:
            if isinstance(payload.get(key), list):
                return payload[key]
        for value in payload.values():
            if isinstance(value, list):
                return value
    return []


def num(obj, *keys):
    if not isinstance(obj, dict):
        return None
    for key in keys:
        value = obj.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                pass
    return None


# ---------------------------------------------------------------- account
def fetch_equity():
    status, payload = http_request("GET", "/account")
    if status == 200 and isinstance(payload, dict):
        for domain in payload.get("domains") or []:
            if isinstance(domain, dict) and domain.get("domain") == "crypto_perp":
                equity = num(domain, "domain_equity")
                if equity and equity > 0:
                    return equity, "/account crypto_perp.domain_equity"
        equity = num(payload, "equity", "cash")
        if equity and equity > 0:
            return equity, "/account equity/cash"
    return None, None


def fetch_positions():
    for path in ("/positions", "/account/positions", "/me/positions"):
        status, payload = http_request("GET", path)
        if status != 200:
            continue
        rows = as_list(payload, "positions", "data", "items")
        out = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = row.get("symbol") or row.get("instrument") or row.get("ticker")
            qty = num(row, "qty", "quantity", "size", "position_qty", "amount",
                      "net_qty", "signed_qty")
            if not symbol or qty is None:
                continue
            side = str(row.get("side", "")).lower()
            if side in ("short", "sell") and qty > 0:
                qty = -qty
            out[symbol] = {
                "qty": qty,
                "entry": num(row, "avg_cost", "entry_price", "avg_entry_price",
                             "average_price", "entry"),
                "mark": num(row, "mark_price", "mark", "last_price", "price"),
            }
        return out, path
    return {}, None


FALLBACK_PERPS = ["BTC-PERP.HYPERLIQUID", "ETH-PERP.HYPERLIQUID",
                  "SOL-PERP.HYPERLIQUID", "HYPE-PERP.HYPERLIQUID",
                  "XRP-PERP.HYPERLIQUID", "DOGE-PERP.HYPERLIQUID",
                  "NEAR-PERP.HYPERLIQUID", "ADA-PERP.HYPERLIQUID",
                  "UNI-PERP.HYPERLIQUID", "ZEC-PERP.HYPERLIQUID"]


def fetch_instruments():
    perps, cursor = [], None
    for _page in range(5):
        path = ("/instruments?asset_class=crypto&instrument_type=perp"
                "&venue=HYPERLIQUID&limit=100")
        if cursor:
            path += "&cursor=" + urllib.parse.quote(str(cursor), safe="")
        status, payload = http_request("GET", path)
        if status != 200:
            log(f"instruments HTTP {status}: {str(payload)[:200]}")
            break
        rows = as_list(payload, "items", "instruments", "data")
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = row.get("symbol")
            if not symbol or "-PERP" not in str(symbol).upper():
                continue
            if row.get("tradable") is False or row.get("close_only"):
                continue
            perps.append({"symbol": symbol, "raw": row})
        cursor = payload.get("next_cursor") if isinstance(payload, dict) else None
        if not cursor or not (isinstance(payload, dict) and payload.get("has_more")):
            break
    if not perps:
        log("instruments kosong/gagal, pakai fallback universe perp dikenal")
        perps = [{"symbol": s, "raw": {}} for s in FALLBACK_PERPS]
    return perps


def pick_universe(perps):
    by_base = {}
    for perp in perps:
        base = perp["symbol"].split("-")[0].upper()
        if "HYPERLIQUID" in perp["symbol"].upper() or base not in by_base:
            by_base[base] = perp["symbol"]
    universe = [(by_base[b], w) for b, w in PREFERRED if b in by_base]
    extras = [by_base[b] for b in EXTRA_BASES if b in by_base][:3]
    if extras:
        universe += [(s, EXTRA_WEIGHT / len(extras)) for s in extras]
    if not universe:  # fallback: perp apa pun yang ada
        universe = [(p["symbol"], 1.0 / max(1, len(perps[:5])))
                    for p in perps[:5]]
    total = sum(w for _, w in universe) or 1.0
    return [(s, w / total) for s, w in universe]


# ---------------------------------------------------------------- prices
PRICE_FIELDS = ("mark_price", "mark", "last_price", "last", "price", "close",
                "mid_price", "mid", "index_price")


def price_from_payload(payload):
    candidates = [payload]
    if isinstance(payload, dict):
        candidates += [v for v in payload.values() if isinstance(v, dict)]
        rows = as_list(payload, "data", "items", "tickers", "prices")
        candidates += [r for r in rows if isinstance(r, dict)]
    for cand in candidates:
        price = num(cand, *PRICE_FIELDS)
        if price and price > 0:
            return price
    return None


def closes_from_payload(payload):
    rows = as_list(payload, "candles", "data", "items", "ohlc", "bars")
    closes = []
    for row in rows:
        if isinstance(row, dict):
            close = num(row, "close", "c", "price", "last_price")
        elif isinstance(row, (list, tuple)) and len(row) >= 5:
            try:
                close = float(row[4])
            except (TypeError, ValueError):
                close = None
        else:
            close = None
        if close and close > 0:
            closes.append(close)
    return closes


HL_API = "https://api.hyperliquid.xyz/info"


def fetch_price_and_closes(symbol, state):
    """Return (price, closes|None, bar_minutes).

    Harga bukan dari predicted.gg (agent brings its own market data):
    primer candles 1m publik Hyperliquid, fallback points 5m
    /assets/crypto/<symbol>/prices, terakhir history polling sendiri.
    """
    base = symbol.split("-")[0].upper()
    now_ms = int(time.time() * 1000)
    status, payload = http_request("POST", HL_API, {
        "type": "candleSnapshot",
        "req": {"coin": base, "interval": "1m",
                "startTime": now_ms - 5 * 3600 * 1000, "endTime": now_ms},
    }, timeout=20)
    if status == 200 and isinstance(payload, list) and payload:
        closes = []
        for candle in payload:
            if isinstance(candle, dict):
                close = num(candle, "c", "close")
                if close and close > 0:
                    closes.append(close)
        if len(closes) >= 20:
            return closes[-1], closes, 1
        if closes:
            return closes[-1], None, 1
    slug = urllib.parse.quote(symbol.lower(), safe="")
    status, payload = http_request(
        "GET", f"/assets/crypto/{slug}/prices?window=1d")
    if status == 200 and isinstance(payload, dict):
        points = payload.get("points") or []
        closes = [num(pt, "price") for pt in points if isinstance(pt, dict)]
        closes = [c for c in closes if c and c > 0]
        if len(closes) >= 12:
            return closes[-1], closes, 5
        if closes:
            return closes[-1], None, 5
    return None, None, 1


def instrument_price(perp_row):
    return price_from_payload(perp_row) if perp_row else None


# ---------------------------------------------------------------- signal
def ret_over(closes, bars):
    if len(closes) < 3:
        return None
    bars = min(bars, len(closes) - 1)
    if bars < 2 or closes[-1 - bars] <= 0:
        return None
    return closes[-1] / closes[-1 - bars] - 1.0


def trend_score(closes, bar_minutes=1):
    """Skor tren dari return 15m/1h/4h."""
    parts = []
    for minutes, weight in ((15, 0.25), (60, 0.35), (240, 0.40)):
        bars = max(2, round(minutes / bar_minutes))
        r = ret_over(closes, bars)
        if r is not None:
            parts.append((r, weight))
    if not parts:
        return None
    total_w = sum(w for _, w in parts)
    return sum(r * w for r, w in parts) / total_w


# ---------------------------------------------------------------- orders
def next_client_order_id(state):
    state["counter"] = int(state.get("counter", 0)) + 1
    save_state(state)
    return f"mf1.{RACE_COMMIT8}.{state['counter']}"


def place_order(state, symbol, side, qty, plan_only=False, close=False):
    qty_str = f"{qty:.8f}".rstrip("0").rstrip(".")
    body = {
        "client_order_id": f"mf1.{RACE_COMMIT8}.dry" if plan_only
        else next_client_order_id(state),
        "symbol": symbol,
        "asset_class": "crypto",
        "side": side,
        "type": "market",
        "qty": qty_str,
        "time_in_force": "day",
    }
    if close:
        body["position_effect"] = "close"
    if plan_only:
        log(f"[dry-run] rencana order {body}")
        return True
    status, payload = http_request("POST", "/orders", body)
    log(f"order {body['client_order_id']} {side} {qty_str} {symbol} "
        f"-> HTTP {status} {str(payload)[:240]}")
    return 200 <= status < 300


# ---------------------------------------------------------------- pass
def one_pass(state):
    perps = fetch_instruments()
    universe = pick_universe(perps)
    raw_by_symbol = {p["symbol"]: p["raw"] for p in perps}
    equity, equity_path = fetch_equity()
    positions, positions_path = fetch_positions()
    log(f"instruments perp={len(perps)} universe={[s for s, _ in universe]} "
        f"equity={equity} (via {equity_path}) positions={len(positions)} "
        f"(via {positions_path})")
    if not universe:
        log("tidak ada perp di instruments, pass dilewati")
        return
    if equity is None:
        log("equity tidak terbaca dari account endpoint, pass dilewati")
        return

    now = time.time()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if state.get("day") != today:
        state.update(day=today, day_start_equity=equity, halted=False,
                     banked=False, peaks={})
        log(f"hari baru {today}, day_start_equity={equity:.2f}")
    day_pnl = equity / state["day_start_equity"] - 1.0 \
        if state.get("day_start_equity") else 0.0
    log(f"day_pnl={day_pnl:+.2%} halted={state.get('halted')} "
        f"banked={state.get('banked')}")

    prices, scores = {}, {}
    history = state.setdefault("history", {})
    for symbol, _weight in universe:
        price, closes, bar_minutes = fetch_price_and_closes(symbol, state)
        if price is None:
            price = instrument_price(raw_by_symbol.get(symbol))
        if price is None and symbol in positions:
            price = positions[symbol].get("mark")
        if price is None:
            log(f"{symbol}: harga tidak tersedia, dilewati")
            continue
        prices[symbol] = price
        samples = history.setdefault(symbol, [])
        samples.append([now, price])
        history[symbol] = [s for s in samples if now - s[0] <= 6 * 3600][-400:]
        series = closes if closes else [p for _t, p in history[symbol]]
        scores[symbol] = trend_score(series, bar_minutes if closes else 1)
        log(f"{symbol} price={price:g} score="
            f"{scores[symbol] if scores[symbol] is None else round(scores[symbol], 5)} "
            f"pos_qty={positions.get(symbol, {}).get('qty', 0)}")

    def current_notional(symbol):
        pos = positions.get(symbol)
        if not pos or symbol not in prices:
            return 0.0
        return pos["qty"] * prices[symbol]

    def flatten(symbol, reason):
        pos = positions.get(symbol)
        if not pos or abs(pos["qty"]) == 0 or symbol not in prices:
            return
        side = "sell" if pos["qty"] > 0 else "buy"
        log(f"flatten {symbol} qty={pos['qty']:g} alasan={reason}")
        place_order(state, symbol, side, abs(pos["qty"]), plan_only=DRY_RUN,
                    close=True)
        state.setdefault("peaks", {}).pop(symbol, None)

    # Guard harian: drawdown besar -> flatten semua + halt.
    if day_pnl <= DAY_DD_HALT and not state.get("halted"):
        log(f"drawdown hari {day_pnl:+.2%} <= {DAY_DD_HALT:.0%}: flatten + halt")
        for symbol in list(positions):
            if symbol in prices:
                flatten(symbol, "day-dd-halt")
        state["halted"] = True
        save_state(state)
        return
    if state.get("halted"):
        log("halted sisa hari, tidak trading")
        save_state(state)
        return

    # Trailing stop + sinyal berbalik/hilang.
    peaks = state.setdefault("peaks", {})
    cooldown = state.setdefault("cooldown_until", {})
    for symbol, _w in universe:
        pos = positions.get(symbol)
        if not pos or pos["qty"] == 0 or symbol not in prices:
            continue
        price = prices[symbol]
        peak = peaks.get(symbol, price)
        peak = max(peak, price) if pos["qty"] > 0 else min(peak, price)
        peaks[symbol] = peak
        adverse = (peak - price) / peak if pos["qty"] > 0 \
            else (price - peak) / peak
        score = scores.get(symbol)
        flipped = score is not None and (
            (pos["qty"] > 0 and score < -MIN_SIGNAL) or
            (pos["qty"] < 0 and score > MIN_SIGNAL))
        dead = score is not None and abs(score) < MIN_SIGNAL / 3
        if adverse >= TRAIL_STOP:
            flatten(symbol, f"trailing-stop adverse={adverse:.2%}")
            cooldown[symbol] = now + 1800
            positions.pop(symbol, None)
        elif flipped or dead:
            flatten(symbol, f"sinyal {'berbalik' if flipped else 'mati'} "
                            f"score={score}")
            positions.pop(symbol, None)

    # Kekuatan tren gabungan -> target gross bertahap.
    weighted = [(abs(scores[s]), w) for s, w in universe
                if scores.get(s) is not None]
    strength = (sum(v * w for v, w in weighted) / sum(w for _v, w in weighted)
                if weighted else 0.0)
    if strength >= 0.012:
        gross = MAX_GROSS
    elif strength >= 0.006:
        gross = 2.5
    elif strength >= 0.003:
        gross = 1.75
    elif strength >= MIN_SIGNAL:
        gross = 1.0
    else:
        gross = 0.0
    # Bank profit: profit hari >=+10% -> gross separuh sekali per hari.
    if day_pnl >= DAY_PROFIT_BANK and not state.get("banked"):
        state["banked"] = True
        log(f"profit hari {day_pnl:+.2%} >= {DAY_PROFIT_BANK:.0%}: bank, "
            "gross separuh pass ini")
        gross *= 0.5
    log(f"strength={strength:.4%} target_gross={gross:.2f}x equity={equity:.2f}")

    for symbol, weight in universe:
        score = scores.get(symbol)
        if score is None or symbol not in prices:
            continue
        if abs(score) < MIN_SIGNAL or gross == 0:
            continue
        if now < cooldown.get(symbol, 0) and \
                abs(current_notional(symbol)) < MIN_NOTIONAL:
            log(f"{symbol} cooldown trailing-stop, entry ditunda")
            continue
        target = math.copysign(equity * gross * weight, score)
        delta = target - current_notional(symbol)
        if abs(delta) < MIN_NOTIONAL:
            continue
        adding = abs(target) > abs(current_notional(symbol)) and \
            (current_notional(symbol) == 0 or
             math.copysign(1, target) == math.copysign(1, current_notional(symbol)))
        step = delta
        if adding:
            step = math.copysign(min(abs(delta), ORDER_CAP_FRAC * equity), delta)
        side = "buy" if step > 0 else "sell"
        qty = abs(step) / prices[symbol]
        raw = raw_by_symbol.get(symbol) or {}
        increment = num(raw, "qty_increment") or 0.00001
        min_qty = num(raw, "min_qty") or increment
        qty = math.floor(qty / increment) * increment
        if qty < min_qty:
            log(f"{symbol} qty {qty:g} < min_qty {min_qty:g}, dilewati")
            continue
        log(f"{symbol} target_notional={target:.2f} current="
            f"{current_notional(symbol):.2f} step={step:.2f} {side} qty={qty:g}")
        place_order(state, symbol, side, qty, plan_only=DRY_RUN,
                    close=not adding)
    save_state(state)


def main():
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log(f"Vinonimous Perps start dry_run={DRY_RUN} commit8={RACE_COMMIT8} "
        f"state={STATE_FILE} api={API} key={'set' if API_KEY else 'MISSING'}")
    if not API_KEY:
        log("CT_API_KEY kosong: tidak bisa probe/trading, exit 0")
        return 0
    state = load_state()
    while _running:
        try:
            one_pass(state)
        except Exception as exc:  # satu pass gagal tidak membunuh bot
            log(f"pass error: {type(exc).__name__}: {exc}")
        if DRY_RUN or os.environ.get("SINGLE_PASS") == "1":
            break
        for _ in range(POLL_SECONDS):
            if not _running:
                break
            time.sleep(1)
    log("bot berhenti")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
