#!/usr/bin/env python3
"""
Self-contained Koei Tecmo binary format & XL19 dynamic text patcher for
Warriors Orochi 4 Ultimate (PC). Zero external dependencies (Python stdlib only).
"""

from __future__ import annotations

import hashlib
import os
import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VALID_CHUNK_SIZES = (0x10000, 0x20000, 0x40000, 0x80000, 0x100000)
MAX_SCAN_ENTRY_BYTES = 5_000_000

XL19_TYPE_SIZES = {
    0: 4,  # uint32 relative string offset (relative to header_size)
    1: 4,  # uint32
    2: 2,  # uint16
    3: 1,  # uint8
    4: 4,  # int32
    5: 2,  # int16
    6: 1,  # int8
    7: 4,  # float32
}

XL19_TYPE_STRUCT = {
    0: "<I",
    1: "<I",
    2: "<H",
    3: "<B",
    4: "<i",
    5: "<h",
    6: "<b",
    7: "<f",
}

SKIP_BINARY_MAGICS = (
    b"GT1G",
    b"KTSR",
    b"KTSC",
    b"_S2G",
    b"ME1G",
    b"MDLK",
    b"DJBO",
    b"OFNI",
    b"G1M_",
    b"G1A_",
    b"G1T_",
    b"AXEF",
)

ESC_RE = re.compile(r"\x1b(?:[ACSPN][0-9A-Za-z]|R)")
FMT_RE = re.compile(r"%(?:[0-9.\-+#]*[sdifuxXc%]|\([a-zA-Z0-9_]+\)[sd])")
_CLASSIFY_ESC_RE = re.compile(r"\x1b[A-Za-z][A-Za-z0-9]?")
_HIRAGANA_KATAKANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_CJK_IDEO_RE = re.compile(r"[\u4e00-\u9fff]")
_ASCII_WORD_RE = re.compile(r"[A-Za-z]{2,}")


@dataclass(frozen=True)
class IdxEntry:
    index: int
    offset: int
    uncomp_size: int
    comp_size: int
    is_compressed: int


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def align_up(value: int, align: int) -> int:
    return (value + align - 1) & ~(align - 1)


def atomic_write_bytes(target: Path, data: bytes) -> None:
    tmp = target.with_name(target.name + ".tmp_wo4u")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)


def read_idx(idx_path: Path | str) -> list[IdxEntry]:
    raw = Path(idx_path).read_bytes()
    if len(raw) % 32 != 0:
        raise ValueError(f"Ukuran file IDX bukan kelipatan 32 byte: {idx_path} ({len(raw)} B)")
    count = len(raw) // 32
    entries: list[IdxEntry] = []
    for i in range(count):
        off, usz, csz, isc = struct.unpack_from("<4Q", raw, i * 32)
        entries.append(IdxEntry(i, off, usz, csz, isc))
    return entries


def is_kt_chunk_header(buf: bytes) -> bool:
    if len(buf) < 16:
        return False
    ch_sz, nc, tusz = struct.unpack_from("<3I", buf, 0)
    if ch_sz not in VALID_CHUNK_SIZES:
        return False
    if not (1 <= nc <= 50000) or tusz == 0:
        return False
    h_end = align_up(12 + 4 * nc, 0x80)
    if h_end > len(buf):
        return False
    expected_nc = (tusz + ch_sz - 1) // ch_sz
    if nc != expected_nc:
        return False
    return True


def inspect_kt_chunk_header(buf: bytes) -> tuple[int, int, int, tuple[int, ...]]:
    ch_sz, nc, tusz = struct.unpack_from("<3I", buf, 0)
    csizes = struct.unpack_from(f"<{nc}I", buf, 12)
    return ch_sz, nc, tusz, csizes


def peek_magic_compressed(bf, off: int, comp_size: int) -> bytes:
    bf.seek(off)
    hdr12 = bf.read(12)
    if len(hdr12) < 12:
        return b""
    ch_sz, nc, tusz = struct.unpack_from("<3I", hdr12, 0)
    if ch_sz not in VALID_CHUNK_SIZES or nc == 0 or nc > 50000:
        return b""
    h_end = align_up(12 + 4 * nc, 0x80)
    if h_end >= comp_size:
        return b""
    bf.seek(off + 12)
    c0_sz = struct.unpack_from("<I", bf.read(4), 0)[0]
    exp0 = min(ch_sz, tusz)
    bf.seek(off + h_end)
    if c0_sz == exp0:
        return bf.read(4)
    sample = bf.read(min(512, c0_sz))
    if len(sample) < 6:
        return b""
    try:
        return zlib.decompressobj().decompress(sample[4:], 16)[:4]
    except Exception:
        return b""


