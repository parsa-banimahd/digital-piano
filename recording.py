import ctypes
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import shutil
import struct
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import simpledialog
import wave
import ui_theme
from media_duration import duration, midi_timeline
from playback import WavePlayer


def variable_length(value):
    result = [value & 0x7F]
    value >>= 7
    while value:
        result.insert(0, (value & 0x7F) | 0x80)
        value >>= 7
    return bytes(result)


def write_midi(path, events):
    track = bytearray(b"\x00\xff\x51\x03\x07\xa1\x20")
    previous = 0
    for seconds, message in events:
        status = message & 0xFF
        if status & 0x0F == 9:
            continue
        tick = max(previous, round(seconds * 960))
        track.extend(variable_length(tick - previous))
        previous = tick
        track.extend((status, (message >> 8) & 0x7F))
        if status & 0xF0 not in (0xC0, 0xD0):
            track.append((message >> 16) & 0x7F)
    track.extend(b"\x00\xff\x2f\x00")
    with open(path, "wb") as output:
        output.write(b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480))
        output.write(b"MTrk" + struct.pack(">I", len(track)) + track)


def render_wav(path, events, soundfont, library, cancel=None):
    lib = library
    write = lib.fluid_synth_write_s16
    write.restype = ctypes.c_int
    write.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
                      ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    settings = lib.new_fluid_settings()
    synth = None
    try:
        if not settings:
            raise RuntimeError("Could not create audio settings")
        lib.fluid_settings_setnum(settings, b"synth.sample-rate", 48000.0)
        lib.fluid_settings_setnum(settings, b"synth.gain", 0.5)
        synth = lib.new_fluid_synth(settings)
        if not synth or lib.fluid_synth_sfload(synth, os.fsencode(soundfont), 1) < 0:
            raise RuntimeError("Could not load the piano sound")
        cursor = 0
        with wave.open(str(path), "wb") as output:
            output.setnchannels(2)
            output.setsampwidth(2)
            output.setframerate(48000)

            def render_to(target):
                nonlocal cursor
                while cursor < target:
                    if cancel is not None and cancel.is_set():
                        raise RuntimeError("Playback preparation cancelled")
                    frames = min(4096, target - cursor)
                    buffer = (ctypes.c_int16 * (frames * 2))()
                    if write(synth, frames, buffer, 0, 2, buffer, 1, 2) != 0:
                        raise RuntimeError("Could not render audio")
                    output.writeframesraw(bytes(buffer))
                    cursor += frames

            for seconds, message in events:
                render_to(max(cursor, round(seconds * 48000)))
                if message is None:
                    continue
                status = message & 0xF0
                channel = message & 0x0F
                if channel == 9:
                    continue
                first = (message >> 8) & 0x7F
                second = (message >> 16) & 0x7F
                if status == 0x90:
                    lib.fluid_synth_noteon(synth, channel, first, second)
                elif status == 0x80:
                    lib.fluid_synth_noteoff(synth, channel, first)
                elif status == 0xB0:
                    lib.fluid_synth_cc(synth, channel, first, second)
                elif status == 0xC0:
                    lib.fluid_synth_program_change(synth, channel, first)
            render_to(cursor + 72000)
    finally:
        if synth:
            lib.delete_fluid_synth(synth)
        if settings:
            lib.delete_fluid_settings(settings)


