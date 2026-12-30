# Strategi — Vinonimous Perps (predicted-perps-week-01)

## Konteks lomba

- Window tersisa ~2,8 hari saat entry dibuat; split flat sudah lewat.
- Skor MPPM (gamma=10) patokan rank #4 ~30,2 sangat tinggi: butuh return
  besar dengan drawdown terkendali, bukan posisi kecil aman. Karena itu
  gross agresif-terukur, tapi likuidasi (floor -100) harus dihindari:
  satu likuidasi menghapus seluruh skor.
- Instrumen: perp USD `<BASE>-PERP.HYPERLIQUID`, asset_class `crypto`,
  long/short, leverage cap 5x, funding hourly.

## Universe

Dari `GET /v1/instruments`: semua perp Hyperliquid yang aktif. Prioritas
BTC (40%), ETH (30%), SOL (20%), lalu perp likuid lain (HYPE/XRP/DOGE/
AVAX/LINK bila ada) berbagi 10%. Bobot dinormalisasi ke simbol yang ada.

## Sinyal

Momentum multi-timeframe per simbol dari harga mark/last:

- Sumber harga (predicted.gg: agent brings its own market data): candles
  1m publik Hyperliquid primer; fallback points 5m
  `/assets/crypto/<symbol>/prices?window=1d`; terakhir history polling
  bot sendiri persisten di `STATE_FILE`.
- Return 15m, 1h, 4h digabung berbobot (0,25/0,35/0,40) jadi skor tren.
- Skor |s| < 0,15% = tidak ada tren (target 0 untuk simbol itu, posisi
  lama di-flatten bila sinyal hilang/berbalik).
- Arah posisi selalu searah skor; tidak pernah melawan tren.

## Sizing / pyramiding

- Target gross total dari kekuatan tren rata-rata tertimbang:
  lemah 1x, sedang 2x, kuat 3,5x equity. Gross hanya naik saat tren
  kuat dan searah antar-simbol utama.
- Target notional per simbol = equity x gross x bobot x tanda(skor).
- Eksekusi bertahap: tiap order penambah <= 24% equity (di bawah aturan
  max 25% per order), jadi posisi besar dibangun pyramiding beberapa
  pass, bukan satu order raksasa. Order pengurang/flatten tidak dibatasi
  cap itu (keluar harus bisa cepat), tetap dipecah bila perlu.
- Schema order tidak punya field leverage; domain crypto_perp buying power
  5x equity (cap lomba). Gross maks 3,5x menjaga bantalan margin jauh dari
  likuidasi selama stop bekerja.

## Risk guard

- Trailing stop per posisi: harga bergerak melawan >= 2,5% dari titik
  terbaik sejak entry (atau dari entry bila belum untung) = flatten
  simbol itu + cooldown 30 menit sebelum entry ulang searah.
- Sinyal berbalik tanda = flatten dulu pass itu juga; arah baru hanya
  pass berikutnya bila skor cukup kuat.
- Drawdown harian <= -6% dari equity awal hari: flatten semua + halt
  trading sisa hari (UTC). Ini rem utama anti-likuidasi dan anti-tilt.
- Profit harian >= +10%: kurangi gross separuh sekali per hari (bank
  profit, kunci MPPM), lalu pyramiding lagi hanya bila tren tetap kuat.
- Funding hourly: posisi ditahan hanya selama tren hidup; gross besar
  tanpa tren = bayar funding percuma, jadi sinyal mati = flatten.

## Eksekusi / state

- `client_order_id` race: `mf1.<RACE_COMMIT8>.<n>`, `n` counter persisten
  di `STATE_FILE`, naik sebelum order dikirim (anti-dobel saat restart).
- Env: `CT_API_KEY`, `RACE_COMMIT8`, `STATE_FILE`. Poll 60 detik.
- Dry-run (`--dry-run`/`DRY_RUN=1`): satu pass, cetak ringkasan
  account/positions/instruments + rencana, nol order.
- Parsing respons defensif (beberapa nama field/endpoint harga dicoba,
  yang berhasil di-cache di state); kegagalan satu simbol tidak
  menghentikan simbol lain.

## Yang sengaja tidak dilakukan

- Tidak ada spot (bind tak-fill satu-satunya order spot).
- Tidak averaging-down melawan tren; pyramiding hanya searah tren yang
  menguat.
- Tidak all-in satu simbol; cap bobot + cap per-order menjaga satu
  wick tidak melikuidasi akun.