def decompress_kt_chunks(data: bytes) -> tuple[bytes, dict[str, Any]]:
    ch_sz, nc, tusz, csizes = inspect_kt_chunk_header(data)
    pos = align_up(12 + 4 * nc, 0x80)
    out = bytearray()

    for i, c_len in enumerate(csizes):
        exp = min(ch_sz, tusz - i * ch_sz)
        if pos + c_len > len(data):
            raise ValueError(f"Chunk {i} melebihi buffer: pos=0x{pos:x}, c_len={c_len}")
        if c_len == exp:
            out.extend(data[pos : pos + c_len])
        else:
            if c_len < 6:
                raise ValueError(f"Chunk terkompresi {i} terlalu kecil: {c_len}")
            ilen = struct.unpack_from("<I", data, pos)[0]
            if 4 + ilen > c_len:
                raise ValueError(f"Chunk {i} panjang inner {ilen} > c_len {c_len}")
            dec = zlib.decompress(data[pos + 4 : pos + 4 + ilen])
            if len(dec) != exp:
                raise ValueError(f"Chunk {i} panjang dekompresi {len(dec)} != {exp}")
            out.extend(dec)
        pos += align_up(c_len, 0x80)

    if len(out) != tusz:
        raise ValueError(f"Total dekompresi {len(out)} != header {tusz}")

    meta = {
        "chunk_size": ch_sz,
        "num_chunks": nc,
        "uncomp_size": tusz,
    }
    return bytes(out), meta


def compress_kt_chunks(data: bytes, chunk_size: int = 0x10000, level: int = 9) -> bytes:
    tusz = len(data)
    if tusz == 0:
        raise ValueError("Tidak dapat mengompres payload kosong")
    chunks = [data[i : i + chunk_size] for i in range(0, tusz, chunk_size)]
    nc = len(chunks)
    encoded: list[bytes] = []
    csizes: list[int] = []

    for ch in chunks:
        z = zlib.compress(ch, level)
        if len(z) + 4 < len(ch):
            blob = struct.pack("<I", len(z)) + z
        else:
            blob = ch
        encoded.append(blob)
        csizes.append(len(blob))

    hdr = bytearray(struct.pack("<3I", chunk_size, nc, tusz))
    for cs in csizes:
        hdr.extend(struct.pack("<I", cs))
    hdr.extend(b"\x00" * (align_up(len(hdr), 0x80) - len(hdr)))

    out = bytearray(hdr)
    for blob in encoded:
        out.extend(blob)
        out.extend(b"\x00" * (align_up(len(blob), 0x80) - len(blob)))
    return bytes(out)


def is_kt_container(buf: bytes) -> bool:
    if len(buf) < 12:
        return False
    cnt = struct.unpack_from("<I", buf, 0)[0]
    if not (1 <= cnt <= 5000):
        return False
    table_end = 4 + cnt * 8
    if table_end > len(buf):
        return False
    prev_end = table_end
    first_off = struct.unpack_from("<I", buf, 4)[0]
    if first_off != table_end:
        return False
    for j in range(cnt):
        so, ss = struct.unpack_from("<2I", buf, 4 + j * 8)
        if so < prev_end or so + ss > len(buf):
            return False
        prev_end = so + ss
    return True


def unpack_kt_container(buf: bytes) -> tuple[list[bytes], dict[str, Any]]:
    cnt = struct.unpack_from("<I", buf, 0)[0]
    offsets: list[int] = []
    sizes: list[int] = []
    subfiles: list[bytes] = []

    for j in range(cnt):
        so, ss = struct.unpack_from("<2I", buf, 4 + j * 8)
        offsets.append(so)
        sizes.append(ss)
        subfiles.append(buf[so : so + ss])

    trailing_pad = (len(buf) - (offsets[-1] + sizes[-1])) if cnt > 0 else 0
    return subfiles, {"count": cnt, "trailing_pad": trailing_pad}


