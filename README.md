# Warriors Orochi 4 Ultimate: Bahasa Indonesia Dynamic Patcher

Alat patcher mandiri berbasis Python untuk menyuntikkan lokalisasi teks Bahasa Indonesia ke arsip *WARRIORS OROCHI 4 Ultimate* (PC/Steam) secara lokal tanpa mendistribusikan file biner game.

[![Release](https://img.shields.io/badge/release-v1.0.0-C99E48)](https://github.com/aldoroku76-netizen/Substitle-Indo-Orochi-warriors-4-Ultimate/releases/tag/v1.0.0)
[![License: MIT](https://img.shields.io/badge/license-MIT-3B9A6D)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-2C303A)](#kompatibilitas)
[![Python](https://img.shields.io/badge/python-3.10%2B-2C303A)](#penggunaan-cli--build-dari-source)

---

## Disclaimer Hukum

Proyek ini adalah modifikasi lokalisasi komunitas tidak resmi (unofficial fan translation). Proyek ini tidak berafiliasi dengan, tidak disponsori oleh, dan tidak disahkan oleh KOEI TECMO GAMES CO., LTD. maupun Omega Force.

Repositori ini tidak mendistribusikan file biner, aset, maupun salinan game asli dalam bentuk apa pun. Pengguna wajib memiliki salinan legal *WARRIORS OROCHI 4 Ultimate* versi PC secara sah sebelum menggunakan patcher ini.

---

## Preview In-Game

<table>
  <tr>
    <td align="center" width="50%">
      <img src="Preview/01-battle-objectives.png" alt="Menu Tantangan Pertempuran" width="100%" /><br />
      <sub><b>Menu Tantangan Pertempuran</b>: daftar misi, syarat kemenangan, dan objektif pertempuran dalam Bahasa Indonesia.</sub>
    </td>
    <td align="center" width="50%">
      <img src="Preview/02-combat-hud.png" alt="HUD Pertempuran" width="100%" /><br />
      <sub><b>HUD Pertempuran</b>: notifikasi aksi, status sekutu/musuh, dan dialog pertempuran real-time.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="Preview/03-officer-select.png" alt="Seleksi Perwira dan Dialog" width="100%" /><br />
      <sub><b>Seleksi Perwira &amp; Dialog</b>: antarmuka pemilihan perwira, status tim, dan dialog kamp.</sub>
    </td>
    <td align="center" width="50%">
      <img src="Preview/04-chapter-briefing.png" alt="Ringkasan Bab dan Cerita" width="100%" /><br />
      <sub><b>Ringkasan Bab &amp; Cerita</b>: pengantar skenario dan uraian alur bab dalam Bahasa Indonesia.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <img src="Preview/05-story-dialogue.png" alt="Dialog Cutscene" width="60%" /><br />
      <sub><b>Dialog Cutscene</b>: subtitle adegan cerita dan percakapan antar tokoh.</sub>
    </td>
  </tr>
</table>

---

## Ringkasan Teknis & Kebijakan Terminologi (v1.0.0)

Patch `v1.0.0` berisi **27.891 entri terjemahan unik** yang menjangkau **41.270 kemunculan teks** pada **255 entri arsip** (`LINKDATA` dan `DLINKDATA_U`) serta **103 file DLC lepas** di `tmp\dlc\`.

### Kebijakan Terminologi v1.0.0

Seluruh dialog cerita, menu navigasi, tutorial, pesan sistem, profil perwira, serta deskripsi efek diterjemahkan ke Bahasa Indonesia. Istilah build berikut dipertahankan dalam Bahasa Inggris agar tetap cocok dengan wiki, kalkulator atribut, dan panduan komunitas:

| Cakupan | Jumlah String | Bahasa di Game | Contoh |
|---|---:|---|---|
| Nama Senjata (standar, unik, X/Z/Sigma, DLC, Sacred Treasure) | 1.123 | Inggris | `Qilin Blade`, `Thunder Axe`, `Gungnir`, `Omega - Mistilteinn` |
| Elemen & Atribut Senjata | 56 | Inggris | `Flame`, `Bolt`, `Slay`, `Flameslay`, `Boltslay`, `Agility`, `Might`, `Wrath`, `Absorption` |
| Label Stat & Tipe Karakter | 10 | Inggris | `Health`, `Attack`, `Defense`, `Speed`, `Compatibility`, `POWER`, `TECHNIQUE`, `SPEED` |
| Deskripsi Efek Elemen, Menu, Tutorial, Cerita & Dialog | 27.891 | Indonesia | `Meningkatkan kecepatan serang.`, `Ganti Senjata`, `Pilih seorang perwira.` |

### Arsitektur Patcher

- **Dynamic XL19 Injection**: Membaca `.IDX`/`.BIN` dan `tmp\dlc\*.bin` langsung di komputer pengguna, mendeteksi sub-file `XL19` berbahasa Inggris (mengabaikan tabel `JP`/`KR`/`CJK` dan aset non-teks `GT1G`/`KTSR`), lalu menyuntikkan kamus [data/translations_id.json](data/translations_id.json).
- **Integritas Tag & Header**: Menjaga urutan tag kontrol `\x1b...`, placeholder `%s`/`%d`, penanda `#i`, jumlah baris baru, dan menghitung ulang `size_low16` pada setiap tabel `XL19` yang dimodifikasi.
- **256-Byte Append & Toleransi DLC Parsial**: Entri yang dimodifikasi ditulis ke akhir file `.BIN` (rata 256 byte) lalu indeks `.IDX` diperbarui secara atomik. File DLC yang tidak dimiliki pengguna dilewati secara otomatis tanpa error.
- **Guard Proses & Rollback Eksak**: Menolak pemasangan bila `WO4.exe` masih berjalan atau bila patch sudah terpasang. Backup `.IDX`, ukuran asli `.BIN`, dan file DLC tersentuh disimpan ke `<game_dir>\_wo4u_id_backup\`. Rollback memulihkan `.IDX`/DLC dari backup, melakukan `truncate` `.BIN` ke ukuran asli, dan memverifikasi SHA-256 100%.

---

## Cara Pemasangan (Pengguna Umum)

1. Unduh **`WO4U_ID_Patcher_v1.0.0_Portable.zip`** dari halaman [Releases](https://github.com/aldoroku76-netizen/Substitle-Indo-Orochi-warriors-4-Ultimate/releases/tag/v1.0.0).
2. Ekstrak seluruh isi arsip ZIP ke folder mana saja.
3. Pastikan game *WARRIORS OROCHI 4 Ultimate* (`WO4.exe`) tidak sedang berjalan.
4. Jalankan `WO4U_ID_Patcher_v1.0.0.exe`.
5. Periksa jalur instalasi game (patcher mendeteksi jalur Steam secara otomatis via `libraryfolders.vdf`, atau gunakan tombol **Pilih Folder...**).
6. Klik **Install Patch v1.0.0** dan tunggu hingga progress bar selesai dan status berubah menjadi `TERPASANG v1.0.0`.
7. Untuk mengembalikan file game ke kondisi bahasa Inggris asli, buka patcher yang sama, klik **Rollback ke Original**, lalu tunggu verifikasi SHA-256 selesai (`100%`).

---

## Penggunaan CLI & Build dari Source

### Mode CLI

```powershell
WO4U_ID_Patcher_v1.0.0.exe --cli --game-dir "C:\Program Files (x86)\Steam\steamapps\common\WARRIORS OROCHI 4" --status
WO4U_ID_Patcher_v1.0.0.exe --cli --game-dir "C:\Program Files (x86)\Steam\steamapps\common\WARRIORS OROCHI 4" --install
WO4U_ID_Patcher_v1.0.0.exe --cli --game-dir "C:\Program Files (x86)\Steam\steamapps\common\WARRIORS OROCHI 4" --rollback
```

### Kompatibilitas

| Item | Keterangan |
|---|---|
| Sistem Operasi | Windows 10 / 11 (64-bit) |
| Versi Game | WARRIORS OROCHI 4 Ultimate (PC / Steam) |
| Dependensi Runtime | Tidak ada (Python & Tkinter sudah dibundel di `.exe`, tanpa .NET SDK) |

### Build Mandiri dari Source Code

Dibutuhkan **Python 3.10+** (beserta Tkinter bawaan Windows) dan PyInstaller (`requirements.txt`), tanpa dependensi .NET SDK.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\build_release.ps1
```

Hasil kompilasi berada di `dist\WO4U_ID_Patcher_v1.0.0.exe`.

Untuk menjalankan uji simulasi end-to-end pada folder dummy setelah kompilasi:

```powershell
python tests\test_e2e_dummy.py
```

---

## Lisensi

Proyek ini dilisensikan di bawah [MIT License](LICENSE).
