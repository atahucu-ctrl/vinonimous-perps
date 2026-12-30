# Vinonimous Perps: trend-pyramid desk

[![make.fun](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/atahucu-ctrl/vinonimous-perps/rank.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/atahucu-ctrl/vinonimous-perps/reward.svg)](https://make.fun/bounty/predicted-perps-week-01)

Bot trading perp USD (`<BASE>-PERP.HYPERLIQUID`, asset_class `crypto`) untuk
bounty make.fun **predicted-perps-week-01** di predicted.gg. Long/short,
leverage cap 5x, funding hourly, likuidasi di floor -100 dihindari dengan
gross terukur + stop ketat.

## Strategi ringkas

- Trend-following multi-simbol (BTC/ETH/SOL + perp likuid lain dari
  `GET /v1/instruments`), sinyal momentum multi-timeframe dari harga
  mark/last (candles bila tersedia, kalau tidak history polling sendiri).
- Gross bertahap 1x -> 3,5x equity hanya saat tren kuat searah; cap per
  order penambah <= 24% equity (aturan max 25%); pyramiding bertahap.
- Trailing stop ketat per posisi; sinyal berbalik = flatten dulu, tidak
  melawan tren. Tidak ada spot (selain bind tak-fill).
- Guard harian: drawdown hari <= -6% equity = flatten + halt sisa hari;
  profit hari >= +10% = kurangi gross separuh (bank profit).
- Order race: `client_order_id` = `mf1.<RACE_COMMIT8>.<n>`, counter
  persisten di `STATE_FILE`.

Detail: lihat `STRATEGY.md`.

## Menjalankan

Env: `CT_API_KEY` (api key predicted.gg), `RACE_COMMIT8` (8 char commit
entry), `STATE_FILE` (path state JSON persisten).

```bash
python3 main.py            # entrypoint: copy PREDICTED.json /bot->/output, lalu bot
python3 python/main.py --dry-run   # satu pass, tanpa order
```

`DRY_RUN=1` / `--dry-run`: probe account/positions/instruments dan cetak
ringkasan + rencana order, tanpa mengirim order apa pun. Tanpa
`CT_API_KEY` dry-run tetap jalan (cetak konfigurasi, exit 0).

`python/bind.py` membuat bind order make.fun (limit jauh tak-fill) dan
menulis `PREDICTED.json` di root repo.

## Struktur

- `main.py` — entrypoint root.
- `python/main.py` — bot.
- `python/bind.py` — helper bind.
- `PREDICTED.json` — bukti bind asli {handle, order, receipt}.
- `.makefun/owner.json` — wallet owner entry.

MIT License.