def repack_kt_container(
    subfiles: list[bytes],
    align: int = 4,
    trailing_pad_len: int | None = None,
) -> bytes:
    cnt = len(subfiles)
    pos = 4 + cnt * 8
    header_entries: list[tuple[int, int]] = []
    body = bytearray()

    for idx, sf in enumerate(subfiles):
        so = pos
        ss = len(sf)
        header_entries.append((so, ss))
        body.extend(sf)
        pos += ss
        if idx + 1 < cnt:
            pad_len = align_up(pos, align) - pos
            body.extend(b"\x00" * pad_len)
            pos += pad_len
        else:
            if trailing_pad_len is not None:
                body.extend(b"\x00" * trailing_pad_len)
                pos += trailing_pad_len
            else:
                pad_len = align_up(pos, align) - pos
                body.extend(b"\x00" * pad_len)
                pos += pad_len

    hdr = bytearray(struct.pack("<I", cnt))
    for so, ss in header_entries:
        hdr.extend(struct.pack("<2I", so, ss))
    return bytes(hdr) + bytes(body)


def is_xl19(buf: bytes) -> bool:
    if len(buf) < 20 or buf[:4] != b"XL\x13\x00":
        return False
    _, ncols, rows, rsz, hsz = struct.unpack_from("<HHHHI", buf, 4)
    if ncols == 0 or hsz != 16 + align_up(ncols, 4):
        return False
    if hsz > len(buf):
        return False
    col_types = buf[16 : 16 + ncols]
    expected_rsz = 0
    for ct in col_types:
        if ct not in XL19_TYPE_SIZES:
            return False
        expected_rsz += XL19_TYPE_SIZES[ct]
    if expected_rsz != rsz:
        return False
    if hsz + rows * rsz > len(buf):
        return False
    return True


def unpack_xl19(buf: bytes) -> dict[str, Any]:
    if not is_xl19(buf):
        raise ValueError("Buffer bukan tabel XL19 yang valid")
    size_low16, ncols, rows, rsz, hsz = struct.unpack_from("<HHHHI", buf, 4)
    col_types = list(buf[16 : 16 + ncols])
    col_pad = buf[16 + ncols : hsz]

    col_offs: list[int] = []
    cur = 0
    for ct in col_types:
        col_offs.append(cur)
        cur += XL19_TYPE_SIZES[ct]

    table_end = hsz + rows * rsz
    ptrs_seen: list[int] = []

    parsed_rows: list[list[Any]] = []
    for r in range(rows):
        rb = hsz + r * rsz
        row_vals: list[Any] = []
        for ci, ct in enumerate(col_types):
            cell_off = rb + col_offs[ci]
            if ct == 0:
                rel_ptr = struct.unpack_from("<I", buf, cell_off)[0]
                if rel_ptr == 0 or rel_ptr == 0xFFFFFFFF:
                    row_vals.append({"sentinel": rel_ptr})
                else:
                    abs_ptr = hsz + rel_ptr
                    if abs_ptr < table_end or abs_ptr >= len(buf):
                        raise ValueError(f"Row {r} col {ci} string ptr di luar batas: 0x{abs_ptr:x}")
                    end_p = buf.find(b"\x00", abs_ptr)
                    if end_p == -1:
                        raise ValueError(f"Row {r} col {ci} string tanpa null terminator")
                    raw_s = buf[abs_ptr:end_p]
                    ptrs_seen.append(abs_ptr)
                    try:
                        row_vals.append(raw_s.decode("utf-8"))
                    except UnicodeDecodeError:
                        row_vals.append({"raw_hex": raw_s.hex()})
            elif ct == 7:
                raw4 = buf[cell_off : cell_off + 4]
                row_vals.append({"f32_hex": raw4.hex()})
            else:
                val = struct.unpack_from(XL19_TYPE_STRUCT[ct], buf, cell_off)[0]
                row_vals.append(val)
        parsed_rows.append(row_vals)

    pool_pos = table_end
    for ap in sorted(set(ptrs_seen)):
        if ap != pool_pos:
            break
        end_p = buf.find(b"\x00", ap)
        pool_pos = end_p + 1
    trailing_bytes = buf[pool_pos:]

    return {
        "num_cols": ncols,
        "row_count": rows,
        "row_size": rsz,
        "header_size": hsz,
        "col_types": col_types,
        "col_pad_hex": col_pad.hex(),
        "size_low16_orig": size_low16,
        "trailing_hex": trailing_bytes.hex(),
        "rows": parsed_rows,
    }


