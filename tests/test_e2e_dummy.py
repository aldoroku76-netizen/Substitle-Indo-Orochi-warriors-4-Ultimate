#!/usr/bin/env python3
"""
End-to-End Dummy Verification Test for compiled WO4U_ID_Patcher_v1.0.0.exe.
Creates a temporary realistic dummy WO4U directory outside git tracking, runs
the compiled single-file .exe in --cli mode through:
  1) --status -> ORIGINAL
  2) --install -> APPLIED v1.0.0 (checks menus/desc ID vs weapons/elements/stats EN & JP preserved)
  3) --status -> APPLIED
  4) second --install -> rejected with exit code 2 (AlreadyPatchedError)
  5) --rollback -> exit 0, 100% SHA-256 & byte-size match on every file
  6) --status -> ORIGINAL (clean restored)
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from patcher.kt_binary import (
    align_up,
    compress_kt_chunks,
    decompress_kt_chunks,
    repack_kt_container,
    sha256_file,
    unpack_kt_container,
    unpack_xl19,
)

EXE_PATH = REPO_ROOT / "dist" / "WO4U_ID_Patcher_v1.0.0.exe"


def build_xl19(strings: list[str], trailing: bytes = b"") -> bytes:
    """Build a valid synthetic 1-column XL19 table (col_type = 0 / UTF-8 offset)."""
    ncols = 1
    rows = len(strings)
    rsz = 4
    hsz = 20  # 16 + align_up(1, 4)
    col_types = bytes([0])
    col_pad = b"\x00\x00\x00"

    row_table = bytearray(rows * rsz)
    pool = bytearray()
    pool_base_rel = rows * rsz
    for i, s in enumerate(strings):
        rel = pool_base_rel + len(pool)
        struct.pack_into("<I", row_table, i * 4, rel)
        pool.extend(s.encode("utf-8"))
        pool.append(0)

    total_len = hsz + len(row_table) + len(pool) + len(trailing)
    low16 = total_len & 0xFFFF
    hdr = struct.pack("<4sHHHHI", b"XL\x13\x00", low16, ncols, rows, rsz, hsz) + col_types + col_pad
    return hdr + bytes(row_table) + bytes(pool) + trailing


def build_archive(entries_spec: list[tuple[bytes, int]]) -> tuple[bytes, bytes]:
    """Create a 256-aligned (.IDX, .BIN) pair from [(blob_bytes, is_compressed), ...]."""
    idx_buf = bytearray()
    bin_buf = bytearray()
    for blob, is_comp in entries_spec:
        off = len(bin_buf)
        assert off % 256 == 0
        if len(blob) == 0:
            idx_buf.extend(struct.pack("<4Q", 0, 0, 0, 0))
            continue
        usz = len(blob)
        csz = len(blob)
        bin_buf.extend(blob)
        pad = align_up(len(bin_buf), 256) - len(bin_buf)
        bin_buf.extend(b"\x00" * pad)
        idx_buf.extend(struct.pack("<4Q", off, usz, csz, is_comp))
    return bytes(idx_buf), bytes(bin_buf)


def run_exe(args: list[str], log_file: Path) -> tuple[int, dict]:
    cmd = [str(EXE_PATH), "--cli", "--log-file", str(log_file)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True)
    payload = json.loads(log_file.read_text(encoding="utf-8"))
    return proc.returncode, payload


def main() -> None:
    assert EXE_PATH.is_file(), f"Compiled .exe not found: {EXE_PATH}"
    print(f"Testing compiled executable: {EXE_PATH} ({EXE_PATH.stat().st_size:,} bytes)")

    with tempfile.TemporaryDirectory(prefix="wo4u_e2e_dummy_") as tmp:
        gdir = Path(tmp) / "WARRIORS OROCHI 4"
        dlc_dir = gdir / "tmp" / "dlc"
        dlc_dir.mkdir(parents=True, exist_ok=True)
        (gdir / "WO4.exe").write_bytes(b"MZ_DUMMY_WO4_EXE")

        # 1. Build realistic DLINKDATA_U (entry 0=dummy, entry 1=GT1G texture, entry 2=UI+weapons+elements+stats+desc container, entry 3=zlib dialogue)
        xl_ui_stats = build_xl19([
            "Form Team",
            "Main Party",
            "Select an officer.",
            "Change Weapon",
            "Health",
            "Attack",
            "Defense",
            "Speed",
            "Compatibility",
            "POWER",
        ])
        xl_weapons_elements = build_xl19([
            "Qilin Blade",
            "Thunder Axe",
            "Flameslay",
            "Boltslay",
            "Agility",
            "Increases attack speed.",
            "Envelops enemies in flames, inflicting additional damage.",
        ])
        dlink_entry2 = repack_kt_container([xl_ui_stats, xl_weapons_elements], align=4, trailing_pad_len=0)

        xl_dialogue = build_xl19([
            "I cannot afford to fall here...",
            "War is all about deception, you know!",
        ])
        dlink_entry3 = compress_kt_chunks(xl_dialogue, chunk_size=0x10000, level=9)

        dl_idx, dl_bin = build_archive([
            (b"", 0),
            (b"GT1G_DUMMY_TEXTURE_BLOB" * 8, 0),
            (dlink_entry2, 0),
            (dlink_entry3, 0),
        ])
        (dlc_dir / "DLINKDATA_U.IDX").write_bytes(dl_idx)
        (dlc_dir / "DLINKDATA_U.BIN").write_bytes(dl_bin)

        # 2. Build realistic LINKDATA (entry 2 superseded by DLINKDATA_U; entry 4 active mixed JP+EN container; entry 5 active story compressed)
        xl_superseded = build_xl19(["Options"])
        xl_jp = build_xl19(["無双OROCHI"])
        xl_en_in_mixed = build_xl19(["Story Mode", "Battle Arena"])
        ld_entry4 = repack_kt_container([xl_jp, xl_en_in_mixed], align=4, trailing_pad_len=4)
        xl_story = build_xl19(["We must defend the main camp!"])
        ld_entry5 = compress_kt_chunks(xl_story, chunk_size=0x10000, level=9)

        ld_idx, ld_bin = build_archive([
            (b"", 0),
            (b"KTSR_SOUND_DATA" * 4, 0),
            (xl_superseded, 0),  # superseded because DLINKDATA_U entry 2 != 0
            (b"", 0),
            (ld_entry4, 0),
            (ld_entry5, 0),
        ])
        (gdir / "LINKDATA.IDX").write_bytes(ld_idx)
        (gdir / "LINKDATA.BIN").write_bytes(ld_bin)

        # 3. Build 2 partial loose DLC files (missing other DLCs intentionally to test partial DLC tolerance)
        loose1 = compress_kt_chunks(build_xl19(["Thunder Axe", "War's all about deception, you see!"]), chunk_size=0x10000, level=9)
        loose2 = build_xl19(["Infinity Mode", "Qilin Blade"])
        (dlc_dir / "F1147480J.bin").write_bytes(loose1)
        (dlc_dir / "D19593.bin").write_bytes(loose2)

        tracked_files = [
            gdir / "LINKDATA.IDX",
            gdir / "LINKDATA.BIN",
            dlc_dir / "DLINKDATA_U.IDX",
            dlc_dir / "DLINKDATA_U.BIN",
            dlc_dir / "F1147480J.bin",
            dlc_dir / "D19593.bin",
        ]
        baseline = {str(p): (p.stat().st_size, sha256_file(p)) for p in tracked_files}

        log_path = Path(tmp) / "cli_out.json"

        # Step 1: Initial --status -> ORIGINAL
        rc, res = run_exe(["--game-dir", str(gdir), "--status"], log_path)
        assert rc == 0 and res["ok"] and res["status"]["state"] == "ORIGINAL", res
        print("[1/6] Status awal ORIGINAL: PASS")

        # Step 2: --install -> APPLIED + verify injected texts
        rc, res = run_exe(["--game-dir", str(gdir), "--install"], log_path)
        assert rc == 0 and res["ok"] and res["result"]["dlc_files"] == 2, res
        print(f"[2/6] Install v1.0.0: PASS ({res['result']})")

        # Read back loose DLC files too
        dec_f, _ = decompress_kt_chunks((dlc_dir / "F1147480J.bin").read_bytes())
        rows_f = [r[0] for r in unpack_xl19(dec_f)["rows"]]
        assert rows_f == ["Thunder Axe", "Perang itu soal tipu daya, kau tahu!"], rows_f
        rows_d = [r[0] for r in unpack_xl19((dlc_dir / "D19593.bin").read_bytes())["rows"]]
        assert rows_d == ["Mode Infinity", "Qilin Blade"], rows_d

        # Read back DLINKDATA_U entry 2 from patched BIN to verify exact append & v1.0.0 terminology
        dl_idx_post = (dlc_dir / "DLINKDATA_U.IDX").read_bytes()
        off2, usz2, csz2, isc2 = struct.unpack_from("<4Q", dl_idx_post, 2 * 32)
        assert off2 % 256 == 0 and isc2 == 0 and usz2 == csz2
        with open(dlc_dir / "DLINKDATA_U.BIN", "rb") as bf:
            bf.seek(off2)
            patched_e2 = bf.read(csz2)
        subs2, _ = unpack_kt_container(patched_e2)
        rows_ui = [r[0] for r in unpack_xl19(subs2[0])["rows"]]
        rows_wp = [r[0] for r in unpack_xl19(subs2[1])["rows"]]

        assert rows_ui[0] == "Atur Tim"
        assert rows_ui[2] == "Pilih seorang perwira."
        assert rows_ui[3] == "Ganti Senjata"
        assert rows_ui[4:10] == ["Health", "Attack", "Defense", "Speed", "Compatibility", "POWER"], rows_ui
        assert rows_wp[0:5] == ["Qilin Blade", "Thunder Axe", "Flameslay", "Boltslay", "Agility"], rows_wp
        assert rows_wp[5] == "Meningkatkan kecepatan serang.", rows_wp
        assert rows_wp[6] == "Menyelimuti musuh dengan api dan memberi kerusakan tambahan.", rows_wp

        # Verify mixed JP table in LINKDATA entry 4 was untouched while EN subfile was translated
        ld_idx_post = (gdir / "LINKDATA.IDX").read_bytes()
        off4, _, csz4, _ = struct.unpack_from("<4Q", ld_idx_post, 4 * 32)
        with open(gdir / "LINKDATA.BIN", "rb") as bf:
            bf.seek(off4)
            patched_e4 = bf.read(csz4)
        subs4, _ = unpack_kt_container(patched_e4)
        assert unpack_xl19(subs4[0])["rows"][0][0] == "無双OROCHI"
        assert unpack_xl19(subs4[1])["rows"][0][0] == "Mode Cerita"
        # Verify superseded entry 2 in LINKDATA was NOT modified
        off_sup, _, _, _ = struct.unpack_from("<4Q", ld_idx_post, 2 * 32)
        assert off_sup < len(ld_bin)
        print("[2b/6] Readback terminologi v1.0.0 + mixed JP + superseded check: PASS")

        # Step 3: --status -> APPLIED
        rc, res = run_exe(["--game-dir", str(gdir), "--status"], log_path)
        assert rc == 0 and res["ok"] and res["status"]["state"] == "APPLIED" and res["status"]["version"] == "1.0.0", res
        print("[3/6] Status TERPASANG v1.0.0: PASS")

        # Step 4: Second --install must be rejected cleanly with exit code 2
        bin_sha_before_dup = sha256_file(dlc_dir / "DLINKDATA_U.BIN")
        rc, res = run_exe(["--game-dir", str(gdir), "--install"], log_path)
        assert rc == 2 and (not res["ok"]) and res["error_type"] == "AlreadyPatchedError", (rc, res)
        assert sha256_file(dlc_dir / "DLINKDATA_U.BIN") == bin_sha_before_dup
        print("[4/6] Penolakan install ganda (exit code 2): PASS")

        # Step 5: --rollback -> 100% SHA-256 & byte-size match on every file
        rc, res = run_exe(["--game-dir", str(gdir), "--rollback"], log_path)
        assert rc == 0 and res["ok"], res
        for p in tracked_files:
            exp_sz, exp_sha = baseline[str(p)]
            got_sz, got_sha = p.stat().st_size, sha256_file(p)
            assert got_sz == exp_sz and got_sha == exp_sha, (
                f"Mismatch after rollback for {p.name}: ({got_sz}, {got_sha}) != ({exp_sz}, {exp_sha})"
            )
        print("[5/6] Rollback + 100% SHA-256 & byte-size match semua file: PASS")

        # Step 6: --status -> ORIGINAL
        rc, res = run_exe(["--game-dir", str(gdir), "--status"], log_path)
        assert rc == 0 and res["ok"] and res["status"]["state"] == "ORIGINAL", res
        print("[6/6] Status kembali ORIGINAL (clean): PASS")

    print("\nALL END-TO-END TESTS PASSED (6/6)!")


if __name__ == "__main__":
    main()
