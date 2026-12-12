import math
import ctypes
import os
import struct
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import messagebox, ttk
import wave
from functools import lru_cache
from low_latency import LowLatencySynth
from midi_input import MidiInputs
from metronome import Metronome
from harmony import note_name, possible_chord
from recording import RecordingWindow
from playback import output_devices
import ui_theme


SAMPLE_RATE = 22050
WHITE_WIDTH = 40
WHITE_HEIGHT = 205
BLACK_WIDTH = 26
BLACK_HEIGHT = 130
BLACK_NOTES = {1, 3, 6, 8, 10}
KEYBOARD_KEYS = "awsedftgyhujkolp"
KEYBOARD_OFFSETS = {key: index for index, key in enumerate(KEYBOARD_KEYS)}
KEYBOARD_OFFSETS.update({key: index for index, key in enumerate("zxcvbnm")})
INSTRUMENTS = {
    "Acoustic Piano": 0,
    "Bright Piano": 1,
    "Electric Grand Piano": 2,
    "Electric Piano": 4,
    "Electric Piano 2": 5,
    "Harpsichord": 6,
    "Vibraphone": 11,
    "Organ": 16,
    "Percussive Organ": 17,
    "Church Organ": 19,
    "Acoustic Guitar": 24,
    "Strings": 48,
    "Flute": 73,
}


