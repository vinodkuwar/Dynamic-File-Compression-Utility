"""Tkinter graphical user interface for Dynamic File Compression Utility (DFC)."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from archive import archive_folder, extract_archive
from compress import compress_file
from config import APP_NAME, APP_VERSION, MANIFEST_SUFFIX, OUTPUT_DIR, SUPPORTED_MODES, DFCError
from decompress import decompress_file
from verify import verify_compression


def format_size(num_bytes: int | None) -> str:
    """Format byte counts for GUI display."""
    if num_bytes is None:
        return "—"
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024.0 or unit == "GiB":
            return f"{int(value):,} B" if unit == "B" else f"{value:.2f} {unit} ({num_bytes:,} B)"
        value /= 1024.0
    return f"{num_bytes:,} B"


class DFCApp:
    """Main Tkinter GUI application for Dynamic File Compression Utility."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry("760x580")
        self.root.minsize(700, 520)
        self.root.configure(bg="#F4F6F9")

        self.selected_path: Path | None = None
        self.is_folder: bool = False
        self.last_compressed_path: Path | None = None
        self.last_manifest_path: Path | None = None
        self._busy = False
        self._ui_queue: queue.Queue = queue.Queue()

        self.style = ttk.Style()
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self._configure_styles()
        self._build_ui()
        self.root.after(50, self._poll_queue)

    def _configure_styles(self) -> None:
        self.style.configure("TFrame", background="#F4F6F9")
        self.style.configure("Card.TFrame", background="#FFFFFF", relief="solid", borderwidth=1)
        self.style.configure("Title.TLabel", background="#F4F6F9", foreground="#1B2A4A", font=("Segoe UI", 16, "bold"))
        self.style.configure("Subtitle.TLabel", background="#F4F6F9", foreground="#52607A", font=("Segoe UI", 9))
        self.style.configure("CardTitle.TLabel", background="#FFFFFF", foreground="#1B2A4A", font=("Segoe UI", 10, "bold"))
        self.style.configure("FieldLabel.TLabel", background="#FFFFFF", foreground="#52607A", font=("Segoe UI", 9, "bold"))
        self.style.configure("FieldValue.TLabel", background="#FFFFFF", foreground="#111827", font=("Segoe UI", 9))
        self.style.configure("Action.TButton", font=("Segoe UI", 9, "bold"), padding=(12, 6))
        self.style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"), padding=(14, 7))

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=18)
        container.pack(fill=tk.BOTH, expand=True)

        # Header
        header = ttk.Frame(container)
        header.pack(fill=tk.X, pady=(0, 12))
        ttk.Label(header, text=APP_NAME, style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(
            header,
            text="Smart Lossless Compression • Auto Codec Selection • SHA-256 Verification",
            style="Subtitle.TLabel",
        ).pack(anchor=tk.W, pady=(2, 0))

        # Selection Card
        sel_card = ttk.Frame(container, style="Card.TFrame", padding=14)
        sel_card.pack(fill=tk.X, pady=(0, 12))

        ttk.Label(sel_card, text="Target Selection & Mode", style="CardTitle.TLabel").pack(anchor=tk.W, pady=(0, 8))

        path_row = ttk.Frame(sel_card, style="Card.TFrame")
        path_row.pack(fill=tk.X)
        # remove border on inner frame
        path_row.configure(borderwidth=0, relief="flat")

        self.path_var = tk.StringVar(value="No file or folder selected.")
        path_entry = ttk.Entry(path_row, textvariable=self.path_var, state="readonly", font=("Segoe UI", 9))
        path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

        self.btn_select_file = ttk.Button(path_row, text="Select File", style="Action.TButton", command=self.select_file)
        self.btn_select_file.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_select_folder = ttk.Button(path_row, text="Select Folder", style="Action.TButton", command=self.select_folder)
        self.btn_select_folder.pack(side=tk.LEFT)

        mode_row = ttk.Frame(sel_card)
        mode_row.pack(fill=tk.X, pady=(10, 0))
        # Match card background
        tk.Label(mode_row, text="Compression Mode:", bg="#FFFFFF", fg="#52607A", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)

        self.mode_var = tk.StringVar(value="auto")
        self.mode_combo = ttk.Combobox(
            mode_row,
            textvariable=self.mode_var,
            values=list(SUPPORTED_MODES),
            state="readonly",
            width=14,
            font=("Segoe UI", 9),
        )
        self.mode_combo.pack(side=tk.LEFT, padx=(8, 16))

        self.overwrite_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(mode_row, text="Overwrite existing output", variable=self.overwrite_var).pack(side=tk.LEFT)

        # Action Buttons
        btn_row = ttk.Frame(container)
        btn_row.pack(fill=tk.X, pady=(0, 12))

        self.btn_compress = ttk.Button(btn_row, text="Compress", style="Primary.TButton", command=self.on_compress)
        self.btn_compress.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_decompress = ttk.Button(btn_row, text="Decompress", style="Action.TButton", command=self.on_decompress)
        self.btn_decompress.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_verify = ttk.Button(btn_row, text="Verify", style="Action.TButton", command=self.on_verify)
        self.btn_verify.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_clear = ttk.Button(btn_row, text="Clear Results", style="Action.TButton", command=self.clear_results)
        self.btn_clear.pack(side=tk.RIGHT)

        # Progress Bar
        prog_frame = ttk.Frame(container)
        prog_frame.pack(fill=tk.X, pady=(0, 12))
        self.progress_var = tk.DoubleVar(value=0.0)
        self.progress_bar = ttk.Progressbar(
            prog_frame, variable=self.progress_var, maximum=100.0, mode="determinate"
        )
        self.progress_bar.pack(fill=tk.X)
        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(prog_frame, textvariable=self.status_var, style="Subtitle.TLabel").pack(anchor=tk.W, pady=(4, 0))

        # Results Card
        res_card = ttk.Frame(container, style="Card.TFrame", padding=14)
        res_card.pack(fill=tk.BOTH, expand=True)

        ttk.Label(res_card, text="Operation Summary", style="CardTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 10)
        )

        self.codec_var = tk.StringVar(value="—")
        self.orig_size_var = tk.StringVar(value="—")
        self.comp_size_var = tk.StringVar(value="—")
        self.ratio_var = tk.StringVar(value="—")
        self.time_var = tk.StringVar(value="—")
        self.verify_var = tk.StringVar(value="Not Verified")
        self.output_path_var = tk.StringVar(value="—")

        rows = [
            ("Selected Codec:", self.codec_var),
            ("Original File Size:", self.orig_size_var),
            ("Compressed File Size:", self.comp_size_var),
            ("Compression Ratio:", self.ratio_var),
            ("Processing Time:", self.time_var),
            ("Verification Status:", self.verify_var),
            ("Output Location:", self.output_path_var),
        ]

        for idx, (label_text, var) in enumerate(rows, start=1):
            ttk.Label(res_card, text=label_text, style="FieldLabel.TLabel").grid(
                row=idx, column=0, sticky=tk.W, pady=4, padx=(0, 16)
            )
            lbl = ttk.Label(res_card, textvariable=var, style="FieldValue.TLabel")
            lbl.grid(row=idx, column=1, sticky=tk.W, pady=4)
            if label_text == "Verification Status:":
                self.verify_label = lbl

        res_card.columnconfigure(1, weight=1)

        # Log / Details box
        self.notes_var = tk.StringVar(value="Select a file or folder and click Compress, Decompress, or Verify.")
        ttk.Label(res_card, text="Details:", style="FieldLabel.TLabel").grid(
            row=len(rows) + 1, column=0, sticky=tk.NW, pady=(8, 0), padx=(0, 16)
        )
        ttk.Label(
            res_card,
            textvariable=self.notes_var,
            style="FieldValue.TLabel",
            wraplength=520,
            justify=tk.LEFT,
        ).grid(row=len(rows) + 1, column=1, sticky=tk.W, pady=(8, 0))

    def _set_busy(self, busy: bool, status_text: str | None = None) -> None:
        self._busy = busy
        state = tk.DISABLED if busy else tk.NORMAL
        for btn in (
            self.btn_select_file,
            self.btn_select_folder,
            self.btn_compress,
            self.btn_decompress,
            self.btn_verify,
            self.btn_clear,
        ):
            btn.configure(state=state)
        if status_text is not None:
            self.status_var.set(status_text)

    def _poll_queue(self) -> None:
        """Process UI callbacks queued by background worker threads."""
        try:
            while True:
                callback = self._ui_queue.get_nowait()
                callback()
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(50, self._poll_queue)

    def _update_progress(self, done: int, total: int) -> None:
        pct = (done / total * 100.0) if total > 0 else 100.0
        self._ui_queue.put(lambda p=min(100.0, pct): self.progress_var.set(p))

    def select_file(self) -> None:
        path_str = filedialog.askopenfilename(title="Select File")
        if path_str:
            self.selected_path = Path(path_str)
            self.is_folder = False
            self.path_var.set(str(self.selected_path))
            self.status_var.set(f"Selected file: {self.selected_path.name}")

    def select_folder(self) -> None:
        path_str = filedialog.askdirectory(title="Select Folder")
        if path_str:
            self.selected_path = Path(path_str)
            self.is_folder = True
            self.path_var.set(str(self.selected_path))
            self.status_var.set(f"Selected folder: {self.selected_path.name}")

    def clear_results(self) -> None:
        self.codec_var.set("—")
        self.orig_size_var.set("—")
        self.comp_size_var.set("—")
        self.ratio_var.set("—")
        self.time_var.set("—")
        self.verify_var.set("Not Verified")
        self.verify_label.configure(foreground="#111827")
        self.output_path_var.set("—")
        self.notes_var.set("Results cleared.")
        self.progress_var.set(0.0)
        self.status_var.set("Ready.")

    def on_compress(self) -> None:
        if self._busy:
            return
        if not self.selected_path:
            messagebox.showwarning("No Selection", "Please select a file or folder first.")
            return

        target = self.selected_path
        is_dir = self.is_folder or target.is_dir()
        mode = self.mode_var.get()
        overwrite = self.overwrite_var.get()

        self.progress_var.set(0.0)
        self._set_busy(True, f"Compressing '{target.name}'...")

        def worker() -> None:
            try:
                if is_dir:
                    res = archive_folder(
                        target,
                        overwrite=overwrite,
                        progress_callback=self._update_progress,
                    )
                    self._ui_queue.put(lambda r=res: self._on_archive_done(r))
                else:
                    res = compress_file(
                        target,
                        mode=mode,
                        overwrite=overwrite,
                        progress_callback=self._update_progress,
                    )
                    self._ui_queue.put(lambda r=res: self._on_compress_done(r))
            except DFCError as exc:
                msg = str(exc)
                self._ui_queue.put(lambda m=msg: self._on_error(m))
            except Exception as exc:
                msg = f"Unexpected error: {exc}"
                self._ui_queue.put(lambda m=msg: self._on_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_compress_done(self, res) -> None:
        self.last_compressed_path = res.compressed_path
        self.last_manifest_path = res.manifest_path
        if res.fallback_used:
            self.codec_var.set(f"NONE (Passthrough Fallback, mode={res.mode})")
            self.ratio_var.set("1.0000 (No size reduction — original preserved)")
            status_msg = f"Passthrough fallback (compression not beneficial): {res.compressed_path.name}"
        elif not res.compression_beneficial:
            self.codec_var.set(f"{res.codec.upper()} (level {res.level}, mode={res.mode})")
            self.ratio_var.set(f"{res.compression_ratio:.4f} (No size reduction; {res.space_savings_percent:.2f}%)")
            status_msg = f"Completed without size reduction: {res.compressed_path.name}"
        else:
            self.codec_var.set(f"{res.codec.upper()} (level {res.level}, mode={res.mode})")
            self.ratio_var.set(f"{res.compression_ratio:.4f} ({res.space_savings_percent:.2f}% saved)")
            status_msg = f"Compression complete: {res.compressed_path.name}"

        self.orig_size_var.set(format_size(res.original_size))
        self.comp_size_var.set(format_size(res.compressed_size))
        self.time_var.set(f"{res.elapsed_seconds:.4f} s")
        self.verify_var.set("Pending Verification")
        self.verify_label.configure(foreground="#B45309")
        self.output_path_var.set(str(res.compressed_path))
        self.notes_var.set(res.plan.reason)
        self.progress_var.set(100.0)
        self._set_busy(False, status_msg)

    def _on_archive_done(self, res) -> None:
        self.last_compressed_path = res.archive_path
        self.last_manifest_path = res.manifest_path
        self.codec_var.set("TAR + ZSTD")
        self.orig_size_var.set(format_size(res.total_original_size))
        self.comp_size_var.set(format_size(res.compressed_size))
        savings = (1.0 - res.compression_ratio) * 100.0 if res.total_original_size > 0 else 0.0
        self.ratio_var.set(f"{res.compression_ratio:.4f} ({savings:.2f}% saved)")
        self.time_var.set(f"{res.elapsed_seconds:.4f} s")
        self.verify_var.set("Archive Created")
        self.verify_label.configure(foreground="#1D4ED8")
        self.output_path_var.set(str(res.archive_path))
        self.notes_var.set(f"Archived {res.file_count} files into {res.archive_path.name}.")
        self.progress_var.set(100.0)
        self._set_busy(False, f"Archive complete: {res.archive_path.name}")

    def on_decompress(self) -> None:
        if self._busy:
            return
        target = self.selected_path or self.last_compressed_path
        if not target:
            messagebox.showwarning("No Selection", "Please select a compressed file (.gz, .bz2, .xz, .zst, .br, .tar.zst).")
            return

        overwrite = self.overwrite_var.get()
        self.progress_var.set(0.0)
        self._set_busy(True, f"Decompressing '{target.name}'...")

        def worker() -> None:
            try:
                if target.name.lower().endswith(".tar.zst"):
                    dest = OUTPUT_DIR / f"{target.stem.replace('.tar', '')}_extracted"
                    res = extract_archive(
                        target,
                        destination_dir=dest,
                        overwrite=overwrite,
                        progress_callback=self._update_progress,
                    )
                    self._ui_queue.put(lambda r=res: self._on_extract_done(r))
                else:
                    res = decompress_file(
                        target,
                        overwrite=overwrite,
                        progress_callback=self._update_progress,
                    )
                    self._ui_queue.put(lambda r=res: self._on_decompress_done(r))
            except DFCError as exc:
                msg = str(exc)
                self._ui_queue.put(lambda m=msg: self._on_error(m))
            except Exception as exc:
                msg = f"Unexpected error: {exc}"
                self._ui_queue.put(lambda m=msg: self._on_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_decompress_done(self, res) -> None:
        self.codec_var.set(res.codec.upper())
        self.orig_size_var.set(format_size(res.decompressed_size))
        self.comp_size_var.set(format_size(res.compressed_size))
        self.ratio_var.set("—")
        self.time_var.set(f"{res.elapsed_seconds:.4f} s")
        self.output_path_var.set(str(res.output_path))
        self.notes_var.set(f"Restored SHA-256: {res.sha256_decompressed}")
        self.progress_var.set(100.0)
        self._set_busy(False, f"Decompressed to: {res.output_path.name}")

    def _on_extract_done(self, res) -> None:
        self.codec_var.set("TAR + ZSTD")
        self.time_var.set(f"{res.elapsed_seconds:.4f} s")
        self.output_path_var.set(str(res.destination_dir))
        self.notes_var.set(f"Extracted {res.extracted_files_count} files safely.")
        self.progress_var.set(100.0)
        self._set_busy(False, f"Extracted to: {res.destination_dir.name}")

    def on_verify(self) -> None:
        if self._busy:
            return
        target = self.last_manifest_path or self.selected_path
        if target and not target.name.endswith(MANIFEST_SUFFIX):
            candidate = Path(f"{target}{MANIFEST_SUFFIX}")
            if candidate.exists():
                target = candidate

        if not target:
            messagebox.showwarning("No Target", "Please select a .dfc.json manifest or compressed file to verify.")
            return

        self.progress_var.set(20.0)
        self._set_busy(True, f"Verifying '{target.name}'...")

        def worker() -> None:
            try:
                res = verify_compression(target)
                self._ui_queue.put(lambda r=res: self._on_verify_done(r))
            except DFCError as exc:
                msg = str(exc)
                self._ui_queue.put(lambda m=msg: self._on_error(m))
            except Exception as exc:
                msg = f"Unexpected error: {exc}"
                self._ui_queue.put(lambda m=msg: self._on_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_verify_done(self, res) -> None:
        self.codec_var.set(res.codec.upper())
        self.orig_size_var.set(format_size(res.expected_size))
        self.verify_var.set(res.status)
        self.verify_label.configure(foreground="#15803D" if res.passed else "#B91C1C")
        self.notes_var.set(res.message)
        self.progress_var.set(100.0)
        self._set_busy(False, f"Verification {res.status}")

    def _on_error(self, message: str) -> None:
        self.progress_var.set(0.0)
        self._set_busy(False, "Operation failed.")
        messagebox.showerror("DFC Error", message)


def launch_gui() -> None:
    """Launch the Tkinter GUI."""
    root = tk.Tk()
    DFCApp(root)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
