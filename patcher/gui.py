#!/usr/bin/env python3
"""
Tkinter desktop UI for Warriors Orochi 4 Ultimate Bahasa Indonesia Patcher.
Architecture follows our explicit 5-repo UI discipline:
1. ui-ux-pro-max-skill  : Obsidian-lacquer palette, high-contrast neutral ramp, 1 forged-gold accent.
2. Motionsites-AI/claude-skill : Structured hierarchy, deliberate state transitions, interactive telemetry.
3. wheresryan22/anatomy : Interactive isometric technical pipeline schematic rendered on Canvas.
4. darkroomengineering/lenis : Smooth eased wheel scroll interpolation on log/console viewport.
5. heydamir/unslop      : Clean 4px/8px grid spacing, hairline borders, zero generic glows/emojis.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from patcher import __version__
from patcher.engine import (
    AlreadyPatchedError,
    GameRunningError,
    detect_game_dirs,
    get_status,
    install_patch,
    resolve_default_translations_path,
    rollback_patch,
)

# Color tokens (ui-ux-pro-max + unslop: quiet graphite/obsidian chrome, 1 gold accent)
BG_CANVAS = "#111215"
BG_SURFACE = "#181A1F"
BG_RAISED = "#20232B"
BORDER_HAIRLINE = "#2C303A"
TEXT_PRIMARY = "#F0EDE6"
TEXT_SECONDARY = "#9CA1AE"
TEXT_MUTED = "#6D7382"
ACCENT_GOLD = "#C99E48"
ACCENT_GOLD_HOVER = "#D7B05F"
ACCENT_INK = "#111215"
SEMANTIC_OK = "#3B9A6D"
SEMANTIC_OK_BG = "#162A22"
SEMANTIC_WARN = "#D28A37"
SEMANTIC_WARN_BG = "#2B2014"
SEMANTIC_ERR = "#C95252"
SEMANTIC_ERR_BG = "#2B1719"

FONT_UI = ("Segoe UI", 10)
FONT_UI_BOLD = ("Segoe UI", 10, "bold")
FONT_TITLE = ("Segoe UI", 15, "bold")
FONT_SMALL = ("Segoe UI", 9)
FONT_MONO = ("Consolas", 9)


class IsometricPipelineCanvas(tk.Canvas):
    """Isometric 4-stage technical pipeline diagram (wheresryan22/anatomy style)."""

    STAGES = (
        ("01", "Baca .IDX / .BIN", "Pindai entri arsip & DLC"),
        ("02", "Ekstrak XL19 EN", "Deteksi tabel teks Inggris"),
        ("03", "Suntik Kamus ID", "Jaga tag \\x1b, %s & low16"),
        ("04", "Backup + Append", "Tulis rata 256-byte ke EOF"),
    )

    def __init__(self, master: tk.Widget, **kwargs) -> None:
        super().__init__(
            master,
            height=116,
            bg=BG_SURFACE,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
            bd=0,
            **kwargs,
        )
        self.active_stage = -1
        self.completed_all = False
        self.bind("<Configure>", lambda _e: self.redraw())

    def set_stage(self, stage_idx: int, completed_all: bool = False) -> None:
        self.active_stage = stage_idx
        self.completed_all = completed_all
        self.redraw()

    def _draw_iso_prism(
        self,
        cx: float,
        cy: float,
        w: float,
        d: float,
        h: float,
        top_fill: str,
        left_fill: str,
        right_fill: str,
        outline: str,
    ) -> None:
        # Isometric top diamond + left/right depth faces
        top = [cx, cy - d, cx + w, cy, cx, cy + d, cx - w, cy]
        left = [cx - w, cy, cx, cy + d, cx, cy + d + h, cx - w, cy + h]
        right = [cx, cy + d, cx + w, cy, cx + w, cy + h, cx, cy + d + h]
        self.create_polygon(left, fill=left_fill, outline=outline, width=1)
        self.create_polygon(right, fill=right_fill, outline=outline, width=1)
        self.create_polygon(top, fill=top_fill, outline=outline, width=1.4)

    def redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 680)
        n = len(self.STAGES)
        step_x = w / n

        for i, (num, title, desc) in enumerate(self.STAGES):
            cx = step_x * (i + 0.5)
            cy = 34.0
            is_done = self.completed_all or (self.active_stage > i)
            is_active = (not self.completed_all) and (self.active_stage == i)

            if is_done:
                top_c, left_c, right_c, out_c = "#245C43", "#1A4230", "#133124", SEMANTIC_OK
                lbl_c = SEMANTIC_OK
            elif is_active:
                top_c, left_c, right_c, out_c = ACCENT_GOLD, "#8C6C2D", "#684F1F", "#E6BE6C"
                lbl_c = ACCENT_GOLD
            else:
                top_c, left_c, right_c, out_c = BG_RAISED, "#191C22", "#13151A", BORDER_HAIRLINE
                lbl_c = TEXT_SECONDARY

            # Connector line to next node
            if i < n - 1:
                nx = step_x * (i + 1.5)
                line_c = SEMANTIC_OK if is_done else BORDER_HAIRLINE
                self.create_line(cx + 36, cy + 4, nx - 36, cy + 4, fill=line_c, width=2, dash=(4, 3))

            self._draw_iso_prism(cx, cy, 34, 15, 11, top_c, left_c, right_c, out_c)
            num_ink = ACCENT_INK if is_active else TEXT_PRIMARY
            self.create_text(cx, cy, text=num, fill=num_ink, font=("Consolas", 9, "bold"))
            self.create_text(cx, 74, text=title, fill=lbl_c if (is_active or is_done) else TEXT_PRIMARY, font=FONT_UI_BOLD)
            self.create_text(cx, 93, text=desc, fill=TEXT_MUTED, font=("Segoe UI", 8))


class PatcherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"WO4U Patch Bahasa Indonesia v{__version__}")
        self.root.geometry("820x660")
        self.root.minsize(760, 600)
        self.root.configure(bg=BG_CANVAS)

        self.translations_path = resolve_default_translations_path()
        self.ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.worker_thread: threading.Thread | None = None
        self.is_busy = False

        # Smooth scroll interpolation state (inspired by darkroomengineering/lenis)
        self._scroll_velocity = 0.0
        self._scroll_animating = False

        self.dir_var = tk.StringVar()
        self.status_badge_var = tk.StringVar(value="MENGECEK...")
        self.substatus_var = tk.StringVar(value="Siap mendeteksi folder instalasi game.")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.file_checks_var = tk.StringVar(value="-")

        self._build_ui()
        self._auto_detect_initial()
        self.root.after(60, self._poll_queue)
        self.root.after(2000, self._periodic_proc_check)

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_CANVAS, padx=24, pady=20)
        outer.pack(fill="both", expand=True)

        # Header row
        hdr = tk.Frame(outer, bg=BG_CANVAS)
        hdr.pack(fill="x", pady=(0, 16))

        title_col = tk.Frame(hdr, bg=BG_CANVAS)
        title_col.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_col,
            text="WARRIORS OROCHI 4 ULTIMATE",
            fg=ACCENT_GOLD,
            bg=BG_CANVAS,
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text="Patch Bahasa Indonesia (Dynamic XL19 Patcher)",
            fg=TEXT_PRIMARY,
            bg=BG_CANVAS,
            font=FONT_TITLE,
            anchor="w",
        ).pack(anchor="w")

        badge_col = tk.Frame(hdr, bg=BG_CANVAS)
        badge_col.pack(side="right", anchor="ne")
        self.ver_pill = tk.Label(
            badge_col,
            text=f"v{__version__}",
            fg=TEXT_SECONDARY,
            bg=BG_SURFACE,
            font=("Consolas", 9, "bold"),
            padx=10,
            pady=4,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
        )
        self.ver_pill.pack(side="left", padx=(0, 8))
        self.status_pill = tk.Label(
            badge_col,
            textvariable=self.status_badge_var,
            fg=TEXT_PRIMARY,
            bg=BG_SURFACE,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=4,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
        )
        self.status_pill.pack(side="left")

        # Directory selection card
        dir_card = tk.Frame(
            outer,
            bg=BG_SURFACE,
            padx=16,
            pady=14,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
        )
        dir_card.pack(fill="x", pady=(0, 12))

        tk.Label(
            dir_card,
            text="Folder Instalasi Game",
            fg=TEXT_SECONDARY,
            bg=BG_SURFACE,
            font=FONT_SMALL,
        ).pack(anchor="w", pady=(0, 6))

        path_row = tk.Frame(dir_card, bg=BG_SURFACE)
        path_row.pack(fill="x")

        self.dir_entry = tk.Entry(
            path_row,
            textvariable=self.dir_var,
            bg=BG_RAISED,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            font=FONT_MONO,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
            highlightcolor=ACCENT_GOLD,
        )
        self.dir_entry.pack(side="left", fill="x", expand=True, ipady=7, padx=(0, 8))
        self.dir_entry.bind("<Return>", lambda _e: self.refresh_status())

        self.btn_browse = self._make_button(path_row, "Pilih Folder...", self._on_browse, primary=False)
        self.btn_browse.pack(side="left", padx=(0, 8))
        self.btn_detect = self._make_button(path_row, "Deteksi Ulang", self._on_detect, primary=False)
        self.btn_detect.pack(side="left")

        tk.Label(
            dir_card,
            textvariable=self.file_checks_var,
            fg=TEXT_SECONDARY,
            bg=BG_SURFACE,
            font=("Consolas", 8),
            anchor="w",
        ).pack(anchor="w", pady=(8, 0))

        # Isometric technical schematic
        self.pipeline_canvas = IsometricPipelineCanvas(outer)
        self.pipeline_canvas.pack(fill="x", pady=(0, 12))

        # Action & progress bar card
        act_card = tk.Frame(
            outer,
            bg=BG_SURFACE,
            padx=16,
            pady=14,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
        )
        act_card.pack(fill="x", pady=(0, 12))

        btn_row = tk.Frame(act_card, bg=BG_SURFACE)
        btn_row.pack(fill="x", pady=(0, 12))

        self.btn_install = self._make_button(
            btn_row, f"Install Patch v{__version__}", self._on_install, primary=True, width=22
        )
        self.btn_install.pack(side="left", padx=(0, 10))

        self.btn_rollback = self._make_button(
            btn_row, "Rollback ke Original", self._on_rollback, primary=False, width=20
        )
        self.btn_rollback.pack(side="left", padx=(0, 10))

        self.btn_status = self._make_button(btn_row, "Cek Status", self.refresh_status, primary=False, width=13)
        self.btn_status.pack(side="right")

        # Thin hairline progress bar
        self.prog_canvas = tk.Canvas(
            act_card,
            height=8,
            bg=BG_RAISED,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
            bd=0,
        )
        self.prog_canvas.pack(fill="x", pady=(0, 6))
        self.prog_canvas.bind("<Configure>", lambda _e: self._draw_progress())

        tk.Label(
            act_card,
            textvariable=self.substatus_var,
            fg=TEXT_SECONDARY,
            bg=BG_SURFACE,
            font=FONT_SMALL,
            anchor="w",
        ).pack(anchor="w")

        # Real-time log console card
        log_card = tk.Frame(
            outer,
            bg=BG_SURFACE,
            padx=12,
            pady=10,
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
        )
        log_card.pack(fill="both", expand=True)

        log_hdr = tk.Frame(log_card, bg=BG_SURFACE)
        log_hdr.pack(fill="x", pady=(0, 6))
        tk.Label(
            log_hdr,
            text="Log Proses Real-Time",
            fg=TEXT_SECONDARY,
            bg=BG_SURFACE,
            font=FONT_SMALL,
        ).pack(side="left")
        tk.Label(
            log_hdr,
            text="Catatan v1.0.0: Nama senjata, elemen & stat dipertahankan dalam Bahasa Inggris",
            fg=TEXT_MUTED,
            bg=BG_SURFACE,
            font=("Segoe UI", 8),
        ).pack(side="right")

        txt_frame = tk.Frame(log_card, bg=BG_CANVAS)
        txt_frame.pack(fill="both", expand=True)

        self.log_text = tk.Text(
            txt_frame,
            bg=BG_CANVAS,
            fg=TEXT_PRIMARY,
            font=FONT_MONO,
            relief="flat",
            wrap="word",
            padx=10,
            pady=8,
            state="disabled",
            highlightthickness=1,
            highlightbackground=BORDER_HAIRLINE,
        )
        sb = tk.Scrollbar(txt_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.log_text.bind("<MouseWheel>", self._on_smooth_wheel)

    def _make_button(
        self,
        master: tk.Widget,
        text: str,
        command,
        primary: bool = False,
        width: int | None = None,
    ) -> tk.Button:
        bg = ACCENT_GOLD if primary else BG_RAISED
        fg = ACCENT_INK if primary else TEXT_PRIMARY
        active_bg = ACCENT_GOLD_HOVER if primary else "#2B2F3A"
        btn = tk.Button(
            master,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=active_bg,
            activeforeground=fg,
            disabledforeground=TEXT_MUTED,
            font=FONT_UI_BOLD if primary else FONT_UI,
            relief="flat",
            bd=0,
            padx=14,
            pady=7,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=ACCENT_GOLD if primary else BORDER_HAIRLINE,
        )
        if width is not None:
            btn.configure(width=width)
        return btn

    def _on_smooth_wheel(self, event: tk.Event) -> str:
        delta_units = -(event.delta / 120.0) * 3.0
        self._scroll_velocity += delta_units
        if not self._scroll_animating:
            self._scroll_animating = True
            self.root.after(12, self._tick_smooth_scroll)
        return "break"

    def _tick_smooth_scroll(self) -> None:
        if abs(self._scroll_velocity) < 0.08:
            self._scroll_velocity = 0.0
            self._scroll_animating = False
            return
        step = self._scroll_velocity * 0.32
        self._scroll_velocity -= step
        cur_top, _cur_bot = self.log_text.yview()
        total_lines = max(1, int(self.log_text.index("end-1c").split(".")[0]))
        self.log_text.yview_moveto(max(0.0, min(1.0, cur_top + step / total_lines)))
        self.root.after(12, self._tick_smooth_scroll)

    def _draw_progress(self) -> None:
        self.prog_canvas.delete("bar")
        w = max(1, self.prog_canvas.winfo_width())
        pct = max(0.0, min(100.0, self.progress_var.get()))
        fill_w = (w * pct) / 100.0
        if fill_w > 0:
            color = SEMANTIC_OK if pct >= 99.9 else ACCENT_GOLD
            self.prog_canvas.create_rectangle(0, 0, fill_w, 8, fill=color, outline="", tags="bar")

    def append_log(self, msg: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", msg + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_busy(self, busy: bool) -> None:
        self.is_busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.btn_install, self.btn_rollback, self.btn_status, self.btn_browse, self.btn_detect):
            b.configure(state=state)
        self.dir_entry.configure(state=state)

    def _auto_detect_initial(self) -> None:
        found = detect_game_dirs()
        if found:
            self.dir_var.set(str(found[0]))
            self.append_log(f"[AUTO-DETECT] Folder game terdeteksi: {found[0]}")
        else:
            self.dir_var.set(r"C:\Program Files (x86)\Steam\steamapps\common\WARRIORS OROCHI 4")
            self.append_log("[INFO] Folder game belum terdeteksi otomatis. Silakan klik 'Pilih Folder...'.")
        self.refresh_status()

    def _on_detect(self) -> None:
        found = detect_game_dirs()
        if found:
            self.dir_var.set(str(found[0]))
            self.append_log(f"[AUTO-DETECT] Ditemukan: {found[0]}")
        else:
            self.append_log("[INFO] Tidak ditemukan instalasi WO4U di jalur Steam/drive standar.")
        self.refresh_status()

    def _on_browse(self) -> None:
        initial = self.dir_var.get() or "C:\\"
        selected = filedialog.askdirectory(
            title="Pilih Folder Instalasi WARRIORS OROCHI 4 Ultimate",
            initialdir=initial if Path(initial).is_dir() else "C:\\",
        )
        if selected:
            self.dir_var.set(str(Path(selected)))
            self.refresh_status()

    def refresh_status(self) -> None:
        g = self.dir_var.get().strip()
        if not g:
            return
        st = get_status(g)
        val = st["validation"]
        wo4_mark = "OK" if val["wo4_exe"] else "TIDAK ADA"
        ld_mark = "OK" if val["linkdata_ok"] else "TIDAK ADA"
        dl_mark = "OK" if val["dlinkdata_u_ok"] else "TIDAK ADA"
        self.file_checks_var.set(
            f"WO4.exe: [{wo4_mark}]  |  LINKDATA: [{ld_mark}]  |  DLINKDATA_U: [{dl_mark}]  |  DLC .bin: {val['loose_dlc_count']}"
        )

        if st["wo4_running"]:
            self.status_badge_var.set("WO4.EXE AKTIF")
            self.status_pill.configure(fg=SEMANTIC_ERR, bg=SEMANTIC_ERR_BG, highlightbackground=SEMANTIC_ERR)
            self.substatus_var.set("Tutup WO4.exe sebelum memasang atau rollback patch.")
            return

        state = st["state"]
        if state == "APPLIED":
            self.status_badge_var.set(f"TERPASANG v{st.get('version') or __version__}")
            self.status_pill.configure(fg=SEMANTIC_OK, bg=SEMANTIC_OK_BG, highlightbackground=SEMANTIC_OK)
            self.pipeline_canvas.set_stage(-1, completed_all=True)
            self.substatus_var.set("Patch aktif. Gunakan Rollback jika ingin kembali ke bahasa Inggris.")
        elif state == "ORIGINAL":
            self.status_badge_var.set("ORIGINAL")
            self.status_pill.configure(fg=TEXT_PRIMARY, bg=BG_RAISED, highlightbackground=BORDER_HAIRLINE)
            self.pipeline_canvas.set_stage(-1, completed_all=False)
            self.substatus_var.set("Game dalam kondisi bersih (Original). Siap memasang patch v1.0.0.")
        elif state == "INVALID_DIR":
            self.status_badge_var.set("FOLDER TIDAK VALID")
            self.status_pill.configure(fg=SEMANTIC_WARN, bg=SEMANTIC_WARN_BG, highlightbackground=SEMANTIC_WARN)
            self.pipeline_canvas.set_stage(-1, completed_all=False)
            self.substatus_var.set("Pilih folder yang berisi WO4.exe, LINKDATA.IDX, dan LINKDATA.BIN.")
        else:
            self.status_badge_var.set("PERLU ROLLBACK")
            self.status_pill.configure(fg=SEMANTIC_ERR, bg=SEMANTIC_ERR_BG, highlightbackground=SEMANTIC_ERR)
            self.substatus_var.set(st["label"])

    def _periodic_proc_check(self) -> None:
        if not self.is_busy:
            self.refresh_status()
        self.root.after(2500, self._periodic_proc_check)

    def _on_install(self) -> None:
        g = self.dir_var.get().strip()
        if not g:
            messagebox.showwarning("Folder Kosong", "Pilih folder game terlebih dahulu.")
            return
        self._start_worker("install", g)

    def _on_rollback(self) -> None:
        g = self.dir_var.get().strip()
        if not g:
            messagebox.showwarning("Folder Kosong", "Pilih folder game terlebih dahulu.")
            return
        if not messagebox.askyesno(
            "Konfirmasi Rollback",
            "Kembalikan seluruh file game (.IDX, .BIN, dan DLC) ke kondisi Original?\nChecksum SHA-256 akan diverifikasi 100%.",
        ):
            return
        self._start_worker("rollback", g)

    def _start_worker(self, action: str, game_dir: str) -> None:
        self._set_busy(True)
        self.progress_var.set(0.0)
        self._draw_progress()
        self.pipeline_canvas.set_stage(0, completed_all=False)
        self.append_log("-" * 64)

        def prog_cb(pct: float, stage: int, msg: str) -> None:
            self.ui_queue.put(("progress", (pct, stage, msg)))

        def log_cb(line: str) -> None:
            self.ui_queue.put(("log", line))

        def target() -> None:
            try:
                if action == "install":
                    res = install_patch(game_dir, self.translations_path, progress_cb=prog_cb, log_cb=log_cb)
                else:
                    res = rollback_patch(game_dir, progress_cb=prog_cb, log_cb=log_cb)
                self.ui_queue.put(("done", (action, res)))
            except Exception as exc:
                self.ui_queue.put(("error", (action, exc)))

        self.worker_thread = threading.Thread(target=target, daemon=True)
        self.worker_thread.start()

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.ui_queue.get_nowait()
                if kind == "progress":
                    pct, stage, msg = payload  # type: ignore[misc]
                    self.progress_var.set(pct)
                    self._draw_progress()
                    self.substatus_var.set(msg)
                    self.pipeline_canvas.set_stage(stage, completed_all=(pct >= 99.9))
                elif kind == "log":
                    self.append_log(str(payload))
                elif kind == "done":
                    action, res = payload  # type: ignore[misc]
                    self._set_busy(False)
                    self.refresh_status()
                    if action == "install":
                        messagebox.showinfo(
                            "Instalasi Selesai",
                            f"Patch v{res['version']} berhasil dipasang!\n\n"
                            f"String diterjemahkan: {res['total_replaced']:,}\n"
                            f"Entri arsip: {res['archive_entries']} | DLC lepas: {res['dlc_files']}",
                        )
                    else:
                        messagebox.showinfo(
                            "Rollback Selesai",
                            "File game berhasil dikembalikan 100% ke kondisi Original (SHA-256 terverifikasi).",
                        )
                elif kind == "error":
                    _action, exc = payload  # type: ignore[misc]
                    self._set_busy(False)
                    self.pipeline_canvas.set_stage(-1, completed_all=False)
                    self.append_log(f"[ERROR] {exc}")
                    self.refresh_status()
                    if isinstance(exc, (GameRunningError, AlreadyPatchedError)):
                        messagebox.showwarning("Aksi Ditolak", str(exc))
                    else:
                        messagebox.showerror("Gagal", str(exc))
        except queue.Empty:
            pass
        self.root.after(60, self._poll_queue)


def run_gui() -> None:
    root = tk.Tk()
    PatcherApp(root)
    root.mainloop()