class Piano:
    def __init__(self, root):
        self.root = root
        self.sounds = tempfile.TemporaryDirectory(prefix="digital_piano_")
        self.active_key = None
        self.keyboard_enabled = False
        self.keyboard_octave = 4
        self.held_keys = set()
        self.held_shifts = set()
        self.sustain = False
        self.local_sustain = False
        self.midi_sustain = set()
        self.midi_notes = {}
        self.caps_lock = False
        self.muted = False
        self.ready = threading.Event()
        self.stop_loading = threading.Event()
        self.midi_handle = None
        self.low_latency = False
        self.audio_error = None
        self.note_counts = {}
        self.sounding_notes = {}
        self.note_velocities = {}
        self.transpose = 0
        self.layer_program = None
        self.output_wave_device = None
        self.recorder = None
        self.mouse_note = None
        self.metronome = None
        if sys.platform == "win32":
            try:
                self.midi = LowLatencySynth(os.path.join(self.sounds.name, "piano.sf2"))
                self.midi_handle = ctypes.c_void_p(1)
                self.low_latency = True
            except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                self.audio_error = str(error)
                self.midi_handle = ctypes.c_void_p()
                self.midi = ctypes.WinDLL("winmm")
                self.midi.midiOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint]
                self.midi.midiOutShortMsg.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                self.midi.midiOutReset.argtypes = [ctypes.c_void_p]
                self.midi.midiOutClose.argtypes = [ctypes.c_void_p]
                if self.midi.midiOutOpen(ctypes.byref(self.midi_handle), 0xFFFFFFFF, 0, 0, 0):
                    raise RuntimeError("Could not open the Windows MIDI synthesizer")
            self.midi.midiOutShortMsg(self.midi_handle, 0xC0)
        root.title("Digital Piano - 88 Keys")
        root.resizable(True, False)
        root.minsize(1100, 1)
        root.configure(bg="#171c26")
        ui_theme.configure(root)
        root.protocol("WM_DELETE_WINDOW", self.close)

        controls = tk.Frame(root, bg="#171c26")
        self.controls = controls
        controls.pack(side="bottom", fill="x", padx=14, pady=(4, 8))
        controls.columnconfigure(0, weight=1, uniform="controls")
        controls.columnconfigure(1, weight=1, uniform="controls")
        controls.columnconfigure(2, weight=1, uniform="controls")
        self.settings_window = tk.Toplevel(root)
        self.settings_window.withdraw()
        self.settings_window.transient(root)
        self.settings_window.title("Settings")
        self.settings_window.resizable(False, False)
        self.settings_window.configure(bg=ui_theme.BACKGROUND, padx=20, pady=18)
        self.settings_window.protocol("WM_DELETE_WINDOW", self.settings_window.withdraw)
        tk.Label(self.settings_window, text="Settings", bg=ui_theme.BACKGROUND, fg=ui_theme.FOREGROUND,
                 font=("Segoe UI", 15, "bold")).pack(anchor="w", pady=(0, 12))
        left = tk.Frame(controls, bg="#171c26")
        left.grid(row=0, column=0, sticky="w")
        button_style = ui_theme.button_style()
        self.keyboard_button = tk.Button(left, text="Enable keyboard", command=self.toggle_keyboard, **button_style)
        self.keyboard_button.pack(side="left")
        tk.Button(left, text="?", command=self.show_help, **button_style).pack(side="left", padx=(8, 0))
        tk.Button(left, text="⚙", command=self.show_settings, **dict(button_style, padx=10)).pack(side="left", padx=(6, 0))
        self.status = tk.Label(left, text="", bg="#171c26", fg="#aab8cb", font=("Segoe UI", 9))
        self.status.pack(side="left", padx=(8, 0))
        sound_controls = tk.Frame(controls, bg="#171c26")
        sound_controls.grid(row=0, column=2, sticky="e")
        tk.Label(sound_controls, text="Volume", bg="#171c26", fg="#dce4ef", font=("Segoe UI", 9)).pack(side="left")
        self.volume = tk.Scale(sound_controls, from_=0, to=127, orient="horizontal", length=130,
                               showvalue=False, bg="#171c26", fg="#dce4ef", troughcolor="#46556b",
                               activebackground="#9bb9e8", highlightthickness=0, bd=0,
                               command=self.update_volume)
        self.volume.set(100)
        self.volume.pack(side="left", padx=5)
        self.mute_button = tk.Button(sound_controls, text="Mute", width=6, command=self.toggle_mute, **button_style)
        self.mute_button.pack(side="left")
        self.update_volume()
        self.pedal = tk.Canvas(controls, width=180, height=75, bg="#171c26", highlightthickness=0, cursor="hand2")
        self.pedal.grid(row=0, column=1)
        actions = tk.Frame(controls, bg=ui_theme.BACKGROUND)
        actions.grid(row=1, column=1, columnspan=2, sticky="e", pady=(5, 0))
        self.metronome_button = tk.Button(actions, text="Metronome", command=self.show_metronome, **button_style)
        self.metronome_button.pack(side="left")
        small_button_style = dict(button_style, padx=7)
        self.metronome_quick = tk.Button(actions, text="▶", command=self.toggle_metronome, **small_button_style)
        self.metronome_quick.pack(side="left", padx=(3, 10))
        instruments = tk.Frame(controls, bg="#171c26")
        instruments.grid(row=1, column=0, sticky="w", pady=(5, 0))
        tk.Label(instruments, text="Instrument", bg="#171c26", fg="#dce4ef", font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        self.instrument = ttk.Combobox(instruments, values=tuple(INSTRUMENTS), state="readonly", width=16, style="Piano.TCombobox")
        self.instrument.current(0)
        self.instrument.pack(side="left")
        self.instrument.bind("<<ComboboxSelected>>", self.change_instrument)
        ui_theme.section_label(self.settings_window, "SOUND OUTPUT").pack(anchor="w")
        output_controls = tk.Frame(self.settings_window, bg="#171c26")
        output_controls.pack(fill="x", pady=(5, 16))
        tk.Label(output_controls, text="Audio output", bg="#171c26", fg="#dce4ef", font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        self.output_box = ttk.Combobox(output_controls, state="readonly", width=35, style="Piano.TCombobox")
        self.output_box.pack(side="left")
        self.output_box.bind("<<ComboboxSelected>>", self.change_output)
        tk.Button(output_controls, text="↻", command=self.refresh_outputs, **dict(button_style, padx=6, pady=2)).pack(side="left", padx=(5, 0))
        self.refresh_outputs()
        ui_theme.section_label(self.settings_window, "PLAYING").pack(anchor="w")
        layer_controls = tk.Frame(self.settings_window, bg="#171c26")
        layer_controls.pack(fill="x", pady=(5, 5))
        tk.Label(layer_controls, text="Layer", bg="#171c26", fg="#dce4ef", font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        self.layer_box = ttk.Combobox(layer_controls, values=("Off", *INSTRUMENTS), state="readonly", width=16, style="Piano.TCombobox")
        self.layer_box.current(0)
        self.layer_box.pack(side="left")
        self.layer_box.bind("<<ComboboxSelected>>", self.change_layer)
        self.harmony_label = tk.Label(controls, text="Notes: —    Possible chord: —", bg="#171c26",
                                      fg="#dce4ef", font=("Segoe UI", 9), anchor="e")
        self.harmony_label.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=(6, 0))
        self.record_button = tk.Button(actions, text="Recording", command=self.show_recording, **button_style)
        self.record_button.pack(side="left")
        self.record_quick = tk.Button(actions, text="▶", command=self.toggle_recording, **small_button_style)
        self.record_quick.pack(side="left", padx=(3, 0))
        transpose_controls = tk.Frame(self.settings_window, bg="#171c26")
        transpose_controls.pack(fill="x", pady=(0, 16))
        tk.Label(transpose_controls, text="Transpose (semitones)", bg="#171c26", fg="#dce4ef",
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        self.transpose_box = ttk.Combobox(transpose_controls, values=tuple(range(-12, 13)), state="readonly", width=4, style="Piano.TCombobox")
        self.transpose_box.set("0")
        self.transpose_box.pack(side="left")
        self.transpose_box.bind("<<ComboboxSelected>>", self.change_transpose)
        ui_theme.section_label(self.settings_window, "MIDI").pack(anchor="w")
        self.midi_status = tk.Label(self.settings_window, text="MIDI: searching...", bg="#171c26", fg="#aab8cb", font=("Segoe UI", 9))
        self.midi_status.pack(anchor="w", pady=(5, 16))
        ui_theme.section_label(self.settings_window, "APPEARANCE").pack(anchor="w")
        self.theme_button = tk.Button(self.settings_window, text="Light theme", command=self.toggle_theme, **button_style)
        self.theme_button.pack(anchor="w", pady=(5, 0))
        self.pedal.bind("<Button-1>", self.toggle_pedal)
        self.draw_pedal()
        root.bind("<KeyPress>", self.keyboard_press)
        root.bind("<KeyRelease>", self.keyboard_release)
        root.bind("<FocusOut>", self.focus_out)

        self.togglebar = tk.Frame(root, bg="#171c26")
        self.togglebar.pack(side="bottom", fill="x")
        self.hide_button = tk.Button(self.togglebar, text="Hide", command=self.toggle_controls,
                                     bg=ui_theme.BUTTON, fg=ui_theme.FOREGROUND, relief="flat", bd=0,
                                     font=("Segoe UI", 8), padx=6, pady=0, cursor="hand2")
        self.hide_button.pack(side="right", padx=8)
        frame = tk.Frame(root, bg="#171c26")
        frame.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(frame, height=WHITE_HEIGHT, bg="#333333", highlightthickness=0)
        scrollbar = tk.Scrollbar(frame, orient="horizontal", command=self.canvas.xview)
        self.scrollbar = scrollbar
        self.canvas.configure(xscrollcommand=scrollbar.set)
        self.canvas.pack(fill="both", expand=True)
        scrollbar.pack(fill="x")
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.draw_keys()
        root.update_idletasks()
        root.geometry(f"1100x{WHITE_HEIGHT + scrollbar.winfo_reqheight() + self.togglebar.winfo_reqheight() + controls.winfo_reqheight() + 12}")
        self.midi_inputs = MidiInputs(self.handle_midi, self.reset_midi)
        self.refresh_midi()
        self.process_midi()
        self.loader = None
        if self.midi_handle is not None:
            self.ready.set()
        else:
            self.loader = threading.Thread(target=self.prepare_sounds, daemon=True)
            self.loader.start()
        self.root.after(100, self.check_sounds)
        self.root.after(100, self.poll_caps_lock)
        if self.audio_error:
            self.root.after(100, lambda: messagebox.showwarning("Audio", "Low-latency audio could not start. Using Windows audio instead.\n\n" + self.audio_error, parent=self.root))

    def show_help(self):
        messagebox.showinfo("Digital Piano Help",
            "Click near the top of a key for a softer sound, or near the bottom for a louder sound. "
            "Pressed keys change from blue to red as velocity increases. "
            "The computer keyboard uses a fixed velocity. Use the scrollbar to reach all 88 keys.\n\n"
            "Connected MIDI keyboards are detected automatically, including key velocity and sustain pedal. "
            "If a device is in use by another program, close that program so it can connect.\n\n"
            "Enable keyboard to play with A W S E D F T G Y H U J K O L P. "
            "Use the left and right arrows to change octave. Z X C V B N M are alternate keys "
            "for C through F-sharp; for example, M can replace T for F-sharp. "
            "These alternatives can help if the computer keyboard cannot register a combination.\n\n"
            "Sustain lets notes ring after their keys are released. With keyboard mode off, "
            "click the pedal to turn it on or off. In keyboard mode, hold Shift to sustain, "
            "or turn Caps Lock on to keep sustain on. When Caps Lock is on, Shift does not control the pedal. "
            "The on-screen pedal is disabled in keyboard mode.\n\n"
            "Use Volume to adjust the piano sound and Mute to silence it. Open ⚙ Settings to choose Audio output for the piano and recording playback. "
            "Use Hide or Show to collapse or expand the controls.\n\n"
            "Choose an instrument below the keyboard. Open Settings to add an optional second instrument with Layer, "
            "check MIDI status, adjust Transpose, or change the theme. "
            "Held notes and a possible chord are shown next to it; "
            "some note combinations have more than one possible chord name. Use Light theme or Dark theme to change the appearance.\n\n"
            "Transpose changes the pitch of newly played notes by up to 12 semitones. "
            "Open Recording to capture a performance and save it as MIDI or WAV; "
            "saved MIDI and WAV files appear in the searchable recording library with their duration; "
            "select a file and use the playback controls and timeline to listen inside the program. "
            "Choose an optional one- or two-bar count-in in the recording window; it uses the metronome settings. "
            "Both MIDI and WAV recordings exclude the metronome.\n\n"
            "Open Metronome to set tempo, beats per bar, select any accent beats and adjust its independent volume. "
            "Use the small play and stop buttons beside Metronome and Recording for quick control. "
            "Stopping a recording opens the save window. Closing the metronome window keeps it running.", parent=self.root)

    def change_instrument(self, event=None):
        if self.midi_handle is not None:
            program = INSTRUMENTS[self.instrument.get()]
            self.send_midi(0xC0 | (program << 8))
        self.root.focus_force()

    def toggle_theme(self):
        ui_theme.set_theme(self.root, not ui_theme.LIGHT)
        self.theme_button.config(text="Dark theme" if ui_theme.LIGHT else "Light theme")
        self.draw_pedal()

    def show_settings(self):
        self.present_panel(self.settings_window)

    def present_panel(self, window):
        panels = [self.settings_window]
        if self.metronome is not None:
            panels.append(self.metronome.window)
        if self.recorder is not None:
            panels.append(self.recorder.window)
        for panel in panels:
            if panel != window:
                panel.withdraw()
        self.root.update_idletasks()
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2
        if 0 <= self.root.winfo_rootx() < self.root.winfo_screenwidth():
            x = max(0, min(x, self.root.winfo_screenwidth() - width))
        if 0 <= self.root.winfo_rooty() < self.root.winfo_screenheight():
            y = max(0, min(y, self.root.winfo_screenheight() - height))
        window.geometry(f"+{x}+{y}" if x >= 0 and y >= 0 else f"{x:+d}{y:+d}")
        window.deiconify()
        window.lift()

    def toggle_controls(self):
        width = self.root.winfo_width()
        if self.controls.winfo_manager():
            self.controls.pack_forget()
            self.hide_button.config(text="Show")
        else:
            self.controls.pack(side="bottom", fill="x", padx=14, pady=(4, 8), before=self.togglebar)
            self.hide_button.config(text="Hide")
        self.root.update_idletasks()
        height = WHITE_HEIGHT + self.scrollbar.winfo_reqheight() + self.togglebar.winfo_reqheight()
        if self.controls.winfo_manager():
            height += self.controls.winfo_reqheight() + 12
        self.root.geometry(f"{width}x{height}")

    def refresh_outputs(self):
        previous_wave_device = self.output_wave_device
        self.output_choices = {"System default": ("default", None)}
        if self.low_latency:
            try:
                waves = output_devices()
                for name in self.midi.output_devices():
                    if name == "default":
                        continue
                    matches = [index for wave_name, index in waves if name.casefold().startswith(wave_name.casefold())]
                    if len(matches) == 1:
                        self.output_choices[name] = (name, matches[0])
                self.output_box.config(values=tuple(self.output_choices), state="readonly")
            except (OSError, RuntimeError) as error:
                messagebox.showerror("Audio output", str(error), parent=self.root)
        else:
            self.output_box.config(values=("System default",), state="disabled")
        current = self.midi.output_device if self.low_latency else "default"
        selected = next((label for label, value in self.output_choices.items() if value[0] == current), None)
        if selected is None:
            try:
                self.midi.set_output_device("default")
                selected = "System default"
            except (OSError, RuntimeError) as error:
                self.output_choices[current + " (unavailable)"] = (current, previous_wave_device)
                self.output_box.config(values=tuple(self.output_choices))
                selected = current + " (unavailable)"
                messagebox.showerror("Audio output", str(error), parent=self.root)
        self.output_box.set(selected)
        self.output_wave_device = self.output_choices[selected][1]
        if previous_wave_device != self.output_wave_device and self.recorder is not None:
            self.recorder.stop_playback()

    def change_output(self, event=None):
        previous = self.midi.output_device
        selection = self.output_choices.get(self.output_box.get())
        if selection is None:
            return
        try:
            if self.recorder is not None:
                self.recorder.stop_playback()
            self.midi.set_output_device(selection[0])
            self.output_wave_device = selection[1]
        except (OSError, RuntimeError) as error:
            self.output_box.set(next((name for name, value in self.output_choices.items() if value[0] == previous), "System default"))
            messagebox.showerror("Audio output", str(error), parent=self.root)
    def change_layer(self, event=None):
        self.send_midi(0xB1 | (120 << 8))
        self.send_midi(0xB1 | (64 << 8))
        selection = self.layer_box.get()
        self.layer_program = None if selection == "Off" else INSTRUMENTS[selection]
        if self.layer_program is not None:
            self.send_midi(0xC1 | (self.layer_program << 8))
            self.send_midi(0xB1 | (7 << 8) | ((0 if self.muted else self.volume.get()) << 16))
            self.send_midi(0xB1 | (64 << 8) | ((127 if self.sustain else 0) << 16))
            for note, count in self.note_counts.items():
                for _ in range(count):
                    self.send_midi(0x91 | (self.sounding_notes[note] << 8) | (self.note_velocities[note] << 16))
    def change_transpose(self, event=None):
        self.transpose = int(self.transpose_box.get())

    def send_midi(self, message):
        messages = [message]
        status = message & 0xFF
        if status in (0x80, 0x90) and self.layer_program is not None:
            messages.append(message | 1)
        elif status == 0xB0 and ((message >> 8) & 0x7F) in (7, 64):
            messages.append(message | 1)
        for outgoing in messages:
            if self.midi_handle is not None:
                self.midi.midiOutShortMsg(self.midi_handle, outgoing)
            if self.recorder is not None:
                self.recorder.capture(outgoing)

    def recording_initial_messages(self):
        program = INSTRUMENTS[self.instrument.get()]
        volume = 0 if self.muted else self.volume.get()
        yield 0xC0 | (program << 8)
        yield 0xB0 | (7 << 8) | (volume << 16)
        yield 0xB0 | (64 << 8) | ((127 if self.sustain else 0) << 16)
        if self.layer_program is not None:
            yield 0xC1 | (self.layer_program << 8)
            yield 0xB1 | (7 << 8) | (volume << 16)
            yield 0xB1 | (64 << 8) | ((127 if self.sustain else 0) << 16)
        for note, count in self.note_counts.items():
            for _ in range(count):
                yield 0x90 | (self.sounding_notes[note] << 8) | (self.note_velocities[note] << 16)
                if self.layer_program is not None:
                    yield 0x91 | (self.sounding_notes[note] << 8) | (self.note_velocities[note] << 16)

    def recording_audio(self):
        if not self.low_latency:
            return None
        return os.path.join(self.sounds.name, "piano.sf2"), self.midi.lib

    def show_recording(self, visible=True):
        if self.recorder is None:
            self.recorder = RecordingWindow(self.root, self.recording_initial_messages,
                                            self.recording_audio, self.recording_state, visible=False,
                                            begin_count_in=self.begin_count_in, end_count_in=self.end_count_in,
                                            get_output_device=lambda: self.output_wave_device,
                                            on_show=self.present_panel)
        if visible:
            self.recorder.show()

    def toggle_recording(self):
        self.show_recording(visible=False)
        if not self.recorder.exporting:
            self.recorder.toggle()

    def recording_state(self, active):
        if active and self.recorder and self.recorder.counting:
            text = f"Count-in {self.recorder.count_beat}/{self.recorder.count_total}"
        else:
            text = "Recording ●" if active else "Recording"
        self.record_button.config(text=text)
        self.record_quick.config(text="■" if active else "▶", bg=ui_theme.ACCENT if active else ui_theme.BUTTON,
                                 state="disabled" if self.recorder and self.recorder.exporting else "normal")

    def update_harmony(self):
        notes = sorted(self.sounding_notes.values())
        labels = [note_name(note) for note in notes[:8]]
        if len(notes) > 8:
            labels.append("…")
        names = " ".join(labels) if labels else "—"
        chord = possible_chord(notes) or "—"
        self.harmony_label.config(text=f"Notes: {names}    Possible chord: {chord}")

    def send_metronome(self, message):
        if self.midi_handle is not None:
            self.midi.midiOutShortMsg(self.midi_handle, message)

    def begin_count_in(self):
        self.show_metronome(visible=False)
        self.count_in_metronome_running = self.metronome.running
        if self.count_in_metronome_running:
            self.metronome.stop()
        self.metronome.button.config(state="disabled")
        self.metronome_quick.config(state="disabled")
        self.metronome.update_volume()
        beats = int(self.metronome.beats.get())
        return (int(self.metronome.tempo.get()), beats,
                [accent.get() for accent in self.metronome.accents[:beats]], self.count_in_click)

    def count_in_click(self, accented):
        note = 76 if accented else 77
        self.send_metronome(0x99 | (note << 8) | ((115 if accented else 90) << 16))
        self.root.after(70, lambda: self.send_metronome(0x89 | (note << 8)))

    def end_count_in(self):
        self.send_metronome(0x89 | (76 << 8))
        self.send_metronome(0x89 | (77 << 8))
        self.metronome.button.config(state="normal")
        self.metronome_quick.config(state="normal")
        if self.count_in_metronome_running:
            self.metronome.toggle()

    def show_metronome(self, visible=True):
        if self.metronome is None:
            self.metronome = Metronome(self.root, self.send_metronome, self.metronome_state, visible=False)
        if visible:
            self.present_panel(self.metronome.window)

    def toggle_metronome(self):
        self.show_metronome(visible=False)
        self.metronome.toggle()

    def metronome_state(self, running):
        self.metronome_button.config(text="Metronome ●" if running else "Metronome")
        self.metronome_quick.config(text="■" if running else "▶", bg=ui_theme.ACCENT if running else ui_theme.BUTTON)

    def update_volume(self, value=None):
        if self.midi_handle is not None:
            level = 0 if self.muted else self.volume.get()
            self.send_midi(0xB0 | (7 << 8) | (level << 16))

    def toggle_mute(self):
        self.muted = not self.muted
        self.mute_button.config(text="Unmute" if self.muted else "Mute")
        self.update_volume()

    def read_caps_lock(self):
        return bool(ctypes.windll.user32.GetKeyState(0x14) & 1) if sys.platform == "win32" else False

    def sync_caps_lock(self):
        caps_lock = self.read_caps_lock()
        if caps_lock != self.caps_lock:
            self.caps_lock = caps_lock
            self.held_shifts.clear()
            if self.keyboard_enabled:
                self.set_sustain(caps_lock)
        return caps_lock

    def poll_caps_lock(self):
        self.sync_caps_lock()
        self.root.after(100, self.poll_caps_lock)

    def prepare_sounds(self):
        for midi in range(21, 109):
            if self.stop_loading.is_set():
                return
            self.sound_file(midi)
        self.ready.set()

    def check_sounds(self):
        if self.ready.is_set():
            self.update_status()
        else:
            self.root.after(100, self.check_sounds)

    def update_status(self):
        if not self.ready.is_set():
            self.status.config(text="Loading...")
        elif self.keyboard_enabled:
            self.status.config(text=f"C{self.keyboard_octave}")
        else:
            self.status.config(text="")

    def toggle_keyboard(self):
        self.clear_keyboard()
        self.held_shifts.clear()
        self.set_sustain(False)
        self.keyboard_enabled = not self.keyboard_enabled
        if self.keyboard_enabled:
            self.caps_lock = self.read_caps_lock()
            self.set_sustain(self.caps_lock)
        self.draw_pedal()
        self.keyboard_button.config(text="Disable keyboard" if self.keyboard_enabled else "Enable keyboard")
        self.update_status()
        self.root.focus_force()

    def draw_pedal(self):
        self.pedal.delete("all")
        color = "#cda84d" if self.sustain else "#9aa0a8"
        if self.keyboard_enabled:
            color = "#d0d0d0" if not self.sustain else "#cda84d"
        self.pedal.create_polygon(49, 51, 58, 26, 102, 21, 134, 38, 133, 53,
                                  fill="#454b54", outline="#222831", width=2)
        self.pedal.create_polygon(58, 43, 67, 17, 107, 13, 127, 34, 120, 43,
                                  fill=color, outline="#333333", width=2)
        mode = "Shift / Caps Lock" if self.keyboard_enabled else "Click pedal"
        self.pedal.create_text(90, 66, text=f"Sustain {'ON' if self.sustain else 'OFF'} · {mode}", fill=ui_theme.FOREGROUND)
        self.pedal.configure(cursor="arrow" if self.keyboard_enabled else "hand2")

    def set_sustain(self, active):
        self.local_sustain = active
        self.update_sustain()

    def update_sustain(self):
        active = self.local_sustain or bool(self.midi_sustain)
        if self.sustain == active:
            return
        self.sustain = active
        if self.midi_handle is not None:
            self.send_midi(0xB0 | (64 << 8) | ((127 if active else 0) << 16))
        self.draw_pedal()

    def toggle_pedal(self, event=None):
        if not self.keyboard_enabled:
            self.set_sustain(not self.local_sustain)

    def refresh_midi(self):
        self.midi_inputs.refresh()
        count = len(self.midi_inputs.devices)
        if count:
            names = ", ".join(device[2] for device in self.midi_inputs.devices.values())
            self.midi_status.config(text=f"MIDI: {names[:35]}")
        elif self.midi_inputs.names:
            self.midi_status.config(text="MIDI: device unavailable")
        else:
            self.midi_status.config(text="MIDI: no device")
        self.root.after(2000, self.refresh_midi)

    def process_midi(self):
        self.midi_inputs.drain()
        self.root.after(8, self.process_midi)

    def handle_midi(self, device, data):
        command = data & 0xF0
        channel = data & 0x0F
        note = (data >> 8) & 0x7F
        value = (data >> 16) & 0x7F
        source = (device, channel)
        key = (device, channel, note)
        if command == 0x90 and value and 21 <= note <= 108:
            self.midi_notes[key] = self.midi_notes.get(key, 0) + 1
            self.play(note, value)
        elif command in (0x80, 0x90) and key in self.midi_notes:
            self.midi_notes[key] -= 1
            if not self.midi_notes[key]:
                del self.midi_notes[key]
            self.stop_note(note)
            self.reset_note(note)
        elif command == 0xB0 and note == 64:
            if value >= 64:
                self.midi_sustain.add(source)
            else:
                self.midi_sustain.discard(source)
            self.update_sustain()
        elif command == 0xB0 and note in (120, 123):
            self.reset_midi(source)
        elif command == 0xB0 and note == 121:
            self.midi_sustain.discard(source)
            self.update_sustain()

    def reset_midi(self, source=None):
        for key, count in list(self.midi_notes.items()):
            if source is None or key[:2] == source:
                del self.midi_notes[key]
                for _ in range(count):
                    self.stop_note(key[2])
                self.reset_note(key[2])
        if source is None:
            self.midi_sustain.clear()
        else:
            self.midi_sustain.discard(source)
        self.update_sustain()

    def keyboard_press(self, event):
        if not self.keyboard_enabled or not self.ready.is_set():
            return
        key = event.keysym.lower()
        if key == "caps_lock":
            self.root.after_idle(self.sync_caps_lock)
            return
        if key in ("shift_l", "shift_r"):
            if not self.sync_caps_lock():
                self.held_shifts.add(key)
                self.set_sustain(True)
            return
        if key in self.held_keys:
            return
        self.held_keys.add(key)
        if key in ("left", "right"):
            self.clear_keyboard()
            self.keyboard_octave = max(1, min(7, self.keyboard_octave + (1 if key == "right" else -1)))
            self.update_status()
        elif key in KEYBOARD_OFFSETS:
            midi = 12 * (self.keyboard_octave + 1) + KEYBOARD_OFFSETS[key]
            if midi <= 108:
                self.play(midi)

    def keyboard_release(self, event):
        key = event.keysym.lower()
        if key in ("shift_l", "shift_r"):
            self.held_shifts.discard(key)
            if self.keyboard_enabled and not self.sync_caps_lock() and not self.held_shifts:
                self.set_sustain(False)
            return
        was_held = key in self.held_keys
        self.held_keys.discard(key)
        if was_held and key in KEYBOARD_OFFSETS:
            midi = 12 * (self.keyboard_octave + 1) + KEYBOARD_OFFSETS[key]
            self.stop_note(midi)
            self.reset_note(midi)

    def reset_note(self, midi):
        if midi in self.note_counts:
            strength = (self.note_velocities[midi] - 1) / 126
            soft = (151, 210, 255)
            strong = (238, 78, 89)
            color = "#{:02x}{:02x}{:02x}".format(*(round(low + (high - low) * strength) for low, high in zip(soft, strong)))
        else:
            color = "#202020" if midi % 12 in BLACK_NOTES else "white"
        self.canvas.itemconfigure(f"note_{midi}", fill=color)

    def clear_keyboard(self):
        for key in self.held_keys:
            if key in KEYBOARD_OFFSETS:
                midi = 12 * (self.keyboard_octave + 1) + KEYBOARD_OFFSETS[key]
                self.stop_note(midi)
                self.reset_note(midi)
        self.held_keys.clear()

    def focus_out(self, event):
        if event.widget == self.root:
            self.clear_keyboard()
            self.held_shifts.clear()
            if self.keyboard_enabled and not self.sync_caps_lock():
                self.set_sustain(False)

    def draw_keys(self):
        white_count = 0
        black_keys = []
        for midi in range(21, 109):
            if midi % 12 in BLACK_NOTES:
                black_keys.append((midi, white_count * WHITE_WIDTH))
            else:
                left = white_count * WHITE_WIDTH
                self.canvas.create_rectangle(left, 0, left + WHITE_WIDTH, WHITE_HEIGHT,
                                             fill="white", outline="#444444", tags=(f"note_{midi}", "white"))
                if midi % 12 == 0:
                    self.canvas.create_text(left + WHITE_WIDTH / 2, WHITE_HEIGHT - 15,
                                            text=f"C{midi // 12 - 1}", fill="#666666", state="disabled", tags="octave_label")
                white_count += 1
        for midi, position in black_keys:
            self.canvas.create_rectangle(position - BLACK_WIDTH / 2, 0, position + BLACK_WIDTH / 2,
                                         BLACK_HEIGHT, fill="#202020", outline="black",
                                         tags=(f"note_{midi}", "black"))
        self.canvas.configure(scrollregion=(0, 0, white_count * WHITE_WIDTH, WHITE_HEIGHT))

    def press(self, event):
        self.release()
        if not self.ready.is_set():
            return
        items = self.canvas.find_withtag("current")
        if not items:
            return
        item = items[0]
        tags = self.canvas.gettags(item)
        note = next((tag for tag in tags if tag.startswith("note_")), None)
        if note is None:
            return
        self.active_key = item
        self.mouse_note = int(note[5:])
        height = self.canvas.coords(item)[3]
        position = max(0.0, min(1.0, self.canvas.canvasy(event.y) / height))
        velocity = max(1, min(127, round(1 + position * 126)))
        self.play(self.mouse_note, velocity)

    def release(self, event=None):
        if self.active_key is not None:
            self.stop_note(self.mouse_note)
            self.reset_note(self.mouse_note)
            self.active_key = None
            self.mouse_note = None

    @lru_cache(maxsize=88)
    def sound_file(self, midi):
        frequency = 440 * 2 ** ((midi - 69) / 12)
        path = os.path.join(self.sounds.name, f"{midi}.wav")
        samples = bytearray()
        for index in range(int(SAMPLE_RATE * 1.2)):
            time = index / SAMPLE_RATE
            envelope = min(1.0, time * 100) * math.exp(-3 * time)
            signal = sum(weight * math.sin(2 * math.pi * frequency * harmonic * time)
                         for harmonic, weight in ((1, 0.65), (2, 0.22), (3, 0.09), (4, 0.04))
                         if frequency * harmonic < SAMPLE_RATE / 2)
            samples.extend(struct.pack("<h", int(26000 * envelope * signal)))
        with wave.open(path, "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(SAMPLE_RATE)
            sound.writeframes(samples)
        return path

    def play(self, midi, velocity=100):
        if midi not in self.note_counts:
            self.sounding_notes[midi] = max(0, min(127, midi + self.transpose))
        self.note_velocities[midi] = max(1, min(127, velocity))
        self.note_counts[midi] = self.note_counts.get(midi, 0) + 1
        self.reset_note(midi)
        if self.midi_handle is not None:
            self.send_midi(0x90 | (self.sounding_notes[midi] << 8) | (velocity << 16))
            self.update_harmony()
            return
        path = self.sound_file(midi)
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        else:
            player = "afplay" if sys.platform == "darwin" else "aplay"
            try:
                subprocess.Popen([player, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except FileNotFoundError:
                self.root.title(f"Audio player not found: {player}")
        self.update_harmony()

    def stop_note(self, midi):
        if midi not in self.note_counts:
            return
        self.note_counts[midi] -= 1
        if self.note_counts[midi] == 0:
            if self.midi_handle is not None:
                self.send_midi(0x80 | (self.sounding_notes[midi] << 8))
            del self.note_counts[midi]
            del self.sounding_notes[midi]
            del self.note_velocities[midi]
        self.update_harmony()

    def close(self):
        if self.recorder is not None:
            if self.recorder.exporting:
                messagebox.showinfo("Recording", "Please wait until WAV export finishes.", parent=self.root)
                return
            if (self.recorder.recording or (self.recorder.events and not self.recorder.saved)) and not messagebox.askyesno(
                    "Recording", "Discard the unsaved recording and close?", parent=self.root):
                return
            self.recorder.close()
        if self.metronome is not None:
            self.metronome.close()
        self.midi_inputs.close()
        self.reset_midi()
        self.stop_loading.set()
        if self.loader is not None:
            self.loader.join()
        if self.midi_handle is not None:
            if self.low_latency:
                self.midi.close()
            else:
                self.midi.midiOutReset(self.midi_handle)
                self.midi.midiOutClose(self.midi_handle)
        self.root.destroy()
        self.sounds.cleanup()


if __name__ == "__main__":
    window = tk.Tk()
    Piano(window)
    window.mainloop()
