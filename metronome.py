import time
import tkinter as tk
from tkinter import ttk
import ui_theme


class Metronome:
    def __init__(self, root, send, on_state, visible=True):
        self.root = root
        self.send = send
        self.on_state = on_state
        self.running = False
        self.timer = None
        self.beat = 0
        self.deadline = 0.0
        self.window = tk.Toplevel(root)
        if not visible:
            self.window.withdraw()
        self.window.transient(root)
        self.window.title("Metronome")
        self.window.resizable(False, False)
        self.window.configure(bg=ui_theme.BACKGROUND, padx=24, pady=20)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        label_style = {"bg": ui_theme.BACKGROUND, "fg": ui_theme.FOREGROUND, "font": ("Segoe UI", 10)}
        self.tempo = tk.StringVar(value="120")
        self.beats = tk.StringVar(value="4")
        self.accents = [tk.BooleanVar(value=number == 1) for number in range(1, 13)]
        tk.Label(self.window, text="Metronome", bg=ui_theme.BACKGROUND, fg=ui_theme.FOREGROUND,
                 font=("Segoe UI", 16, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
        tk.Label(self.window, text="Set the tempo and choose accent beats.", bg=ui_theme.BACKGROUND,
                 fg=ui_theme.MUTED, font=("Segoe UI", 9)).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 12))
        tk.Label(self.window, text="Tempo (BPM)", **label_style).grid(row=2, column=0, sticky="w", pady=6)
        ttk.Combobox(self.window, textvariable=self.tempo, values=tuple(range(40, 241)),
                     state="readonly", width=7, style="Piano.TCombobox").grid(row=2, column=1, sticky="e", padx=(20, 0))
        tk.Label(self.window, text="Beats per bar", **label_style).grid(row=3, column=0, sticky="w", pady=6)
        self.beats_box = ttk.Combobox(self.window, textvariable=self.beats, values=tuple(range(1, 13)),
                                      state="readonly", width=7, style="Piano.TCombobox")
        self.beats_box.grid(row=3, column=1, sticky="e")
        self.beats_box.bind("<<ComboboxSelected>>", self.update_accents)
        tk.Label(self.window, text="Accent beats", **label_style).grid(row=4, column=0, columnspan=2, sticky="w", pady=(12, 6))
        self.accent_frame = tk.Frame(self.window, bg=ui_theme.BACKGROUND)
        self.accent_frame.grid(row=5, column=0, columnspan=2, sticky="w")
        self.accent_buttons = []
        for number, variable in enumerate(self.accents, start=1):
            button = tk.Checkbutton(self.accent_frame, text=str(number), variable=variable,
                                    bg=ui_theme.BUTTON, fg=ui_theme.FOREGROUND, selectcolor=ui_theme.ACCENT,
                                    activebackground="#465a76", activeforeground="white", indicatoron=False,
                                    relief="flat", bd=0, width=3, pady=5, cursor="hand2",
                                    font=("Segoe UI", 9, "bold"), highlightthickness=0)
            self.accent_buttons.append(button)
        self.update_accents()
        tk.Label(self.window, text="Volume", **label_style).grid(row=6, column=0, sticky="w", pady=(12, 6))
        self.volume = tk.Scale(self.window, from_=0, to=127, orient="horizontal", length=130,
                               showvalue=False, bg="#171c26", fg="#dce4ef", troughcolor="#46556b",
                               activebackground="#9bb9e8", highlightthickness=0, bd=0,
                               command=self.update_volume)
        self.volume.set(90)
        self.volume.grid(row=6, column=1, sticky="e", pady=(12, 0))
        self.beat_label = tk.Label(self.window, text="Beat: —", **label_style)
        self.beat_label.grid(row=7, column=0, sticky="w", pady=(16, 0))
        self.button = tk.Button(self.window, text="Start", command=self.toggle, **ui_theme.button_style(primary=True))
        self.button.grid(row=7, column=1, sticky="e", pady=(16, 0))
        self.update_volume()
        ui_theme.apply(self.window)

    def update_accents(self, event=None):
        count = int(self.beats.get())
        for index, button in enumerate(self.accent_buttons):
            if index < count:
                button.grid(row=index // 6, column=index % 6, sticky="w", padx=(0, 4))
            else:
                button.grid_remove()
                self.accents[index].set(False)

    def update_volume(self, value=None):
        self.send(0xB9 | (7 << 8) | (self.volume.get() << 16))

    def show(self):
        self.window.deiconify()
        self.window.lift()

    def toggle(self):
        if self.running:
            self.stop()
            return
        self.running = True
        self.beat = 0
        self.deadline = time.monotonic()
        self.button.config(text="Stop")
        self.on_state(True)
        self.tick()

    def tick(self):
        if not self.running:
            return
        self.beat = self.beat % int(self.beats.get()) + 1
        accented = self.accents[self.beat - 1].get()
        note = 76 if accented else 77
        self.send(0x99 | (note << 8) | ((115 if accented else 90) << 16))
        self.root.after(70, lambda: self.send(0x89 | (note << 8)))
        self.beat_label.config(text=f"Beat: {self.beat}")
        interval = 60.0 / int(self.tempo.get())
        now = time.monotonic()
        self.deadline += interval
        if self.deadline <= now:
            self.deadline = now + interval
        self.timer = self.root.after(max(1, round((self.deadline - now) * 1000)), self.tick)

    def stop(self):
        self.running = False
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.send(0x89 | (76 << 8))
        self.send(0x89 | (77 << 8))
        self.button.config(text="Start")
        self.beat_label.config(text="Beat: —")
        self.on_state(False)

    def close(self):
        self.stop()
        self.window.destroy()
