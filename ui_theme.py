import tkinter as tk
from tkinter import ttk


BACKGROUND = "#171c26"
SURFACE = "#222c3b"
FOREGROUND = "#eef3fa"
MUTED = "#aab8cb"
ACCENT = "#577bd5"
BUTTON = "#303e52"
LIGHT = False

COLORS = {
    "#171c26": "#edf2f8", "#222c3b": "#ffffff", "#eef3fa": "#1e293b",
    "#f2f5fa": "#1f3045", "#dce4ef": "#283a50", "#aab8cb": "#51637a",
    "#303e52": "#d4deeb", "#303b4d": "#d1dce9", "#465872": "#c4d4e8",
    "#465a76": "#bdcde0", "#46556b": "#b7c9dd", "#77869c": "#7c8998",
}


def configure(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("Piano.TCombobox", fieldbackground=SURFACE, background=BUTTON,
                    foreground=FOREGROUND, arrowcolor=FOREGROUND, bordercolor=BUTTON,
                    lightcolor=BUTTON, darkcolor=BUTTON, padding=4)
    style.map("Piano.TCombobox", fieldbackground=[("readonly", SURFACE)],
              foreground=[("readonly", FOREGROUND)], background=[("active", "#40536d")])
    root.option_add("*TCombobox*Listbox.background", SURFACE)
    root.option_add("*TCombobox*Listbox.foreground", FOREGROUND)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)


def button_style(primary=False):
    return {"bg": ACCENT if primary else BUTTON, "fg": FOREGROUND,
            "activebackground": "#6b8ce0" if primary else "#465a76",
            "activeforeground": "white", "disabledforeground": "#77869c",
            "relief": "flat", "bd": 0, "font": ("Segoe UI", 9, "bold"),
            "padx": 12, "pady": 7, "cursor": "hand2", "highlightthickness": 0}


def section_label(parent, text):
    return tk.Label(parent, text=text, bg=BACKGROUND, fg=MUTED, font=("Segoe UI", 8, "bold"))


def apply(widget):
    mapping = COLORS if LIGHT else {value: key for key, value in COLORS.items()}
    for option in ("background", "foreground", "activebackground", "activeforeground", "disabledforeground",
                   "troughcolor", "selectbackground", "selectforeground", "insertbackground", "selectcolor"):
        try:
            current = str(widget.cget(option)).lower()
            if current in mapping:
                widget.configure(**{option: mapping[current]})
        except tk.TclError:
            pass
    for child in widget.winfo_children():
        apply(child)


def set_theme(root, light):
    global LIGHT, BACKGROUND, SURFACE, FOREGROUND, MUTED, BUTTON
    LIGHT = light
    BACKGROUND = COLORS["#171c26"] if light else "#171c26"
    SURFACE = COLORS["#222c3b"] if light else "#222c3b"
    FOREGROUND = COLORS["#eef3fa"] if light else "#eef3fa"
    MUTED = COLORS["#aab8cb"] if light else "#aab8cb"
    BUTTON = COLORS["#303e52"] if light else "#303e52"
    configure(root)
    apply(root)
