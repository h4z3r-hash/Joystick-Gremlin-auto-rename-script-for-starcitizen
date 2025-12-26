#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
GREMLIN XML RENAMER - GUI (EN) + DRAG & DROP (WINDOWS)

WHAT IT DOES:
- READS STAR CITIZEN ACTIONMAPS (LAYOUT XML) AND EXTRACTS MAPPED ACTION NAMES
- USES THOSE MAPPINGS TO RENAME (SET 'description' ATTRIBUTES) ON ASSIGNED OBJECTS
  IN A JOYSTICK GREMLIN PROFILE XML (BUTTONS/AXES THAT REMAP TO VJOY)

IMPORTANT:
- ORIGINAL FILES REMAIN UNCHANGED (THE PROGRAM WRITES A NEW OUTPUT XML)
"""

import os
import re
import sys
import json
from pathlib import Path
from collections import defaultdict
import xml.etree.ElementTree as ET
from xml.dom import minidom

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# =========================
# DEFAULT PATHS (WINDOWS)
# =========================
DEFAULT_SC_MAPPINGS_DIR = r"C:\Program Files\Roberts Space Industries\StarCitizen\LIVE\user\client\0\controls\mappings"
DEFAULT_GREMLIN_DIR_TEMPLATE = r"C:\Users\{user}\Joystick Gremlin"

# =========================
# Axis mapping (Gremlin/vJoy axis number -> SC token)
# Change if your vJoy axes are numbered differently.
# =========================
AXIS_NUM_TO_TOKEN = {
    1: "x",
    2: "y",
    3: "z",
    4: "rotx",
    5: "roty",
    6: "rotz",
    7: "slider",
    8: "slider2",
}

# =========================
# Drag & Drop (optional)
# =========================
DND_OK = False
TkBase = tk.Tk
try:
    # pip install tkinterdnd2
    from tkinterdnd2 import DND_FILES, TkinterDnD
    TkBase = TkinterDnD.Tk
    DND_OK = True
except Exception:
    DND_OK = False


# -------------------------
# CORE HELPERS
# -------------------------
def dedupe_preserve_order(items):
    seen = set()
    out = []
    for x in items:
        if x not in seen:
            out.append(x)
            seen.add(x)
    return out


def pretty_write_xml(tree: ET.ElementTree, out_path: Path):
    xml_bytes = ET.tostring(tree.getroot(), encoding="utf-8")
    pretty = minidom.parseString(xml_bytes).toprettyxml(indent="  ", encoding="utf-8")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(pretty)


def list_xml_files(folder: Path, recursive: bool = False):
    if not folder.exists():
        return []
    pattern = "**/*.xml" if recursive else "*.xml"
    return sorted([p for p in folder.glob(pattern) if p.is_file()])


def parse_layout(layout_path: Path):
    """
    Returns:
      btn_map[(vjoy, button)] = [action_name...]
      axis_map[(vjoy, axis_token)] = [action_name...]
    """
    tree = ET.parse(layout_path)
    root = tree.getroot()

    btn_map = defaultdict(list)
    axis_map = defaultdict(list)

    for act in root.findall(".//action"):
        action_name = (act.attrib.get("name") or "").strip()
        if not action_name:
            continue

        for rb in act.findall("rebind"):
            inp = (rb.attrib.get("input") or "").strip()
            if not inp:
                continue

            m_btn = re.fullmatch(r"js(\d+)_button(\d+)", inp)
            if m_btn:
                vjoy = int(m_btn.group(1))
                btn = int(m_btn.group(2))
                btn_map[(vjoy, btn)].append(action_name)
                continue

            m_axis = re.fullmatch(r"js(\d+)_([A-Za-z0-9]+)", inp)
            if m_axis:
                vjoy = int(m_axis.group(1))
                axis_token = m_axis.group(2).lower()
                axis_map[(vjoy, axis_token)].append(action_name)
                continue

    btn_map = {k: dedupe_preserve_order(v) for k, v in btn_map.items()}
    axis_map = {k: dedupe_preserve_order(v) for k, v in axis_map.items()}
    return btn_map, axis_map


def update_hotas(hotas_path: Path, btn_map, axis_map):
    """
    Updates description on <button> and <axis> based on <remap ...>.
    Returns: (tree, stats)
    """
    tree = ET.parse(hotas_path)
    root = tree.getroot()

    updated_buttons = 0
    updated_axes = 0

    missing_button_remaps = set()
    missing_axis_remaps = set()

    # BUTTONS
    for btn_el in root.findall(".//button"):
        labels = []
        remaps = btn_el.findall(".//remap")
        for rem in remaps:
            if "vjoy" in rem.attrib and "button" in rem.attrib:
                v = int(rem.attrib["vjoy"])
                b = int(rem.attrib["button"])
                found = btn_map.get((v, b), [])
                if not found:
                    missing_button_remaps.add((v, b))
                labels.extend(found)

        labels = dedupe_preserve_order(labels)
        if labels:
            btn_el.set("description", " / ".join(labels))
            updated_buttons += 1

    # AXES
    for axis_el in root.findall(".//axis"):
        labels = []
        remaps = axis_el.findall(".//remap")
        for rem in remaps:
            if "vjoy" in rem.attrib and "axis" in rem.attrib:
                v = int(rem.attrib["vjoy"])
                axis_num = int(rem.attrib["axis"])
                token = AXIS_NUM_TO_TOKEN.get(axis_num)
                if not token:
                    missing_axis_remaps.add((v, axis_num, "unknown_axis_num"))
                    continue

                found = axis_map.get((v, token), [])
                if not found:
                    missing_axis_remaps.add((v, axis_num, token))
                labels.extend(found)

        labels = dedupe_preserve_order(labels)
        if labels:
            axis_el.set("description", " / ".join(labels))
            updated_axes += 1

    stats = {
        "updated_buttons": updated_buttons,
        "updated_axes": updated_axes,
        "missing_button_remaps": sorted(missing_button_remaps),
        "missing_axis_remaps": sorted(missing_axis_remaps),
    }
    return tree, stats


# -------------------------
# CONFIG (PERSIST DEFAULTS)
# -------------------------
def _app_dir() -> Path:
    # When frozen by PyInstaller, sys.argv[0] points to the .exe path.
    return Path(sys.argv[0]).resolve().parent


def _config_path() -> Path:
    return _app_dir() / "rename_gui_config.json"


def load_config() -> dict:
    p = _config_path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict) -> None:
    p = _config_path()
    try:
        p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        # silently ignore
        pass


# -------------------------
# DRAG & DROP PATH NORMALIZER
# -------------------------
def _normalize_drop_path(data: str) -> str:
    """
    tkinterdnd2 may provide:
      - {C:\path with spaces\file.xml}
      - C:\path\file.xml
      - multiple items separated by spaces
    We take the first and remove { } if present.
    """
    s = (data or "").strip()
    if not s:
        return ""
    if s.startswith("{"):
        end = s.find("}")
        if end != -1:
            return s[1:end]
    return s.split()[0]


# -------------------------
# GUI
# -------------------------
class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("GREMLIN XML RENAMER (GUI)")
        self.root.minsize(980, 620)

        self.user = os.environ.get("USERNAME", "USER")
        self.default_gremlin_dir = DEFAULT_GREMLIN_DIR_TEMPLATE.format(user=self.user)

        self.cfg = load_config()

        # Vars (use config if present, else defaults)
        self.sc_dir_var = tk.StringVar(value=self.cfg.get("sc_folder", DEFAULT_SC_MAPPINGS_DIR))
        self.gr_dir_var = tk.StringVar(value=self.cfg.get("gremlin_folder", self.default_gremlin_dir))

        self.layout_var = tk.StringVar(value=self.cfg.get("layout_file", ""))
        self.hotas_var = tk.StringVar(value=self.cfg.get("gremlin_file", ""))
        self.out_var = tk.StringVar(value=self.cfg.get("output_file", ""))

        self.layout_files = []
        self.hotas_files = []

        self._build_ui()
        self.refresh_lists()

        # If config output exists, keep it; otherwise autofill later
        if not self.out_var.get().strip():
            self.autofill_output()

    def _build_ui(self):
        pad = {"padx": 8, "pady": 6}

        main = ttk.Frame(self.root)
        main.pack(fill="both", expand=True)

        # FOLDERS
        folders = ttk.LabelFrame(main, text="FOLDERS")
        folders.pack(fill="x", **pad)

        # SC folder row
        row1 = ttk.Frame(folders)
        row1.pack(fill="x", padx=10, pady=6)
        ttk.Label(row1, text="STAR CITIZEN MAPPINGS FOLDER:").pack(side="left")
        self.sc_entry = ttk.Entry(row1, textvariable=self.sc_dir_var)
        self.sc_entry.pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(row1, text="BROWSE…", command=self.browse_sc_dir).pack(side="left")
        ttk.Button(row1, text="OPEN", command=lambda: self.open_in_explorer(self.sc_dir_var.get())).pack(side="left", padx=(6, 0))

        # Gremlin folder row
        row2 = ttk.Frame(folders)
        row2.pack(fill="x", padx=10, pady=6)
        ttk.Label(row2, text="JOYSTICK GREMLIN PROFILE FOLDER:").pack(side="left")
        self.gr_entry = ttk.Entry(row2, textvariable=self.gr_dir_var)
        self.gr_entry.pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(row2, text="BROWSE…", command=self.browse_gr_dir).pack(side="left")
        ttk.Button(row2, text="OPEN", command=lambda: self.open_in_explorer(self.gr_dir_var.get())).pack(side="left", padx=(6, 0))

        # Info row
        info = ttk.Frame(folders)
        info.pack(fill="x", padx=10, pady=(2, 8))

        info_text = (
            "ORIGINAL FILES REMAIN INTACT. THIS TOOL CREATES A NEW OUTPUT XML.\n"
            "IT EXTRACTS MAPPED ACTION NAMES FROM STAR CITIZEN AND USES THEM TO RENAME ASSIGNED OBJECTS IN A GREMLIN PROFILE."
        )
        ttk.Label(info, text=info_text, justify="left").pack(side="left")

        right_actions = ttk.Frame(info)
        right_actions.pack(side="right")
        ttk.Button(right_actions, text="REFRESH LISTS", command=self.refresh_lists).pack(side="right")

        if not DND_OK:
            ttk.Label(
                folders,
                text="DRAG & DROP DISABLED (INSTALL: pip install tkinterdnd2).",
                foreground="#b00020"
            ).pack(anchor="w", padx=10, pady=(0, 8))
        else:
            ttk.Label(
                folders,
                text="DRAG & DROP ENABLED: DROP FOLDERS OR XML FILES ON THE FIELDS.",
                foreground="#0a6"
            ).pack(anchor="w", padx=10, pady=(0, 8))

        # FILE SELECTION
        files = ttk.LabelFrame(main, text="FILE SELECTION")
        files.pack(fill="x", **pad)

        # Layout row
        row4 = ttk.Frame(files)
        row4.pack(fill="x", padx=10, pady=6)
        ttk.Label(row4, text="SELECT LAYOUT:").pack(side="left")

        self.layout_combo = ttk.Combobox(row4, textvariable=self.layout_var, state="readonly")
        self.layout_combo.pack(side="left", fill="x", expand=True, padx=8)

        ttk.Button(row4, text="CHOOSE…", command=self.browse_layout_file).pack(side="left")
        ttk.Button(row4, text="SET DEFAULT", command=self.set_default_layout).pack(side="left", padx=(6, 0))

        # Gremlin profile row
        row5 = ttk.Frame(files)
        row5.pack(fill="x", padx=10, pady=6)
        ttk.Label(row5, text="SELECT GREMLIN PROFILE:").pack(side="left")

        self.hotas_combo = ttk.Combobox(row5, textvariable=self.hotas_var, state="readonly")
        self.hotas_combo.pack(side="left", fill="x", expand=True, padx=8)

        ttk.Button(row5, text="CHOOSE…", command=self.browse_hotas_file).pack(side="left")
        ttk.Button(row5, text="SET DEFAULT", command=self.set_default_hotas).pack(side="left", padx=(6, 0))

        # Output row
        row6 = ttk.Frame(files)
        row6.pack(fill="x", padx=10, pady=6)
        ttk.Label(row6, text="OUTPUT (XML):").pack(side="left")

        self.out_entry = ttk.Entry(row6, textvariable=self.out_var)
        self.out_entry.pack(side="left", fill="x", expand=True, padx=8)

        ttk.Button(row6, text="SAVE AS…", command=self.browse_out_file).pack(side="left")
        ttk.Button(row6, text="SET DEFAULT", command=self.set_default_output).pack(side="left", padx=(6, 0))

        # Actions
        actions = ttk.Frame(main)
        actions.pack(fill="x", **pad)

        ttk.Button(actions, text="AUTO OUTPUT", command=self.autofill_output).pack(side="right")
        ttk.Button(actions, text="RUN", command=self.run).pack(side="right", padx=(0, 8))

        # Log
        logf = ttk.LabelFrame(main, text="LOG")
        logf.pack(fill="both", expand=True, **pad)

        self.log = tk.Text(logf, height=14, wrap="word")
        self.log.pack(fill="both", expand=True, padx=10, pady=10)

        self._install_dnd()

    def _install_dnd(self):
        if not DND_OK:
            return

        def bind_drop(widget, handler):
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", handler)

        bind_drop(self.sc_entry, self.on_drop_sc)
        bind_drop(self.gr_entry, self.on_drop_gr)
        bind_drop(self.layout_combo, self.on_drop_layout)
        bind_drop(self.hotas_combo, self.on_drop_hotas)
        bind_drop(self.out_entry, self.on_drop_out)

    def logln(self, s=""):
        self.log.insert("end", str(s) + "\n")
        self.log.see("end")

    def open_in_explorer(self, path: str):
        p = Path(path)
        if p.exists():
            try:
                os.startfile(str(p))
            except Exception:
                pass

    # -------------------------
    # Browse
    # -------------------------
    def browse_sc_dir(self):
        d = filedialog.askdirectory(title="SELECT STAR CITIZEN MAPPINGS FOLDER", initialdir=self.sc_dir_var.get() or "C:\\")
        if d:
            self.sc_dir_var.set(d)
            self.refresh_lists()

    def browse_gr_dir(self):
        d = filedialog.askdirectory(title="SELECT JOYSTICK GREMLIN PROFILE FOLDER", initialdir=self.gr_dir_var.get() or "C:\\")
        if d:
            self.gr_dir_var.set(d)
            self.refresh_lists()

    def browse_layout_file(self):
        f = filedialog.askopenfilename(
            title="SELECT LAYOUT XML (STAR CITIZEN ACTIONMAPS)",
            initialdir=self.sc_dir_var.get() or "C:\\",
            filetypes=[("XML", "*.xml")]
        )
        if f:
            self.layout_var.set(f)
            self.autofill_output()

    def browse_hotas_file(self):
        f = filedialog.askopenfilename(
            title="SELECT GREMLIN PROFILE XML",
            initialdir=self.gr_dir_var.get() or "C:\\",
            filetypes=[("XML", "*.xml")]
        )
        if f:
            self.hotas_var.set(f)
            self.autofill_output()

    def browse_out_file(self):
        initial = self.out_var.get() or ""
        initdir = str(Path(initial).parent) if initial else (self.gr_dir_var.get() or "C:\\")
        f = filedialog.asksaveasfilename(
            title="SELECT OUTPUT XML",
            initialdir=initdir,
            defaultextension=".xml",
            filetypes=[("XML", "*.xml")]
        )
        if f:
            self.out_var.set(f)

    # -------------------------
    # Lists (NON-RECURSIVE: SUBFOLDERS REMOVED)
    # -------------------------
    def refresh_lists(self):
        sc_dir = Path(self.sc_dir_var.get())
        gr_dir = Path(self.gr_dir_var.get())

        recursive = False  # REMOVED PER REQUEST

        self.layout_files = list_xml_files(sc_dir, recursive=recursive)
        self.hotas_files = list_xml_files(gr_dir, recursive=recursive)

        # Heuristic sort: layouts first
        sc_sorted = sorted(self.layout_files, key=lambda p: (0 if "layout" in p.name.lower() else 1, p.name.lower()))
        # Heuristic sort: hotas/gremlin first
        gr_sorted = sorted(self.hotas_files, key=lambda p: (0 if any(k in p.name.lower() for k in ("hotas", "gremlin", "profile")) else 1, p.name.lower()))

        sc_values = [str(p) for p in sc_sorted]
        gr_values = [str(p) for p in gr_sorted]

        self.layout_combo["values"] = sc_values
        self.hotas_combo["values"] = gr_values

        # If current selection not available, auto-select first
        if self.layout_var.get().strip() and self.layout_var.get() not in sc_values:
            self.layout_var.set("")
        if self.hotas_var.get().strip() and self.hotas_var.get() not in gr_values:
            self.hotas_var.set("")

        if not self.layout_var.get() and sc_values:
            self.layout_var.set(sc_values[0])
        if not self.hotas_var.get() and gr_values:
            self.hotas_var.set(gr_values[0])

        self.autofill_output()

    def autofill_output(self):
        hotas = self.hotas_var.get().strip()
        if not hotas:
            return
        hp = Path(hotas)
        if hp.exists():
            default_out = hp.with_name(hp.stem + "_renamed.xml")
            # Only autofill if output is empty
            if not self.out_var.get().strip():
                self.out_var.set(str(default_out))

    # -------------------------
    # Set Default buttons
    # -------------------------
    def set_default_layout(self):
        p = self.layout_var.get().strip()
        if not p:
            messagebox.showwarning("WARNING", "NO LAYOUT SELECTED.")
            return
        self.cfg["layout_file"] = p
        # also save folders as convenience
        self.cfg["sc_folder"] = self.sc_dir_var.get().strip()
        save_config(self.cfg)
        messagebox.showinfo("OK", "DEFAULT LAYOUT SAVED.")

    def set_default_hotas(self):
        p = self.hotas_var.get().strip()
        if not p:
            messagebox.showwarning("WARNING", "NO GREMLIN PROFILE SELECTED.")
            return
        self.cfg["gremlin_file"] = p
        self.cfg["gremlin_folder"] = self.gr_dir_var.get().strip()
        save_config(self.cfg)
        messagebox.showinfo("OK", "DEFAULT GREMLIN PROFILE SAVED.")

    def set_default_output(self):
        p = self.out_var.get().strip()
        if not p:
            messagebox.showwarning("WARNING", "NO OUTPUT FILE SELECTED.")
            return
        self.cfg["output_file"] = p
        save_config(self.cfg)
        messagebox.showinfo("OK", "DEFAULT OUTPUT SAVED.")

    # -------------------------
    # Drag & Drop handlers
    # -------------------------
    def on_drop_sc(self, event):
        p = _normalize_drop_path(event.data)
        if not p:
            return
        path = Path(p)
        if path.is_file():
            path = path.parent
        self.sc_dir_var.set(str(path))
        self.refresh_lists()

    def on_drop_gr(self, event):
        p = _normalize_drop_path(event.data)
        if not p:
            return
        path = Path(p)
        if path.is_file():
            path = path.parent
        self.gr_dir_var.set(str(path))
        self.refresh_lists()

    def on_drop_layout(self, event):
        p = _normalize_drop_path(event.data)
        if p and p.lower().endswith(".xml"):
            self.layout_var.set(p)
            self.autofill_output()

    def on_drop_hotas(self, event):
        p = _normalize_drop_path(event.data)
        if p and p.lower().endswith(".xml"):
            self.hotas_var.set(p)
            self.autofill_output()

    def on_drop_out(self, event):
        p = _normalize_drop_path(event.data)
        if not p:
            return
        path = Path(p)
        # If dropping a folder, create default output name inside it
        if path.is_dir():
            hotas = self.hotas_var.get().strip()
            if hotas:
                hp = Path(hotas)
                name = (hp.stem + "_renamed.xml") if hp.name else "output_renamed.xml"
                self.out_var.set(str(path / name))
            else:
                self.out_var.set(str(path / "output_renamed.xml"))
        else:
            self.out_var.set(p)

    # -------------------------
    # Run
    # -------------------------
    def run(self):
        self.log.delete("1.0", "end")

        layout = self.layout_var.get().strip()
        hotas = self.hotas_var.get().strip()
        outp = self.out_var.get().strip()

        if not layout:
            messagebox.showerror("ERROR", "PLEASE SELECT A LAYOUT XML.")
            return
        if not hotas:
            messagebox.showerror("ERROR", "PLEASE SELECT A GREMLIN PROFILE XML.")
            return
        if not outp:
            messagebox.showerror("ERROR", "PLEASE SELECT AN OUTPUT FILE.")
            return

        layout_path = Path(layout)
        hotas_path = Path(hotas)
        out_path = Path(outp)

        self.logln("=== GREMLIN XML RENAMER (GUI) ===")
        self.logln(f"PYTHON: {sys.executable}")
        self.logln("")
        self.logln("ORIGINAL FILES REMAIN INTACT. THIS TOOL CREATES A NEW OUTPUT XML.")
        self.logln("IT EXTRACTS MAPPED ACTION NAMES FROM STAR CITIZEN AND USES THEM TO RENAME ASSIGNED OBJECTS IN A GREMLIN PROFILE.")
        self.logln("")
        self.logln("--- PROCESSING ---")
        self.logln(f"LAYOUT:  {layout_path}")
        self.logln(f"PROFILE: {hotas_path}")
        self.logln(f"OUTPUT:  {out_path}")
        self.logln("")

        try:
            btn_map, axis_map = parse_layout(layout_path)
            tree, stats = update_hotas(hotas_path, btn_map, axis_map)
            pretty_write_xml(tree, out_path)
        except ET.ParseError as e:
            self.logln(f"[ERROR] INVALID XML: {e}")
            messagebox.showerror("XML ERROR", f"INVALID XML:\n{e}")
            return
        except Exception as e:
            self.logln(f"[ERROR] {type(e).__name__}: {e}")
            messagebox.showerror("ERROR", f"{type(e).__name__}:\n{e}")
            return

        self.logln("[OK] DONE.")
        self.logln(f"UPDATED BUTTONS: {stats['updated_buttons']}")
        self.logln(f"UPDATED AXES:    {stats['updated_axes']}")

        miss_btn = stats["missing_button_remaps"]
        miss_ax = stats["missing_axis_remaps"]

        self.logln("")
        self.logln(f"BUTTON REMAPS WITH NO MATCH IN LAYOUT: {len(miss_btn)}")
        if miss_btn:
            for v, b in miss_btn[:30]:
                self.logln(f"  - VJOY{v} BUTTON{b}")
            if len(miss_btn) > 30:
                self.logln(f"  ... +{len(miss_btn) - 30} MORE")

        self.logln("")
        self.logln(f"AXIS REMAPS WITH NO MATCH IN LAYOUT: {len(miss_ax)}")
        if miss_ax:
            for v, axis_num, token in miss_ax[:30]:
                self.logln(f"  - VJOY{v} AXIS{axis_num} (TOKEN={token})")
            if len(miss_ax) > 30:
                self.logln(f"  ... +{len(miss_ax) - 30} MORE")

        self.logln("")
        self.logln("DONE.")
        messagebox.showinfo("OK", "COMPLETED SUCCESSFULLY!")


def main():
    root = TkBase()
    try:
        style = ttk.Style(root)
        for candidate in ("vista", "xpnative", "clam"):
            if candidate in style.theme_names():
                style.theme_use(candidate)
                break
    except Exception:
        pass

    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