class RecordingWindow:
    def __init__(self, root, initial_messages, get_audio, on_state, visible=True,
                 begin_count_in=None, end_count_in=None, get_output_device=None, on_show=None):
        self.root = root
        self.on_show = on_show
        self.initial_messages = initial_messages
        self.get_audio = get_audio
        self.on_state = on_state
        self.begin_count_in = begin_count_in
        self.end_count_in = end_count_in
        self.get_output_device = get_output_device or (lambda: None)
        self.counting = False
        self.count_timer = None
        self.count_beat = 0
        self.recording = False
        self.events = []
        self.active_notes = {}
        self.saved = False
        self.results = queue.SimpleQueue()
        self.exporting = False
        self.library_dir = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "Digital Piano" / "Recordings"
        self.library_index = self.library_dir / "library.json"
        self.library_files = []
        self.library_display = []
        self.duration_cache = {}
        self.duration_pending = set()
        self.duration_results = queue.SimpleQueue()
        self.duration_executor = ThreadPoolExecutor(max_workers=2)
        self.playback_executor = ThreadPoolExecutor(max_workers=1)
        self.playback_player = None
        self.playback_job = None
        self.playback_timer = None
        self.playback_temporary = None
        self.playback_path = None
        self.playback_dragging = False
        self.tracked_files = []
        self.recording_name = "Performance"
        try:
            if self.library_index.exists():
                with self.library_index.open(encoding="utf-8") as index:
                    entries = json.load(index)
                if isinstance(entries, list):
                    self.tracked_files = [Path(item) for item in entries if isinstance(item, str)]
        except (OSError, ValueError):
            self.tracked_files = []
        self.window = tk.Toplevel(root)
        if not visible:
            self.window.withdraw()
        self.window.transient(root)
        self.window.title("Recording")
        self.window.resizable(False, False)
        self.window.configure(bg=ui_theme.BACKGROUND, padx=24, pady=20)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        tk.Label(self.window, text="Recording", bg=ui_theme.BACKGROUND, fg=ui_theme.FOREGROUND,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w")
        tk.Label(self.window, text="Capture your performance and save it as MIDI or audio.",
                 bg=ui_theme.BACKGROUND, fg=ui_theme.MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 14))
        self.status = tk.Label(self.window, text="Ready", bg=ui_theme.SURFACE, fg=ui_theme.FOREGROUND,
                               font=("Segoe UI", 10), anchor="w", padx=12, pady=10)
        self.status.pack(fill="x", pady=(0, 12))
        count_controls = tk.Frame(self.window, bg=ui_theme.BACKGROUND)
        count_controls.pack(fill="x", pady=(0, 10))
        tk.Label(count_controls, text="Count-in", bg=ui_theme.BACKGROUND, fg=ui_theme.FOREGROUND,
                 font=("Segoe UI", 9)).pack(side="left")
        self.count_in = tk.StringVar(value="Off")
        self.count_box = ttk.Combobox(count_controls, textvariable=self.count_in, state="readonly", width=10,
                                      values=("Off", "1 bar", "2 bars"), style="Piano.TCombobox")
        self.count_box.pack(side="right")
        self.record_button = tk.Button(self.window, text="Start recording", command=self.toggle,
                                       **ui_theme.button_style(primary=True))
        self.record_button.pack(fill="x", pady=(0, 8))
        buttons = tk.Frame(self.window, bg=ui_theme.BACKGROUND)
        buttons.pack(fill="x")
        self.midi_button = tk.Button(buttons, text="Save MIDI", command=self.save_midi, state="disabled", **ui_theme.button_style())
        self.midi_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.wav_button = tk.Button(buttons, text="Save WAV", command=self.save_wav, state="disabled", **ui_theme.button_style())
        self.wav_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        tk.Label(self.window, text="The metronome is not included in recordings.", bg=ui_theme.BACKGROUND,
                 fg=ui_theme.MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(12, 0))
        tk.Label(self.window, text="Performance library", bg=ui_theme.BACKGROUND, fg=ui_theme.FOREGROUND,
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(18, 2))
        tk.Label(self.window, text="Saved MIDI and WAV files appear here.", bg=ui_theme.BACKGROUND,
                 fg=ui_theme.MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 6))
        search = tk.Frame(self.window, bg=ui_theme.BACKGROUND)
        search.pack(fill="x", pady=(0, 6))
        tk.Label(search, text="Search", bg=ui_theme.BACKGROUND, fg=ui_theme.MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        self.search_text = tk.StringVar()
        tk.Entry(search, textvariable=self.search_text, bg=ui_theme.SURFACE, fg=ui_theme.FOREGROUND,
                 insertbackground=ui_theme.FOREGROUND, relief="flat", font=("Segoe UI", 10)).pack(side="left", fill="x", expand=True, ipady=4)
        self.search_text.trace_add("write", lambda *_: self.refresh_library())
        library = tk.Frame(self.window, bg=ui_theme.BACKGROUND)
        library.pack(fill="x")
        self.library_list = tk.Listbox(library, height=5, bg=ui_theme.SURFACE, fg=ui_theme.FOREGROUND,
                                       selectbackground=ui_theme.ACCENT, selectforeground="white",
                                       relief="flat", bd=0, highlightthickness=0, font=("Segoe UI", 9),
                                       exportselection=False)
        scrollbar = tk.Scrollbar(library, command=self.library_list.yview)
        self.library_list.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.library_list.pack(side="left", fill="both", expand=True)
        self.library_list.bind("<Double-Button-1>", self.open_library_item)
        player = tk.Frame(self.window, bg=ui_theme.BACKGROUND)
        player.pack(fill="x", pady=(10, 0))
        icon_style = dict(ui_theme.button_style(), padx=8, pady=4)
        self.play_control = tk.Button(player, text="▶", command=self.toggle_playback, **icon_style)
        self.play_control.pack(side="left", padx=(0, 5))
        tk.Button(player, text="■", command=self.stop_playback, **icon_style).pack(side="left", padx=(0, 8))
        self.playback_progress = tk.Scale(player, from_=0, to=1, resolution=0.01, orient="horizontal", showvalue=False,
                                          bg=ui_theme.BACKGROUND, troughcolor="#46556b", activebackground=ui_theme.ACCENT,
                                          highlightthickness=0, bd=0, length=150)
        self.playback_progress.pack(side="left", fill="x", expand=True)
        self.playback_progress.bind("<ButtonPress-1>", self.begin_seek)
        self.playback_progress.bind("<ButtonRelease-1>", self.end_seek)
        self.playback_time = tk.Label(player, text="0:00 / 0:00", bg=ui_theme.BACKGROUND, fg=ui_theme.MUTED,
                                      font=("Segoe UI", 8))
        self.playback_time.pack(side="left", padx=(7, 0))
        self.playback_status = tk.Label(self.window, text="Select a recording to play", bg=ui_theme.BACKGROUND,
                                        fg=ui_theme.MUTED, font=("Segoe UI", 8), anchor="w")
        self.playback_status.pack(fill="x", pady=(8, 0))
        library_actions = tk.Frame(self.window, bg=ui_theme.BACKGROUND)
        library_actions.pack(fill="x", pady=(8, 0))
        for text, command in (("Rename", self.rename_library_item), ("Open folder", self.open_library_folder)):
            tk.Button(library_actions, text=text, command=command, **ui_theme.button_style()).pack(side="left", padx=(0, 5))
        self.refresh_library()
        self.library_timer = self.window.after(1000, self.poll_library)
        ui_theme.apply(self.window)

    def show(self):
        self.refresh_library()
        if self.on_show is not None:
            self.on_show(self.window)
        else:
            self.window.deiconify()
            self.window.lift()

    def save_library_index(self):
        self.library_dir.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.library_dir,
                                             prefix="library_", suffix=".tmp", delete=False) as output:
                temporary = Path(output.name)
                json.dump([str(path) for path in self.tracked_files], output, ensure_ascii=False)
            os.replace(temporary, self.library_index)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()

    def register_library_file(self, path):
        path = Path(path).absolute()
        if not any(os.path.normcase(str(item)) == os.path.normcase(str(path)) for item in self.tracked_files):
            self.tracked_files.append(path)
        try:
            self.save_library_index()
        except OSError as error:
            messagebox.showwarning("Performance library", f"File saved, but the library could not be updated: {error}", parent=self.window)
        self.refresh_library()

    def poll_library(self):
        while not self.duration_results.empty():
            key, result = self.duration_results.get_nowait()
            self.duration_pending.discard(key)
            self.duration_cache[key] = result
        self.refresh_library()
        self.library_timer = self.window.after(1000, self.poll_library)

    def file_duration(self, path, modified, size):
        key = (path, modified, size)
        if key not in self.duration_cache and key not in self.duration_pending:
            self.duration_pending.add(key)
            def worker():
                self.duration_results.put((key, duration(path)))
            self.duration_executor.submit(worker)
        value = self.duration_cache.get(key)
        if value is None:
            return "--:--"
        seconds = int(value)
        return f"{seconds // 60}:{seconds % 60:02}"

    def refresh_library(self):
        selected = self.selected_library_item()
        try:
            existing = [path for path in self.tracked_files if path.is_file()]
            if existing != self.tracked_files:
                self.tracked_files = existing
                self.save_library_index()
            paths = {}
            for path in [*self.tracked_files, *self.library_dir.glob("*.mid"), *self.library_dir.glob("*.wav")]:
                try:
                    info = path.stat()
                    paths[os.path.normcase(str(path.absolute()))] = (path, info.st_mtime, info.st_size)
                except OSError:
                    continue
            entries = sorted(paths.values(), key=lambda entry: entry[1], reverse=True)
            query = self.search_text.get().strip().casefold()
            display = [(path, datetime.fromtimestamp(modified).strftime("%Y-%m-%d %H:%M"), self.file_duration(path, modified, size)) for path, modified, size in entries
                       if not query or query in path.name.casefold() or query in ("midi" if path.suffix.lower() == ".mid" else "wav")]
            if display == self.library_display:
                return
            self.library_display = display
            self.library_files = [path for path, _, _ in display]
            self.library_list.delete(0, tk.END)
            for index, (path, modified, length) in enumerate(display):
                file_type = "MIDI" if path.suffix.lower() == ".mid" else "WAV"
                self.library_list.insert(tk.END, f"[{file_type}]  {length}   |   {path.stem}   |   {modified}")
                if path == selected:
                    self.library_list.selection_set(index)
        except OSError as error:
            self.status.config(text=f"Library unavailable: {error}")

    def selected_library_item(self):
        selection = self.library_list.curselection()
        if not selection or selection[0] >= len(self.library_files):
            return None
        return self.library_files[selection[0]]

    def open_library_item(self, event=None):
        path = self.selected_library_item()
        if path is None:
            return
        self.stop_playback()
        try:
            self.playback_path = path
            self.playback_name = path.name if len(path.name) <= 45 else path.name[:42] + "..."
            if not path.is_file():
                raise OSError("The selected file is no longer available.")
            if path.suffix.lower() == ".wav":
                self.start_wave_playback(path)
            elif path.suffix.lower() in (".mid", ".midi"):
                audio = self.get_audio()
                if audio is None:
                    raise RuntimeError("MIDI playback requires the low-latency sound engine.")
                self.prepare_midi_playback(path, audio)
            else:
                raise ValueError("Unsupported file format.")
        except (OSError, RuntimeError, ValueError, wave.Error, EOFError) as error:
            self.stop_playback()
            self.playback_status.config(text="Playback failed")
            messagebox.showerror("Playback", str(error), parent=self.window)

    def start_wave_playback(self, path):
        self.playback_player = WavePlayer(self.get_output_device())
        self.playback_player.play(path)
        self.playback_progress.config(to=max(0.01, self.playback_player.length()))
        self.play_control.config(text="❚❚")
        self.playback_status.config(text=f"Playing: {self.playback_name}")
        self.playback_timer = self.root.after(50, self.poll_playback)

    def toggle_playback(self):
        selected = self.selected_library_item()
        if self.playback_player is not None and self.playback_player.opened and (selected is None or selected == self.playback_path):
            try:
                self.playback_player.toggle_pause()
                paused = self.playback_player.paused
                self.play_control.config(text="▶" if paused else "❚❚")
                self.playback_status.config(text=f"{'Paused' if paused else 'Playing'}: {self.playback_name}")
            except RuntimeError as error:
                self.stop_playback()
                messagebox.showerror("Playback", str(error), parent=self.window)
        elif self.playback_job is None or selected != self.playback_path:
            self.open_library_item()

    def begin_seek(self, event=None):
        self.playback_dragging = True

    def end_seek(self, event=None):
        self.playback_dragging = False
        if self.playback_player is not None and self.playback_player.opened:
            try:
                position = self.playback_progress.get()
                if event is not None:
                    position = float(self.playback_progress.tk.call(str(self.playback_progress), "get", event.x, event.y))
                self.playback_player.seek(position)
            except (OSError, RuntimeError, ValueError) as error:
                self.stop_playback()
                messagebox.showerror("Playback", str(error), parent=self.window)

    @staticmethod
    def playback_clock(seconds):
        value = int(seconds)
        return f"{value // 60}:{value % 60:02}"

    def prepare_midi_playback(self, path, audio):
        self.playback_status.config(text=f"Preparing MIDI: {self.playback_name}")
        job = {"cancel": threading.Event(), "lock": threading.Lock(), "result": None}
        self.playback_job = job

        def worker():
            temporary = None
            try:
                if path.stat().st_size > 32 * 1024 * 1024:
                    raise ValueError("MIDI file is too large to play.")
                parsed = midi_timeline(path.read_bytes())
                if parsed is None:
                    raise ValueError("This MIDI format is not supported.")
                events, length = parsed
                temporary = tempfile.TemporaryDirectory(prefix="piano_playback_")
                font = Path(temporary.name) / "piano.sf2"
                shutil.copyfile(audio[0], font)
                output = Path(temporary.name) / "playback.wav"
                render_wav(output, [*events, (length, None)], font, audio[1], cancel=job["cancel"])
                result = (temporary, output, None)
            except Exception as error:
                if temporary is not None:
                    temporary.cleanup()
                result = (None, None, str(error))
            with job["lock"]:
                if job["cancel"].is_set():
                    if result[0] is not None:
                        result[0].cleanup()
                else:
                    job["result"] = result

        self.playback_executor.submit(worker)
        self.playback_timer = self.root.after(100, self.poll_playback)

    def poll_playback(self):
        self.playback_timer = None
        if self.playback_job is not None:
            job = self.playback_job
            with job["lock"]:
                result = job["result"]
                job["result"] = None
            if result is None:
                self.playback_timer = self.root.after(100, self.poll_playback)
                return
            self.playback_job = None
            temporary, path, error = result
            if error:
                self.playback_status.config(text="Playback failed")
                messagebox.showerror("Playback", error, parent=self.window)
                return
            self.playback_temporary = temporary
            try:
                self.start_wave_playback(path)
            except (OSError, RuntimeError, ValueError, wave.Error, EOFError) as error:
                self.stop_playback()
                self.playback_status.config(text="Playback failed")
                messagebox.showerror("Playback", str(error), parent=self.window)
            return
        try:
            if self.playback_player is not None and self.playback_player.playing():
                position = self.playback_player.position()
                if not self.playback_dragging:
                    self.playback_progress.set(position)
                self.playback_time.config(text=f"{self.playback_clock(position)} / {self.playback_clock(self.playback_player.length())}")
                self.playback_timer = self.root.after(50, self.poll_playback)
            else:
                self.stop_playback()
                self.playback_status.config(text="Playback finished")
        except (OSError, RuntimeError, ValueError, wave.Error, EOFError) as error:
            self.stop_playback()
            self.playback_status.config(text="Playback failed")
            messagebox.showerror("Playback", str(error), parent=self.window)

    def stop_playback(self):
        if self.playback_timer is not None:
            self.root.after_cancel(self.playback_timer)
            self.playback_timer = None
        if self.playback_job is not None:
            job = self.playback_job
            with job["lock"]:
                job["cancel"].set()
                if job["result"] is not None and job["result"][0] is not None:
                    job["result"][0].cleanup()
            self.playback_job = None
        if self.playback_player is not None:
            try:
                self.playback_player.stop()
            except RuntimeError:
                pass
        if self.playback_temporary is not None:
            self.playback_temporary.cleanup()
            self.playback_temporary = None
        self.playback_path = None
        self.play_control.config(text="▶")
        self.playback_progress.set(0)
        self.playback_time.config(text="0:00 / 0:00")
        self.playback_status.config(text="Playback stopped")

    def open_library_folder(self):
        try:
            path = self.selected_library_item()
            folder = path.parent if path else self.library_dir
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except (OSError, AttributeError) as error:
            messagebox.showerror("Performance library", f"Could not open library folder: {error}", parent=self.window)

    def rename_library_item(self):
        path = self.selected_library_item()
        if path is None:
            return
        name = simpledialog.askstring("Rename performance", "Performance name:", initialvalue=path.stem, parent=self.window)
        if name is None:
            return
        name = name.strip().rstrip(".")
        if not name or any(character in name for character in '<>:"/\\|?*') or name in (".", ".."):
            messagebox.showerror("Performance library", "Please enter a valid file name.", parent=self.window)
            return
        target = path.with_name(name + path.suffix)
        if target == path:
            return
        try:
            if target.exists():
                raise FileExistsError("A performance with this name already exists.")
            path.rename(target)
            self.tracked_files = [target if item == path else item for item in self.tracked_files]
            self.save_library_index()
            self.refresh_library()
        except OSError as error:
            messagebox.showerror("Performance library", str(error), parent=self.window)

    def toggle(self):
        if self.counting:
            self.cancel_count_in()
            return
        if self.recording:
            self.stop()
            return
        if self.events and not self.saved and not messagebox.askyesno(
                "Recording", "Discard the unsaved recording and start a new one?", parent=self.window):
            return
        if self.count_in.get() != "Off" and self.begin_count_in is not None:
            self.count_tempo, self.count_beats, self.count_accents, self.count_click = self.begin_count_in()
            self.count_total = self.count_beats * (1 if self.count_in.get() == "1 bar" else 2)
            self.count_beat = 0
            self.counting = True
            self.count_box.config(state="disabled")
            self.record_button.config(text="Cancel count-in")
            self.midi_button.config(state="disabled")
            self.wav_button.config(state="disabled")
            self.count_deadline = time.monotonic()
            self.count_tick()
            return
        self.start_recording()

    def count_tick(self):
        if not self.counting:
            return
        if self.count_beat >= self.count_total:
            self.counting = False
            self.count_timer = None
            self.start_recording()
            self.end_count_in()
            return
        self.count_beat += 1
        beat = (self.count_beat - 1) % self.count_beats
        self.count_click(self.count_accents[beat])
        self.status.config(text=f"Count-in: {self.count_beat} / {self.count_total}")
        self.on_state(True)
        self.count_deadline += 60.0 / self.count_tempo
        self.count_timer = self.root.after(max(1, round((self.count_deadline - time.monotonic()) * 1000)), self.count_tick)

    def cancel_count_in(self):
        if not self.counting:
            return
        self.counting = False
        if self.count_timer is not None:
            self.root.after_cancel(self.count_timer)
            self.count_timer = None
        self.end_count_in()
        self.count_box.config(state="readonly")
        self.record_button.config(text="Start recording")
        state = "normal" if self.events else "disabled"
        self.midi_button.config(state=state)
        self.wav_button.config(state=state)
        self.status.config(text="Count-in cancelled")
        self.on_state(False)

    def start_recording(self):
        self.events = []
        self.active_notes = {}
        self.saved = False
        self.recording = True
        self.started = time.monotonic()
        for message in self.initial_messages():
            self.capture(message, 0.0)
        self.record_button.config(text="Stop recording")
        self.count_box.config(state="disabled")
        self.midi_button.config(state="disabled")
        self.wav_button.config(state="disabled")
        self.on_state(True)
        self.update_time()

    def capture(self, message, timestamp=None):
        if not self.recording or message & 0x0F == 9:
            return
        seconds = time.monotonic() - self.started if timestamp is None else timestamp
        status = message & 0xF0
        channel = message & 0x0F
        note = (message >> 8) & 0x7F
        velocity = (message >> 16) & 0x7F
        key = (channel, note)
        copies = 1
        if status == 0x90 and velocity:
            self.active_notes[key] = self.active_notes.get(key, 0) + 1
        elif (status == 0x80 or (status == 0x90 and not velocity)) and key in self.active_notes:
            copies = self.active_notes.pop(key)
        self.events.extend((seconds, message) for _ in range(copies))

    def update_time(self):
        if self.recording:
            elapsed = int(time.monotonic() - self.started)
            self.status.config(text=f"Recording  {elapsed // 60:02}:{elapsed % 60:02}")
            self.root.after(250, self.update_time)

    def stop(self, show_window=True):
        if not self.recording:
            return
        duration = time.monotonic() - self.started
        for channel, note in list(self.active_notes):
            self.capture(0x80 | channel | (note << 8), duration)
        self.capture(0xB0 | (64 << 8), duration)
        self.capture(0xB1 | (64 << 8), duration)
        self.recording = False
        self.count_box.config(state="readonly")
        self.record_button.config(text="Start recording")
        self.midi_button.config(state="normal")
        self.wav_button.config(state="normal")
        self.status.config(text=f"Recorded {duration:.1f} seconds — choose a format")
        self.recording_name = f"Performance {datetime.now():%Y-%m-%d %H-%M-%S}"
        self.on_state(False)
        if show_window:
            self.show()

    def save_midi(self):
        path = filedialog.asksaveasfilename(parent=self.window, title="Save MIDI", defaultextension=".mid",
                                            initialfile=self.recording_name + ".mid",
                                            filetypes=[("MIDI files", "*.mid")])
        if path:
            try:
                write_midi(path, self.events)
                self.saved = True
                self.status.config(text="MIDI saved")
                self.register_library_file(path)
            except OSError as error:
                messagebox.showerror("Recording", str(error), parent=self.window)

    def save_wav(self):
        audio = self.get_audio()
        if audio is None:
            messagebox.showerror("Recording", "WAV export requires the low-latency sound engine.", parent=self.window)
            return
        path = filedialog.asksaveasfilename(parent=self.window, title="Save audio", defaultextension=".wav",
                                            initialfile=self.recording_name + ".wav",
                                            filetypes=[("WAV audio", "*.wav")])
        if not path:
            return
        try:
            temporary = tempfile.TemporaryDirectory(prefix="piano_export_")
            soundfont = Path(temporary.name) / "piano.sf2"
            shutil.copyfile(audio[0], soundfont)
        except OSError as error:
            messagebox.showerror("Recording", str(error), parent=self.window)
            return
        self.exporting = True
        self.on_state(False)
        self.record_button.config(state="disabled")
        self.wav_button.config(state="disabled")
        self.status.config(text="Rendering WAV...")
        events = list(self.events)

        def worker():
            try:
                render_wav(path, events, soundfont, audio[1])
                self.results.put((None, path))
            except Exception as error:
                self.results.put((str(error), path))
            finally:
                temporary.cleanup()

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(100, self.check_export)

    def check_export(self):
        try:
            error, path = self.results.get_nowait()
        except queue.Empty:
            self.root.after(100, self.check_export)
            return
        self.exporting = False
        self.on_state(self.recording)
        self.record_button.config(state="normal")
        self.wav_button.config(state="disabled" if self.recording else "normal")
        if error:
            self.status.config(text="WAV export failed")
            messagebox.showerror("Recording", error, parent=self.window)
        else:
            self.saved = True
            self.status.config(text="WAV saved")
            self.register_library_file(path)

    def close(self):
        self.stop_playback()
        if self.counting:
            self.cancel_count_in()
        if self.recording:
            self.stop(show_window=False)
        self.window.after_cancel(self.library_timer)
        self.duration_executor.shutdown(wait=False, cancel_futures=True)
        self.playback_executor.shutdown(wait=False, cancel_futures=True)
        self.window.destroy()
