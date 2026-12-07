#!/usr/bin/env python3
"""
Core patch & rollback engine for Warriors Orochi 4 Ultimate Bahasa Indonesia.
Handles auto-detection, running-process guard, backup verification, dynamic XL19
text injection, 256-byte append-to-end patching, and byte-exact rollback.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from patcher.kt_binary import (
    MAX_SCAN_ENTRY_BYTES,
    SKIP_BINARY_MAGICS,
    IdxEntry,
    align_up,
    atomic_write_bytes,
    patch_entry_dynamic,
    peek_magic_compressed,
    read_idx,
    sha256_bytes,
    sha256_file,
)

BACKUP_DIR_NAME = "_wo4u_id_backup"

ProgressCallback = Callable[[float, int, str], None]
LogCallback = Callable[[str], None]


class PatcherError(RuntimeError):
    """Base error for patcher operations."""
    exit_code: int = 1


class AlreadyPatchedError(PatcherError):
    exit_code: int = 2


class GameRunningError(PatcherError):
    exit_code: int = 3


class RollbackError(PatcherError):
    exit_code: int = 4


def _atomic_write_json(target: Path, obj: Any) -> None:
    raw = json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")
    atomic_write_bytes(target, raw)


def resolve_default_translations_path() -> Path:
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(getattr(sys, "_MEIPASS")) / "data" / "translations_id.json")
    exe_dir = Path(sys.executable).resolve().parent
    candidates.append(exe_dir / "data" / "translations_id.json")
    repo_root = Path(__file__).resolve().parent.parent
    candidates.append(repo_root / "data" / "translations_id.json")
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


def validate_game_dir(game_dir: Path | str) -> dict[str, Any]:
    g = Path(game_dir)
    exe_ok = (g / "WO4.exe").is_file()
    ld_idx = (g / "LINKDATA.IDX").is_file()
    ld_bin = (g / "LINKDATA.BIN").is_file()
    dl_idx = (g / "tmp" / "dlc" / "DLINKDATA_U.IDX").is_file()
    dl_bin = (g / "tmp" / "dlc" / "DLINKDATA_U.BIN").is_file()
    dlc_dir = g / "tmp" / "dlc"
    loose_bins: list[Path] = []
    if dlc_dir.is_dir():
        loose_bins = sorted(
            p for p in dlc_dir.glob("*.bin")
            if p.is_file() and p.name.upper() != "DLINKDATA_U.BIN"
        )
    valid = exe_ok and ld_idx and ld_bin
    return {
        "valid": valid,
        "game_dir": str(g),
        "wo4_exe": exe_ok,
        "linkdata_ok": ld_idx and ld_bin,
        "dlinkdata_u_ok": dl_idx and dl_bin,
        "loose_dlc_count": len(loose_bins),
    }


def _parse_steam_library_folders() -> list[Path]:
    paths: list[Path] = []
    vdf_candidates = [
        Path(r"C:\Program Files (x86)\Steam\steamapps\libraryfolders.vdf"),
        Path(r"C:\Program Files\Steam\steamapps\libraryfolders.vdf"),
    ]
    for vdf in vdf_candidates:
        if not vdf.is_file():
            continue
        try:
            text = vdf.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                lib = Path(m.group(1).replace("\\\\", "\\"))
                paths.append(lib / "steamapps" / "common" / "WARRIORS OROCHI 4")
                paths.append(lib / "steamapps" / "common" / "WARRIORS OROCHI 4 Ultimate")
        except Exception:
            pass
    return paths


def detect_game_dirs() -> list[Path]:
    raw_candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        raw_candidates.append(Path(sys.executable).resolve().parent)
    raw_candidates.append(Path.cwd())
    raw_candidates.extend(_parse_steam_library_folders())

    for drive in ("C", "D", "E", "F", "G"):
        for folder_name in ("WARRIORS OROCHI 4", "WARRIORS OROCHI 4 Ultimate", "WARRIORS OROCHI 4 Ultimate Deluxe Edition"):
            raw_candidates.append(Path(f"{drive}:\\{folder_name}"))
            raw_candidates.append(Path(f"{drive}:\\Games\\{folder_name}"))
            raw_candidates.append(Path(f"{drive}:\\SteamLibrary\\steamapps\\common\\{folder_name}"))
    raw_candidates.append(Path(r"C:\Program Files (x86)\Steam\steamapps\common\WARRIORS OROCHI 4"))
    raw_candidates.append(Path(r"C:\Program Files (x86)\Steam\steamapps\common\WARRIORS OROCHI 4 Ultimate"))

    seen: set[str] = set()
    valid_dirs: list[Path] = []
    for p in raw_candidates:
        try:
            rp = str(p.resolve()).lower()
        except Exception:
            continue
        if rp in seen:
            continue
        seen.add(rp)
        if validate_game_dir(p)["valid"]:
            valid_dirs.append(p.resolve())
    return valid_dirs


def is_wo4_running() -> bool:
    if os.name != "nt":
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq WO4.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=creationflags,
        )
        out = (res.stdout or "").lower()
        return '"wo4.exe"' in out or "wo4.exe," in out
    except Exception:
        return False


def load_translations_dictionary(translations_path: Path) -> tuple[dict[str, Any], dict[str, str]]:
    if not translations_path.is_file():
        raise FileNotFoundError(f"Kamus terjemahan tidak ditemukan: {translations_path}")
    doc = json.loads(translations_path.read_text(encoding="utf-8"))
    meta = doc.get("meta", {})
    trans = doc.get("translations", {})
    if not isinstance(trans, dict) or not trans:
        raise ValueError("Format translations_id.json tidak valid atau kosong")
    clean_trans = {
        str(k): str(v)
        for k, v in trans.items()
        if isinstance(k, str) and isinstance(v, str) and v != "" and v != k
    }
    return meta, clean_trans


def get_status(game_dir: Path | str) -> dict[str, Any]:
    g = Path(game_dir)
    val = validate_game_dir(g)
    if not val["valid"]:
        return {
            "state": "INVALID_DIR",
            "label": "Folder Tidak Valid",
            "version": None,
            "wo4_running": is_wo4_running(),
            "validation": val,
            "archives": {},
            "dlc_count": 0,
            "backup_exists": False,
        }

    backup_dir = g / BACKUP_DIR_NAME
    bm_path = backup_dir / "backup_manifest.json"
    if not bm_path.is_file():
        return {
            "state": "ORIGINAL",
            "label": "Original (Belum Terpasang)",
            "version": None,
            "wo4_running": is_wo4_running(),
            "validation": val,
            "archives": {},
            "dlc_count": val["loose_dlc_count"],
            "backup_exists": False,
        }

    bm = json.loads(bm_path.read_text(encoding="utf-8"))
    bm_state = bm.get("state", "unknown")
    arch_checks: dict[str, Any] = {}
    all_clean = True
    all_match_post = True

    for name, ai in bm.get("archives", {}).items():
        bin_p = g / ai["bin_rel"]
        idx_p = g / ai["idx_rel"]
        cur_bin_sz = bin_p.stat().st_size if bin_p.is_file() else -1
        cur_idx_sha = sha256_file(idx_p) if idx_p.is_file() else ""
        clean = (cur_bin_sz == ai["orig_bin_size"]) and (cur_idx_sha == ai["orig_idx_sha256"])
        post_ok = (
            cur_bin_sz == ai.get("post_apply_bin_size")
            and cur_idx_sha == ai.get("post_apply_idx_sha256")
        )
        if not clean:
            all_clean = False
        if not post_ok:
            all_match_post = False
        arch_checks[name] = {
            "clean": clean,
            "post_apply_ok": post_ok,
            "cur_bin_size": cur_bin_sz,
            "orig_bin_size": ai["orig_bin_size"],
            "patched_entry_count": len(ai.get("patched_entries", [])),
        }

    if bm_state == "applied":
        state = "APPLIED" if all_match_post else "MISMATCH"
        ver = bm.get("version", "1.0.0")
        label = f"Terpasang v{ver}" if state == "APPLIED" else "Terpasang (Perubahan Eksternal Terdeteksi)"
    elif bm_state == "rolled_back" and all_clean:
        state = "ORIGINAL"
        ver = None
        label = "Original (Rollback Terverifikasi)"
    else:
        state = "MISMATCH"
        ver = bm.get("version")
        label = f"Status Tidak Konsisten ({bm_state})"

    return {
        "state": state,
        "label": label,
        "version": ver,
        "wo4_running": is_wo4_running(),
        "validation": val,
        "archives": arch_checks,
        "dlc_count": len(bm.get("dlc_files", [])),
        "backup_exists": True,
        "backup_manifest": bm,
    }


def _scan_and_patch_archive(
    arch_name: str,
    idx_rel: str,
    bin_rel: str,
    game_dir: Path,
    translations: dict[str, str],
    skip_indices: set[int] | None,
    log: LogCallback,
) -> tuple[list[dict[str, Any]], int, int]:
    idx_path = game_dir / idx_rel
    bin_path = game_dir / bin_rel
    entries: list[IdxEntry] = read_idx(idx_path)

    total_replaced = 0
    total_tables = 0
    patched_items: list[dict[str, Any]] = []

    with open(bin_path, "rb") as bf:
        for e in entries:
            if skip_indices and e.index in skip_indices:
                continue
            if e.comp_size == 0 or e.uncomp_size > MAX_SCAN_ENTRY_BYTES:
                continue

            if e.is_compressed == 0:
                bf.seek(e.offset)
                h4 = bf.read(4)
                if h4 in SKIP_BINARY_MAGICS:
                    continue
                bf.seek(e.offset)
                raw_entry = bf.read(e.comp_size)
            else:
                h4 = peek_magic_compressed(bf, e.offset, e.comp_size)
                if h4 in SKIP_BINARY_MAGICS:
                    continue
                bf.seek(e.offset)
                raw_entry = bf.read(e.comp_size)

            res = patch_entry_dynamic(raw_entry, translations, is_idx_compressed=e.is_compressed)
            if res is None:
                continue
            repacked_bytes, uncomp_sz, rep_cnt, tbl_cnt = res
            total_replaced += rep_cnt
            total_tables += tbl_cnt
            patched_items.append({
                "archive": arch_name,
                "idx_rel": idx_rel,
                "bin_rel": bin_rel,
                "entry_index": e.index,
                "orig_record": [e.offset, e.uncomp_size, e.comp_size, e.is_compressed],
                "payload_bytes": repacked_bytes,
                "uncomp_size": uncomp_sz,
                "comp_size": len(repacked_bytes),
                "is_compressed": e.is_compressed,
                "payload_sha256": sha256_bytes(repacked_bytes),
                "replaced_strings": rep_cnt,
            })

    log(
        f"[{arch_name}] Ditemukan {len(patched_items)} entri teks EN "
        f"({total_tables} tabel XL19, {total_replaced:,} string diterjemahkan)."
    )
    return patched_items, total_replaced, total_tables


def install_patch(
    game_dir: Path | str,
    translations_path: Path | str | None = None,
    progress_cb: ProgressCallback | None = None,
    log_cb: LogCallback | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    def emit_prog(pct: float, stage: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, stage, msg)

    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    g = Path(game_dir).resolve()
    t_path = Path(translations_path) if translations_path else resolve_default_translations_path()

    emit_prog(2.0, 0, "Memeriksa folder game & proses aktif...")
    val = validate_game_dir(g)
    if not val["valid"]:
        raise PatcherError(f"Folder game tidak valid: {g} (pastikan WO4.exe, LINKDATA.IDX, dan LINKDATA.BIN ada).")

    if is_wo4_running():
        raise GameRunningError("WO4.exe masih berjalan! Tutup game terlebih dahulu sebelum memasang patch.")

    status = get_status(g)
    if status["state"] == "APPLIED":
        raise AlreadyPatchedError(
            f"Patch sudah terpasang (v{status.get('version')}). Jalankan Rollback terlebih dahulu sebelum install ulang."
        )
    if status["state"] == "MISMATCH":
        raise PatcherError(
            "Terdeteksi backup sebelumnya yang tidak konsisten. Jalankan Rollback terlebih dahulu untuk memulihkan kondisi bersih."
        )

    meta, translations = load_translations_dictionary(t_path)
    version = str(meta.get("version", "1.0.0"))
    log(f"Kamus dimuat: v{version} ({len(translations):,} string terjemahan aktif).")

    backup_dir = g / BACKUP_DIR_NAME
    files_backup_dir = backup_dir / "files"
    bm_path = backup_dir / "backup_manifest.json"

    # Determine superseded indices in LINKDATA if DLINKDATA_U exists
    dlink_non_empty: set[int] = set()
    has_dlink = val["dlinkdata_u_ok"]
    if has_dlink:
        for de in read_idx(g / "tmp" / "dlc" / "DLINKDATA_U.IDX"):
            if de.comp_size > 0:
                dlink_non_empty.add(de.index)

    # Scan DLINKDATA_U, LINKDATA, and loose tmp\dlc\*.bin
    all_archive_groups: list[tuple[str, str, str, list[dict[str, Any]]]] = []
    total_replaced = 0
    total_tables = 0

    if has_dlink:
        emit_prog(12.0, 1, "Memindai & memproses XL19 pada DLINKDATA_U.BIN...")
        p_dlink, r_cnt, t_cnt = _scan_and_patch_archive(
            "DLINKDATA_U",
            r"tmp\dlc\DLINKDATA_U.IDX",
            r"tmp\dlc\DLINKDATA_U.BIN",
            g,
            translations,
            skip_indices=None,
            log=log,
        )
        if p_dlink:
            all_archive_groups.append(("DLINKDATA_U", r"tmp\dlc\DLINKDATA_U.IDX", r"tmp\dlc\DLINKDATA_U.BIN", p_dlink))
        total_replaced += r_cnt
        total_tables += t_cnt
    else:
        log("[INFO] DLINKDATA_U tidak ditemukan; melanjutkan mode base game (LINKDATA).")

    emit_prog(35.0, 1, "Memindai & memproses XL19 pada LINKDATA.BIN...")
    p_link, r_cnt, t_cnt = _scan_and_patch_archive(
        "LINKDATA",
        "LINKDATA.IDX",
        "LINKDATA.BIN",
        g,
        translations,
        skip_indices=dlink_non_empty,
        log=log,
    )
    if p_link:
        all_archive_groups.append(("LINKDATA", "LINKDATA.IDX", "LINKDATA.BIN", p_link))
    total_replaced += r_cnt
    total_tables += t_cnt

    emit_prog(55.0, 2, "Memindai file DLC lepas di tmp\\dlc\\...")
    dlc_dir = g / "tmp" / "dlc"
    dlc_patches: list[dict[str, Any]] = []
    if dlc_dir.is_dir():
        loose_bins = sorted(
            p for p in dlc_dir.glob("*.bin")
            if p.is_file() and p.name.upper() != "DLINKDATA_U.BIN"
        )
        dlc_rep = 0
        dlc_tbl = 0
        for p in loose_bins:
            if p.stat().st_size > MAX_SCAN_ENTRY_BYTES:
                continue
            raw_b = p.read_bytes()
            if raw_b[:4] in SKIP_BINARY_MAGICS:
                continue
            res = patch_entry_dynamic(raw_b, translations, is_idx_compressed=0)
            if res is None:
                continue
            repacked_b, _usz, rc, tc = res
            dlc_rep += rc
            dlc_tbl += tc
            dlc_patches.append({
                "target_rel": f"tmp\\dlc\\{p.name}",
                "target_path": p,
                "payload_bytes": repacked_b,
                "payload_sha256": sha256_bytes(repacked_b),
                "replaced_strings": rc,
            })
        total_replaced += dlc_rep
        total_tables += dlc_tbl
        log(f"[DLC_LOOSE] Ditemukan {len(dlc_patches)} file DLC dengan teks EN ({dlc_tbl} tabel XL19, {dlc_rep:,} string).")
    else:
        log("[INFO] Folder tmp\\dlc tidak ditemukan; melewati pemindaian DLC lepas.")

    if not all_archive_groups and not dlc_patches:
        raise PatcherError("Tidak ditemukan tabel teks bahasa Inggris yang cocok untuk di-patch di folder ini.")

    if dry_run:
        emit_prog(100.0, 3, "Dry-run selesai (tidak ada file game diubah).")
        return {
            "dry_run": True,
            "version": version,
            "archives": len(all_archive_groups),
            "archive_entries": sum(len(x[3]) for x in all_archive_groups),
            "dlc_files": len(dlc_patches),
            "total_tables": total_tables,
            "total_replaced": total_replaced,
        }

    # Backup originals BEFORE touching any game file
    emit_prog(68.0, 3, "Membuat backup .IDX, ukuran .BIN, dan file DLC asli...")
    files_backup_dir.mkdir(parents=True, exist_ok=True)
    backup_archives: dict[str, Any] = {}

    standard_targets = [("LINKDATA", "LINKDATA.IDX", "LINKDATA.BIN")]
    if has_dlink:
        standard_targets.append(("DLINKDATA_U", r"tmp\dlc\DLINKDATA_U.IDX", r"tmp\dlc\DLINKDATA_U.BIN"))

    for arch_name, idx_rel, bin_rel in standard_targets:
        idx_p = g / idx_rel
        bin_p = g / bin_rel
        dst_idx = files_backup_dir / idx_rel
        dst_idx.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(idx_p, dst_idx)
        orig_sha = sha256_file(idx_p)
        if sha256_file(dst_idx) != orig_sha:
            raise IOError(f"Verifikasi backup gagal untuk {idx_p}")
        backup_archives[arch_name] = {
            "idx_rel": idx_rel,
            "bin_rel": bin_rel,
            "orig_bin_size": bin_p.stat().st_size,
            "orig_idx_size": idx_p.stat().st_size,
            "orig_idx_sha256": orig_sha,
            "backup_idx_rel": idx_rel,
            "patched_entries": [],
        }

    backup_dlc: list[dict[str, Any]] = []
    for dp in dlc_patches:
        t_path: Path = dp["target_path"]
        dst_dlc = files_backup_dir / dp["target_rel"]
        dst_dlc.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(t_path, dst_dlc)
        orig_sha = sha256_file(t_path)
        if sha256_file(dst_dlc) != orig_sha:
            raise IOError(f"Verifikasi backup DLC gagal untuk {t_path}")
        backup_dlc.append({
            "target_rel": dp["target_rel"],
            "orig_size": t_path.stat().st_size,
            "orig_sha256": orig_sha,
            "backup_rel": dp["target_rel"],
        })

    bm_doc: dict[str, Any] = {
        "state": "backing_up",
        "mode": "append",
        "version": version,
        "patch_name": f"wo4u_id_v{version}",
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "game_dir": str(g),
        "archives": backup_archives,
        "dlc_files": backup_dlc,
    }
    _atomic_write_json(bm_path, bm_doc)
    log(f"Backup aman tersimpan di {backup_dir}")

    # Append repacked entries (256-byte aligned) to .BIN EOF and update .IDX
    emit_prog(80.0, 3, "Menulis payload (append 256-byte aligned) ke .BIN & .IDX...")
    for arch_name, idx_rel, bin_rel, patches in all_archive_groups:
        bin_p = g / bin_rel
        idx_p = g / idx_rel
        idx_buf = bytearray(idx_p.read_bytes())

        with open(bin_p, "r+b") as bf:
            bf.seek(0, os.SEEK_END)
            cur_pos = bf.tell()
            pre_pad = align_up(cur_pos, 256) - cur_pos
            if pre_pad > 0:
                bf.write(b"\x00" * pre_pad)
                cur_pos += pre_pad

            for p in patches:
                ei = int(p["entry_index"])
                payload_bytes: bytes = p["payload_bytes"]
                new_offset = cur_pos
                assert new_offset % 256 == 0
                bf.write(payload_bytes)
                post_pad = align_up(len(payload_bytes), 256) - len(payload_bytes)
                if post_pad > 0:
                    bf.write(b"\x00" * post_pad)
                cur_pos += len(payload_bytes) + post_pad

                new_rec = [new_offset, int(p["uncomp_size"]), int(p["comp_size"]), int(p["is_compressed"])]
                struct.pack_into("<4Q", idx_buf, ei * 32, *new_rec)
                backup_archives[arch_name]["patched_entries"].append({
                    "entry_index": ei,
                    "orig_record": p["orig_record"],
                    "new_record": new_rec,
                    "payload_sha256": p["payload_sha256"],
                })

            bf.flush()
            os.fsync(bf.fileno())

        atomic_write_bytes(idx_p, bytes(idx_buf))

        # Readback verification on every appended archive entry
        with open(bin_p, "rb") as vf:
            for pe in backup_archives[arch_name]["patched_entries"]:
                off, _, csz, _ = pe["new_record"]
                vf.seek(off)
                if sha256_bytes(vf.read(csz)) != pe["payload_sha256"]:
                    raise IOError(f"Verifikasi baca-ulang gagal untuk {arch_name} entry[{pe['entry_index']}]")

        backup_archives[arch_name]["post_apply_bin_size"] = bin_p.stat().st_size
        backup_archives[arch_name]["post_apply_idx_sha256"] = sha256_file(idx_p)
        log(
            f"[{arch_name}] Selesai: {backup_archives[arch_name]['orig_bin_size']:,} B -> "
            f"{backup_archives[arch_name]['post_apply_bin_size']:,} B "
            f"({len(patches)} entri di-append)."
        )

    emit_prog(93.0, 3, "Menulis file DLC lepas terjemahan...")
    for dp in dlc_patches:
        atomic_write_bytes(dp["target_path"], dp["payload_bytes"])
        if sha256_file(dp["target_path"]) != dp["payload_sha256"]:
            raise IOError(f"Verifikasi SHA-256 DLC gagal: {dp['target_rel']}")

    bm_doc["state"] = "applied"
    bm_doc["applied_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    bm_doc["total_replaced_strings"] = total_replaced
    bm_doc["total_patched_tables"] = total_tables
    _atomic_write_json(bm_path, bm_doc)

    emit_prog(100.0, 3, f"Patch v{version} berhasil dipasang!")
    log(
        f"[SUKSES] Patch v{version} terpasang: {total_replaced:,} string ({total_tables} tabel XL19), "
        f"{sum(len(x[3]) for x in all_archive_groups)} entri arsip, {len(dlc_patches)} file DLC."
    )
    return {
        "dry_run": False,
        "version": version,
        "archive_entries": sum(len(x[3]) for x in all_archive_groups),
        "dlc_files": len(dlc_patches),
        "total_tables": total_tables,
        "total_replaced": total_replaced,
    }


def rollback_patch(
    game_dir: Path | str,
    progress_cb: ProgressCallback | None = None,
    log_cb: LogCallback | None = None,
) -> dict[str, Any]:
    def emit_prog(pct: float, stage: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, stage, msg)

    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)

    g = Path(game_dir).resolve()
    emit_prog(5.0, 0, "Memeriksa backup & status WO4.exe...")
    if is_wo4_running():
        raise GameRunningError("WO4.exe masih berjalan! Tutup game terlebih dahulu sebelum melakukan rollback.")

    backup_dir = g / BACKUP_DIR_NAME
    bm_path = backup_dir / "backup_manifest.json"
    if not bm_path.is_file():
        raise RollbackError(f"Backup tidak ditemukan di {backup_dir}; game belum pernah di-patch dengan patcher ini.")

    bm = json.loads(bm_path.read_text(encoding="utf-8"))
    files_backup_dir = backup_dir / "files"

    archives = bm.get("archives", {})
    total_steps = max(1, len(archives) + len(bm.get("dlc_files", [])))
    done = 0

    for arch_name, ai in archives.items():
        emit_prog(15.0 + 60.0 * (done / total_steps), 3, f"Memulihkan {arch_name} (.IDX & truncate .BIN)...")
        bak_idx = files_backup_dir / ai["backup_idx_rel"]
        idx_p = g / ai["idx_rel"]
        bin_p = g / ai["bin_rel"]

        if not bak_idx.is_file():
            raise RollbackError(f"File backup IDX hilang: {bak_idx}")
        idx_bytes = bak_idx.read_bytes()
        if sha256_bytes(idx_bytes) != ai["orig_idx_sha256"]:
            raise RollbackError(f"Checksum backup IDX rusak untuk {arch_name}")

        atomic_write_bytes(idx_p, idx_bytes)
        with open(bin_p, "r+b") as bf:
            bf.truncate(int(ai["orig_bin_size"]))
            bf.flush()
            os.fsync(bf.fileno())

        cur_sz = bin_p.stat().st_size
        cur_sha = sha256_file(idx_p)
        if cur_sz != ai["orig_bin_size"] or cur_sha != ai["orig_idx_sha256"]:
            raise RollbackError(f"Verifikasi rollback gagal untuk {arch_name}")

        log(f"[{arch_name}] Dipulihkan ke ukuran asli {cur_sz:,} B (IDX SHA-256 cocok 100%).")
        done += 1

    for di in bm.get("dlc_files", []):
        emit_prog(15.0 + 60.0 * (done / total_steps), 3, f"Memulihkan {di['target_rel']}...")
        bak_dlc = files_backup_dir / di["backup_rel"]
        dst_dlc = g / di["target_rel"]
        if not bak_dlc.is_file():
            raise RollbackError(f"File backup DLC hilang: {bak_dlc}")
        dlc_bytes = bak_dlc.read_bytes()
        if sha256_bytes(dlc_bytes) != di["orig_sha256"]:
            raise RollbackError(f"Checksum backup DLC rusak: {di['target_rel']}")
        atomic_write_bytes(dst_dlc, dlc_bytes)
        if sha256_file(dst_dlc) != di["orig_sha256"] or dst_dlc.stat().st_size != di["orig_size"]:
            raise RollbackError(f"Verifikasi rollback DLC gagal: {di['target_rel']}")
        done += 1

    log(f"[DLC_LOOSE] {len(bm.get('dlc_files', []))} file DLC dipulihkan & diverifikasi SHA-256 100%.")

    bm["state"] = "rolled_back"
    bm["rolled_back_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    _atomic_write_json(bm_path, bm)

    emit_prog(100.0, 0, "Rollback selesai! Semua file kembali 100% original.")
    log("[SUKSES] Rollback selesai. Ukuran file .BIN & checksum SHA-256 .IDX/DLC identik 100%.")
    return {
        "archives_restored": len(archives),
        "dlc_restored": len(bm.get("dlc_files", [])),
    }
