# Changelog

Seluruh perubahan proyek mengikuti format [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2026-12-07

### Added
- Kamus terjemahan Bahasa Indonesia (`data/translations_id.json`) berisi **27.891 entri unik** (41.270 kemunculan pada 255 entri `LINKDATA`/`DLINKDATA_U` dan 103 file DLC lepas `tmp\dlc\*.bin`), divalidasi dengan 0 fatal error dan 0 warning panjang UI.
- Codec biner mandiri (`patcher/kt_binary.py`) untuk membaca `.IDX`/`.BIN`, dekompresi/kompresi `KT chunks` (zlib), bongkar/kemas kontainer `KT`, deteksi bahasa `XL19`, validasi tag `\x1b`/`%s`/`#i`, serta kalkulasi ulang `size_low16`.
- Mesin patch dan rollback (`patcher/engine.py`) dengan fitur auto-deteksi jalur Steam (`libraryfolders.vdf`), penjaga proses aktif `WO4.exe`, penolakan install ganda (`AlreadyPatchedError`), append rata 256 byte, toleransi DLC parsial, backup ke `_wo4u_id_backup/`, dan rollback + `truncate` berverifikasi SHA-256 100%.
- Antarmuka desktop (`patcher/gui.py`) dan runner CLI (`patcher/main.py`) dalam satu executable mandiri `WO4U_ID_Patcher_v1.0.0.exe` (PyInstaller `--onefile`, tanpa dependensi .NET SDK).
- Suite pengujian end-to-end (`tests/test_e2e_dummy.py`) dengan hasil **6/6 PASS** (`ORIGINAL` -> `--install` -> verifikasi konten v1.0.0 & JP untouched -> tolak install ganda exit code `2` -> `--rollback` SHA-256 & byte-size 100% cocok -> `ORIGINAL`).

### Changed
- Kebijakan terminologi v1.0.0: mempertahankan 1.123 nama senjata (standar, unik, X/Z/Sigma, Sacred Treasure, DLC), 56 nama elemen/atribut senjata, dan 10 label stat/tipe karakter dalam Bahasa Inggris asli agar selaras dengan panduan build komunitas, sementara deskripsi efek, menu, tutorial, cerita, dan dialog tetap menggunakan Bahasa Indonesia.