def repack_xl19(doc: dict[str, Any]) -> bytes:
    ncols = int(doc["num_cols"])
    rows = int(doc["row_count"])
    rsz = int(doc["row_size"])
    hsz = int(doc["header_size"])
    col_types: list[int] = list(doc["col_types"])
    col_pad = bytes.fromhex(doc["col_pad_hex"])
    trailing = bytes.fromhex(doc.get("trailing_hex", ""))
    parsed_rows = doc["rows"]

    row_table = bytearray(rows * rsz)
    string_pool = bytearray()
    pool_base_rel = rows * rsz

    col_offs: list[int] = []
    cur = 0
    for ct in col_types:
        col_offs.append(cur)
        cur += XL19_TYPE_SIZES[ct]

    for r_idx, cols in enumerate(parsed_rows):
        rb = r_idx * rsz
        for ci, ct in enumerate(col_types):
            val = cols[ci]
            cell_off = rb + col_offs[ci]
            if ct == 0:
                if isinstance(val, dict) and "sentinel" in val:
                    struct.pack_into("<I", row_table, cell_off, int(val["sentinel"]))
                else:
                    if isinstance(val, dict) and "raw_hex" in val:
                        raw_s = bytes.fromhex(val["raw_hex"])
                    elif isinstance(val, str):
                        raw_s = val.encode("utf-8")
                    else:
                        raise TypeError(f"Tipe sel string tidak valid pada baris {r_idx} kolom {ci}")
                    rel_ptr = pool_base_rel + len(string_pool)
                    struct.pack_into("<I", row_table, cell_off, rel_ptr)
                    string_pool.extend(raw_s)
                    string_pool.append(0)
            elif ct == 7:
                if isinstance(val, dict) and "f32_hex" in val:
                    row_table[cell_off : cell_off + 4] = bytes.fromhex(val["f32_hex"])
                else:
                    struct.pack_into("<f", row_table, cell_off, float(val))
            else:
                struct.pack_into(XL19_TYPE_STRUCT[ct], row_table, cell_off, int(val))

    total_len = hsz + len(row_table) + len(string_pool) + len(trailing)
    low16 = total_len & 0xFFFF

    header = bytearray(struct.pack("<4sHHHHI", b"XL\x13\x00", low16, ncols, rows, rsz, hsz))
    header.extend(bytes(col_types))
    header.extend(col_pad)
    assert len(header) == hsz
    return bytes(header) + bytes(row_table) + bytes(string_pool) + trailing


def classify_xl19_language(xl_doc: dict[str, Any]) -> str:
    col_types = xl_doc["col_types"]
    str_cols = [ci for ci, ct in enumerate(col_types) if ct == 0]
    if not str_cols:
        return "EMPTY"

    jp_kana = 0
    hangul = 0
    cjk_ideo = 0
    en_words = 0
    non_dummy = 0
    dummy_only = 0

    for cols in xl_doc["rows"]:
        for ci in str_cols:
            v = cols[ci]
            if not isinstance(v, str) or not v.strip():
                continue
            cleaned = _CLASSIFY_ESC_RE.sub(" ", v)
            cleaned = FMT_RE.sub(" ", cleaned)
            cleaned = cleaned.replace("#i", " ").strip()
            if not cleaned:
                continue
            if cleaned in ("DUMMY", "NO_DATA_DUMMY"):
                dummy_only += 1
                continue
            non_dummy += 1
            jp_kana += len(_HIRAGANA_KATAKANA_RE.findall(cleaned))
            hangul += len(_HANGUL_RE.findall(cleaned))
            cjk_ideo += len(_CJK_IDEO_RE.findall(cleaned))
            en_words += len(_ASCII_WORD_RE.findall(cleaned))

    if non_dummy == 0:
        return "DUMMY_ONLY" if dummy_only > 0 else "EMPTY"
    if jp_kana > 0:
        return "JP"
    if hangul > 0:
        return "KR"
    if cjk_ideo > 0:
        return "CJK"
    if en_words > 0:
        return "EN"
    return "EMPTY"


