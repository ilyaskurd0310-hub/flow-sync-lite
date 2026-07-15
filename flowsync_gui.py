#!/usr/bin/env python3
"""
FlowSync Lite - Desktop App (GUI)
==================================
Double-clickable desktop application. Wraps the flowsync.py core engine
in a simple window with file pickers and a Generate button.

REQUIREMENTS:
    pip install mutagen
    (tkinter ships with Python already - no extra install needed)

RUN:
    python flowsync_gui.py

This file must sit in the SAME FOLDER as flowsync.py (it imports the
core engine from there).
"""

import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path

# Import the core engine we already built
import flowsync as engine


class FlowSyncApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("FlowSync Lite")
        self.geometry("640x520")
        self.resizable(False, False)
        self.configure(bg="#1e1e1e")

        self.script_path = tk.StringVar()
        self.images_path = tk.StringVar()
        self.voice_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.fps = tk.StringVar(value="30")

        self._build_ui()

    # ------------------------------------------------------------------
    def _build_ui(self):
        pad = {"padx": 16, "pady": 8}

        title = tk.Label(self, text="FlowSync Lite", font=("Segoe UI", 18, "bold"),
                          bg="#1e1e1e", fg="#ffffff")
        title.pack(anchor="w", **pad)

        subtitle = tk.Label(self, text="Automate image renaming + Premiere timeline generation",
                             font=("Segoe UI", 9), bg="#1e1e1e", fg="#999999")
        subtitle.pack(anchor="w", padx=16)

        self._picker_row("1. Script (.txt)", self.script_path, self._pick_script)
        self._picker_row("2. Images Folder", self.images_path, self._pick_images)
        self._picker_row("3. Voice File (.mp3/.wav)", self.voice_path, self._pick_voice)
        self._picker_row("4. Output Folder", self.output_path, self._pick_output)

        fps_row = tk.Frame(self, bg="#1e1e1e")
        fps_row.pack(fill="x", padx=16, pady=(4, 8))
        tk.Label(fps_row, text="FPS:", bg="#1e1e1e", fg="#cccccc").pack(side="left")
        tk.Entry(fps_row, textvariable=self.fps, width=6).pack(side="left", padx=8)

        self.generate_btn = tk.Button(self, text="Generate", font=("Segoe UI", 11, "bold"),
                                       bg="#3a7bfd", fg="white", activebackground="#2f63cc",
                                       relief="flat", height=2, command=self._on_generate)
        self.generate_btn.pack(fill="x", padx=16, pady=(8, 8))

        log_label = tk.Label(self, text="Log:", bg="#1e1e1e", fg="#cccccc")
        log_label.pack(anchor="w", padx=16)

        self.log_box = tk.Text(self, height=14, bg="#111111", fg="#00ff88",
                                font=("Consolas", 9), relief="flat")
        self.log_box.pack(fill="both", expand=True, padx=16, pady=(4, 16))
        self.log_box.configure(state="disabled")

    def _picker_row(self, label, var, command):
        row = tk.Frame(self, bg="#1e1e1e")
        row.pack(fill="x", padx=16, pady=4)
        tk.Label(row, text=label, width=22, anchor="w", bg="#1e1e1e", fg="#cccccc").pack(side="left")
        entry = tk.Entry(row, textvariable=var, width=40)
        entry.pack(side="left", padx=8)
        tk.Button(row, text="Browse", command=command).pack(side="left")

    # ------------------------------------------------------------------
    def _pick_script(self):
        path = filedialog.askopenfilename(filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            self.script_path.set(path)

    def _pick_images(self):
        path = filedialog.askdirectory()
        if path:
            self.images_path.set(path)

    def _pick_voice(self):
        path = filedialog.askopenfilename(filetypes=[("Audio files", "*.mp3 *.wav"), ("All files", "*.*")])
        if path:
            self.voice_path.set(path)

    def _pick_output(self):
        path = filedialog.askdirectory()
        if path:
            self.output_path.set(path)

    # ------------------------------------------------------------------
    def _log(self, text):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self.update_idletasks()

    def _on_generate(self):
        if not all([self.script_path.get(), self.images_path.get(),
                    self.voice_path.get(), self.output_path.get()]):
            messagebox.showerror("Missing input", "Please select all 4 inputs before generating.")
            return

        try:
            fps = int(self.fps.get())
        except ValueError:
            messagebox.showerror("Invalid FPS", "FPS must be a number.")
            return

        self.generate_btn.configure(state="disabled", text="Working...")
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

        thread = threading.Thread(target=self._run_pipeline, args=(fps,), daemon=True)
        thread.start()

    def _run_pipeline(self, fps):
        # Redirect the engine's print() calls into the log box
        class LogRedirect:
            def write(inner_self, text):
                if text.strip():
                    self.after(0, self._log, text.rstrip())
            def flush(inner_self):
                pass

        old_stdout = sys.stdout
        sys.stdout = LogRedirect()
        try:
            engine.run(
                self.script_path.get(),
                self.images_path.get(),
                self.voice_path.get(),
                self.output_path.get(),
                fps=fps,
            )
            self.after(0, lambda: messagebox.showinfo("Done", "FlowSync completed successfully!"))
        except Exception as e:
            self.after(0, self._log, f"\n❌ ERROR: {e}")
            self.after(0, lambda: messagebox.showerror("Error", str(e)))
        finally:
            sys.stdout = old_stdout
            self.after(0, lambda: self.generate_btn.configure(state="normal", text="Generate"))


if __name__ == "__main__":
    app = FlowSyncApp()
    app.mainloop()
