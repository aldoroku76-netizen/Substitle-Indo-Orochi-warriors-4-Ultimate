#!/usr/bin/env python3
"""
Entrypoint for WO4U_ID_Patcher_v1.0.0.exe.
Launches the Tkinter GUI by default, or headless CLI when --cli is provided
(ideal for automated end-to-end tests and power users).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from patcher import __version__
from patcher.engine import (
    PatcherError,
    get_status,
    install_patch,
    resolve_default_translations_path,
    rollback_patch,
)


def _run_cli(args: list[str]) -> int:
    ap = argparse.ArgumentParser(description=f"WO4U Bahasa Indonesia Dynamic Patcher v{__version__}")
    ap.add_argument("--cli", action="store_true", help="Jalankan dalam mode headless CLI")
    ap.add_argument("--game-dir", required=True, help="Path folder instalasi game")
    ap.add_argument("--translations", default=None, help="Path opsional ke translations_id.json")
    ap.add_argument("--log-file", default=None, help="Tulis output JSON & log ke file")

    act = ap.add_mutually_exclusive_group(required=True)
    act.add_argument("--status", action="store_true", help="Cek status patch")
    act.add_argument("--install", action="store_true", help="Pasang patch Bahasa Indonesia")
    act.add_argument("--dry-run", action="store_true", help="Simulasi scan tanpa menulis file")
    act.add_argument("--rollback", action="store_true", help="Kembalikan ke file Original")

    ns = ap.parse_args(args)
    logs: list[str] = []

    def log_cb(msg: str) -> None:
        logs.append(msg)
        if sys.stdout:
            print(msg, flush=True)

    t_path = Path(ns.translations) if ns.translations else resolve_default_translations_path()
    result_obj: dict[str, object]
    code = 0

    try:
        if ns.status:
            st = get_status(ns.game_dir)
            result_obj = {"ok": True, "action": "status", "status": st}
        elif ns.dry_run:
            res = install_patch(ns.game_dir, t_path, log_cb=log_cb, dry_run=True)
            result_obj = {"ok": True, "action": "dry_run", "result": res, "logs": logs}
        elif ns.install:
            res = install_patch(ns.game_dir, t_path, log_cb=log_cb, dry_run=False)
            result_obj = {"ok": True, "action": "install", "result": res, "logs": logs}
        else:
            res = rollback_patch(ns.game_dir, log_cb=log_cb)
            result_obj = {"ok": True, "action": "rollback", "result": res, "logs": logs}
    except PatcherError as exc:
        code = exc.exit_code
        result_obj = {"ok": False, "error_type": type(exc).__name__, "error": str(exc), "logs": logs}
    except Exception as exc:
        code = 1
        result_obj = {"ok": False, "error_type": type(exc).__name__, "error": str(exc), "logs": logs}

    text_out = json.dumps(result_obj, indent=2, ensure_ascii=False)
    if ns.log_file:
        Path(ns.log_file).write_text(text_out, encoding="utf-8")
    if sys.stdout:
        print(text_out, flush=True)
    return code


def main() -> int:
    if "--cli" in sys.argv[1:]:
        return _run_cli(sys.argv[1:])
    from patcher.gui import run_gui
    run_gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())
