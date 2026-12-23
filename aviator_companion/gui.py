"""The companion's small window (tkinter, part of the standard Python install on Windows and macOS).

Choose file -> Flight -> review the sheet (tick the changes) -> Apply -> Open in slicer.
Settings and Library are their own small windows. The AI call runs on a worker thread, which
never touches Tk: it queues what to show, and the window's own thread picks that up.
"""
import os
import queue
import threading

from . import config, core, engine, slicers
from .cli import sheet_lines, KEY_WARNING

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # Linux without python3-tk
    tk = None

FILETYPES = [("3MF projects", "*.3mf"), ("Models (with presets set)", "*.stl *.step *.stp *.obj"), ("All files", "*.*")]


class App:
    def __init__(self, root, cfg_path):
        self.root, self.cfg_path = root, cfg_path
        self.c = config.load(cfg_path)
        self.flight = None
        self.saved_path = None
        root.title("Aviator")
        root.geometry("760x620")
        root.minsize(560, 420)
        top = ttk.Frame(root, padding=8)
        top.pack(fill="x")
        self.file = tk.StringVar()
        ttk.Entry(top, textvariable=self.file).pack(side="left", fill="x", expand=True)
        ttk.Button(top, text="Choose file...", command=self.choose).pack(side="left", padx=4)
        self.fly_btn = ttk.Button(top, text="Flight", command=self.fly)
        self.fly_btn.pack(side="left")
        opts = ttk.Frame(root, padding=(8, 0))
        opts.pack(fill="x")
        self.fresh = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Ask the AI again (ignore the saved answer)", variable=self.fresh).pack(side="left")
        ttk.Button(opts, text="Library", command=self.library).pack(side="right")
        ttk.Button(opts, text="Settings", command=self.settings).pack(side="right", padx=4)
        self.status = tk.StringVar(value="Choose a 3MF project and press Flight.")
        ttk.Label(root, textvariable=self.status, padding=8).pack(fill="x")
        mid = ttk.PanedWindow(root, orient="vertical")
        mid.pack(fill="both", expand=True, padx=8)
        tf = ttk.Frame(mid)
        self.tree = ttk.Treeview(tf, columns=("now", "new", "why"), show="tree headings", selectmode="none", height=8)
        for col, w, t in (("#0", 220, "Change"), ("now", 90, "Now"), ("new", 90, "New"), ("why", 300, "Why")):
            self.tree.heading(col, text=t)
            self.tree.column(col, width=w, stretch=col == "why")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Button-1>", self.toggle)
        mid.add(tf, weight=3)
        self.text = tk.Text(mid, height=10, wrap="word")
        mid.add(self.text, weight=2)
        bot = ttk.Frame(root, padding=8)
        bot.pack(fill="x")
        self.apply_btn = ttk.Button(bot, text="Apply ticked changes", command=self.apply, state="disabled")
        self.apply_btn.pack(side="left")
        self.open_btn = ttk.Button(bot, text="Open in slicer", command=self.open, state="disabled")
        self.open_btn.pack(side="left", padx=4)
        self.ticked = set()
        self.q = queue.Queue()
        self._poll()

    # ---- helpers ----------------------------------------------------------------------------
    def ui(self, fn, *a):
        """From any thread: run fn on the window's thread."""
        self.q.put((fn, a))

    def _poll(self):
        while True:
            try:
                fn, a = self.q.get_nowait()
            except queue.Empty:
                break
            fn(*a)
        self.root.after(100, self._poll)

    def set_status(self, s):
        self.ui(self.status.set, s)

    def choose(self):
        p = filedialog.askopenfilename(title="Choose a project", filetypes=FILETYPES)
        if p:
            self.file.set(p)

    # ---- Flight -----------------------------------------------------------------------------
    def fly(self, reuse_file=None):
        path = self.file.get().strip()
        if not path:
            return self.choose()
        self.fly_btn.config(state="disabled")
        self.apply_btn.config(state="disabled")
        self.open_btn.config(state="disabled")
        self.saved_path = None
        fresh = self.fresh.get()

        def confirm(msg):
            """From the worker: ask on the window's thread and wait for the answer."""
            box = {"done": threading.Event(), "yes": False}

            def ask():
                box["yes"] = messagebox.askyesno("Aviator", msg + "\n\nHave you saved your work there? Go on?", icon="warning")
                box["done"].set()
            self.ui(ask)
            box["done"].wait()
            return box["yes"]

        def work():
            try:
                f = engine.analyze(path, self.c, fresh=fresh, reuse_file=reuse_file, cfg_path=self.cfg_path,
                                   on_status=self.set_status, confirm=confirm)
                self.ui(self.show, f)
            except (engine.FlightError, ValueError, OSError) as e:
                self.ui(self.failed, str(e))
        threading.Thread(target=work, daemon=True).start()

    def failed(self, msg):
        self.fly_btn.config(state="normal")
        self.status.set(msg)

    def show(self, f):
        self.flight = f
        self.fly_btn.config(state="normal")
        self.tree.delete(*self.tree.get_children())
        rows = engine.applicable(f)
        self.ticked = {r["key"] for r in rows}
        for r in rows:
            cur = r.get("current")
            self.tree.insert("", "end", iid=r["key"], text="☑ " + r["label"], values=(cur if cur is not None else "?", r["set"], r.get("why") or ""))
        lines = sheet_lines(f)
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "\n".join(lines))
        self.apply_btn.config(state="normal" if rows else "disabled")
        rep = f.get("repeat")
        if rep and not rows:
            self.saved_path = rep["path"]
            self.open_btn.config(state="normal")
        self.status.set(f"{len(rows)} change(s) to review. Untick any you do not want, then Apply." if rows
                        else "Nothing to change." + (" This model is in your library." if rep else ""))

    def toggle(self, ev):
        iid = self.tree.identify_row(ev.y)
        if not iid:
            return
        label = self.tree.item(iid, "text")[2:]
        if iid in self.ticked:
            self.ticked.discard(iid)
            self.tree.item(iid, text="☐ " + label)
        else:
            self.ticked.add(iid)
            self.tree.item(iid, text="☑ " + label)

    def apply(self):
        if not self.flight or not self.ticked:
            return
        try:
            saved = engine.apply(self.flight, self.c, sorted(self.ticked))
        except (engine.FlightError, ValueError, OSError) as e:
            messagebox.showerror("Aviator", str(e))
            return
        self.saved_path = saved["path"]
        self.apply_btn.config(state="disabled")
        self.open_btn.config(state="normal")
        self.status.set(f"Saved {len(saved['applied'])} change(s) to {saved['path']}. Your file was not changed.")

    def open(self, path=None):
        p = path or self.saved_path
        if not p:
            return
        try:
            sl = engine.open_copy(p, self.c, (self.flight or {}).get("origin"))
            self.status.set(f"Opening in {os.path.basename(sl['path'])}")
        except engine.FlightError as e:
            messagebox.showerror("Aviator", str(e))

    # ---- Library ----------------------------------------------------------------------------
    def library(self):
        w = tk.Toplevel(self.root)
        w.title("Aviator library")
        lib = core.library_dir(self.c)
        ttk.Label(w, text=lib, padding=6).pack(fill="x")
        lb = ttk.Treeview(w, columns=("printer", "saved"), show="tree headings", height=14)
        for col, t, wd in (("#0", "Copy", 300), ("printer", "Printer", 180), ("saved", "Saved", 150)):
            lb.heading(col, text=t)
            lb.column(col, width=wd)
        for r in core.list_library(lib):
            lb.insert("", "end", iid=os.path.join(r["_dir"], r["file"]), text=r["file"], values=(r.get("printer") or "", r.get("saved_at") or ""))
        lb.pack(fill="both", expand=True, padx=6)

        def open_sel():
            for iid in lb.selection():
                self.open(iid)
        ttk.Button(w, text="Open in slicer", command=open_sel).pack(pady=6)

    # ---- Settings ---------------------------------------------------------------------------
    def settings(self):
        c = self.c
        w = tk.Toplevel(self.root)
        w.title("Aviator settings")
        frm = ttk.Frame(w, padding=10)
        frm.pack(fill="both", expand=True)
        prov = tk.StringVar(value=core.provider_of(c.get("provider")))
        key = tk.StringVar()
        model = tk.StringVar(value=core.model_for(c, prov.get()))
        lib = tk.StringVar(value=c.get("libraryDir") or "")
        slicer = tk.StringVar(value=(c.get("slicer") or {}).get("path") or "")
        keyinfo = tk.StringVar()

        def refresh(*_):
            k, src = core.key_for(c, prov.get())
            keyinfo.set(f"Saved key ends in …{k[-4:]}" + (" (from the environment)" if src == "env" else "") if k else "No key saved")
            model.set(core.model_for(c, prov.get()))
            model_box.config(values=list(core.PROVIDERS[prov.get()]["models"]))
        model_box = ttk.Combobox(frm, textvariable=model)
        rows = [("AI provider", ttk.Combobox(frm, textvariable=prov, values=list(core.PROVIDERS), state="readonly")),
                ("API key (blank keeps it)", ttk.Entry(frm, textvariable=key, show="•", width=48)),
                ("", ttk.Label(frm, textvariable=keyinfo)),
                ("Model", model_box),
                ("Library folder (blank = default)", ttk.Entry(frm, textvariable=lib, width=48)),
                ("Slicer program (blank = find it)", ttk.Entry(frm, textvariable=slicer, width=48))]
        for i, (lab, wid) in enumerate(rows):
            ttk.Label(frm, text=lab).grid(row=i, column=0, sticky="w", pady=2)
            wid.grid(row=i, column=1, sticky="we", pady=2)
        prov.trace_add("write", refresh)
        refresh()
        found = slicers.detect()
        ttk.Label(frm, text="Found: " + (", ".join(x["label"] for x in found) or "no slicer in the usual places"),
                  wraplength=420).grid(row=len(rows), column=0, columnspan=2, sticky="w", pady=4)
        ttk.Label(frm, text=KEY_WARNING.format(path=self.cfg_path), wraplength=420, foreground="#a33").grid(
            row=len(rows) + 1, column=0, columnspan=2, sticky="w", pady=4)

        def save():
            try:
                config.set_value(c, "provider", prov.get())
                if key.get().strip():
                    config.set_key(c, prov.get(), key.get())
                config.set_value(c, "model", model.get())
                if lib.get().strip():
                    config.set_value(c, "library", lib.get())
                else:
                    c.pop("libraryDir", None)
                if slicer.get().strip():
                    config.set_value(c, "slicer", slicer.get())
                else:
                    c.get("slicer", {}).pop("path", None)
                config.save(c, self.cfg_path)
            except (ValueError, OSError) as e:
                messagebox.showerror("Aviator", str(e), parent=w)
                return
            w.destroy()
        ttk.Button(frm, text="Save", command=save).grid(row=len(rows) + 2, column=1, sticky="e", pady=6)
        ttk.Label(frm, text="House rules: use the command line (config set house.infill 12, config set preset farm).",
                  wraplength=420).grid(row=len(rows) + 3, column=0, columnspan=2, sticky="w")


def main(cfg_path=None):
    if tk is None:
        print("The window needs Python's tkinter (on Linux: install python3-tk). The command line works without it; run with --help.")
        return 1
    root = tk.Tk()
    App(root, cfg_path or config.config_path())
    root.mainloop()
    return 0