def is_tag_safe(en_text: str, id_text: str) -> bool:
    if not id_text or "\x00" in id_text:
        return False
    if ESC_RE.findall(en_text) != ESC_RE.findall(id_text):
        return False
    if FMT_RE.findall(en_text) != FMT_RE.findall(id_text):
        return False
    if en_text.count("#i") != id_text.count("#i"):
        return False
    # Verify no malformed \x1b sequence
    pos = 0
    while True:
        idx = id_text.find("\x1b", pos)
        if idx == -1:
            break
        m = ESC_RE.match(id_text, idx)
        if not m:
            return False
        pos = m.end()
    return True


def _patch_node(blob: bytes, translations: dict[str, str]) -> tuple[bytes, int, int]:
    """
    Recursively inspect blob and inject translations into English XL19 leaves only.
    Returns (patched_blob, replaced_strings_count, patched_xl19_tables_count).
    If replaced_strings_count == 0, returns (blob, 0, 0) untouched.
    """
    if is_xl19(blob):
        doc = unpack_xl19(blob)
        str_cols = [ci for ci, ct in enumerate(doc["col_types"]) if ct == 0]
        if not str_cols:
            return blob, 0, 0
        if classify_xl19_language(doc) != "EN":
            return blob, 0, 0

        replaced = 0
        for cols in doc["rows"]:
            for ci in str_cols:
                val = cols[ci]
                if not isinstance(val, str):
                    continue
                target = translations.get(val)
                if target and target != val and is_tag_safe(val, target):
                    cols[ci] = target
                    replaced += 1

        if replaced == 0:
            return blob, 0, 0

        repacked = repack_xl19(doc)
        expected_low16 = len(repacked) & 0xFFFF
        actual_low16 = struct.unpack_from("<H", repacked, 4)[0]
        if actual_low16 != expected_low16:
            raise ValueError(f"size_low16 mismatch setelah repack XL19: {actual_low16} != {expected_low16}")
        return repacked, replaced, 1

    if is_kt_chunk_header(blob):
        try:
            dec, zmeta = decompress_kt_chunks(blob)
        except Exception:
            return blob, 0, 0
        patched_child, rep_cnt, tbl_cnt = _patch_node(dec, translations)
        if rep_cnt == 0:
            return blob, 0, 0
        repacked = compress_kt_chunks(patched_child, chunk_size=int(zmeta["chunk_size"]), level=9)
        return repacked, rep_cnt, tbl_cnt

    if is_kt_container(blob):
        subs, cmeta = unpack_kt_container(blob)
        total_rep = 0
        total_tbl = 0
        new_subs: list[bytes] = []
        for sf in subs:
            psf, r_cnt, t_cnt = _patch_node(sf, translations)
            new_subs.append(psf)
            total_rep += r_cnt
            total_tbl += t_cnt
        if total_rep == 0:
            return blob, 0, 0
        repacked = repack_kt_container(new_subs, align=4, trailing_pad_len=int(cmeta["trailing_pad"]))
        return repacked, total_rep, total_tbl

    return blob, 0, 0


def patch_entry_dynamic(
    raw_blob: bytes,
    translations: dict[str, str],
    is_idx_compressed: int = 0,
) -> tuple[bytes, int, int, int] | None:
    """
    Patch an IDX entry or loose DLC file blob dynamically.
    Returns (repacked_bytes, uncomp_size, replaced_strings, patched_xl19_tables) or None if unchanged.
    """
    if is_idx_compressed:
        try:
            uncomp, top_zmeta = decompress_kt_chunks(raw_blob)
        except Exception:
            return None
        patched_uncomp, rep_cnt, tbl_cnt = _patch_node(uncomp, translations)
        if rep_cnt == 0:
            return None
        repacked_top = compress_kt_chunks(
            patched_uncomp, chunk_size=int(top_zmeta["chunk_size"]), level=9
        )
        return repacked_top, len(patched_uncomp), rep_cnt, tbl_cnt

    patched, rep_cnt, tbl_cnt = _patch_node(raw_blob, translations)
    if rep_cnt == 0:
        return None
    return patched, len(patched), rep_cnt, tbl_cnt
