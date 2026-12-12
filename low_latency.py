import ctypes
import os
from pathlib import Path
import subprocess
import sys


class LowLatencySynth:
    def __init__(self, soundfont):
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        if not getattr(sys, "frozen", False):
            base = base / ".build-deps"
        node = base / "node.exe"
        converter = base / "convert_soundfont.mjs"
        dll_dir = base / "fluidsynth"
        dls = Path(os.environ["SYSTEMROOT"]) / "System32" / "drivers" / "gm.dls"
        subprocess.run([str(node), str(converter), str(dls), str(soundfont)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        self.dll_directory = os.add_dll_directory(str(dll_dir))
        self.lib = ctypes.CDLL(str(dll_dir / "libfluidsynth-3.dll"))
        signatures = {
            "new_fluid_settings": (ctypes.c_void_p, []),
            "fluid_settings_setstr": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]),
            "fluid_settings_setint": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]),
            "fluid_settings_setnum": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double]),
            "fluid_settings_foreach_option": (None, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p]),
            "new_fluid_synth": (ctypes.c_void_p, [ctypes.c_void_p]),
            "fluid_synth_sfload": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]),
            "new_fluid_audio_driver": (ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p]),
            "fluid_synth_noteon": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
            "fluid_synth_noteoff": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]),
            "fluid_synth_cc": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
            "fluid_synth_program_change": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]),
            "delete_fluid_audio_driver": (None, [ctypes.c_void_p]),
            "delete_fluid_synth": (None, [ctypes.c_void_p]),
            "delete_fluid_settings": (None, [ctypes.c_void_p]),
        }
        for name, (restype, argtypes) in signatures.items():
            function = getattr(self.lib, name)
            function.restype = restype
            function.argtypes = argtypes
        self.settings = self.lib.new_fluid_settings()
        self.output_device = "default"
        self.synth = None
        self.driver = None
        self.timer = None
        try:
            if not self.settings:
                raise RuntimeError("Could not create FluidSynth settings")
            self.lib.fluid_settings_setstr(self.settings, b"audio.driver", b"wasapi")
            self.lib.fluid_settings_setnum(self.settings, b"synth.sample-rate", 48000.0)
            self.lib.fluid_settings_setnum(self.settings, b"synth.gain", 0.5)
            self.lib.fluid_settings_setint(self.settings, b"audio.period-size", 512)
            self.lib.fluid_settings_setint(self.settings, b"audio.periods", 2)
            self.synth = self.lib.new_fluid_synth(self.settings)
            if not self.synth:
                raise RuntimeError("Could not create the piano synthesizer")
            if self.lib.fluid_synth_sfload(self.synth, os.fsencode(soundfont), 1) < 0:
                raise RuntimeError("Could not load the piano sound")
            timer = ctypes.WinDLL("winmm")
            timer.timeBeginPeriod.argtypes = [ctypes.c_uint]
            timer.timeEndPeriod.argtypes = [ctypes.c_uint]
            if timer.timeBeginPeriod(1) == 0:
                self.timer = timer
            self.driver = self.lib.new_fluid_audio_driver(self.settings, self.synth)
            if not self.driver:
                raise RuntimeError("Could not start WASAPI audio")
        except Exception:
            self.close()
            raise

    def midiOutShortMsg(self, handle, message):
        command = message & 0xF0
        channel = message & 0x0F
        first = (message >> 8) & 0x7F
        second = (message >> 16) & 0x7F
        if command == 0x90:
            self.lib.fluid_synth_noteon(self.synth, channel, first, second)
        elif command == 0x80:
            self.lib.fluid_synth_noteoff(self.synth, channel, first)
        elif command == 0xB0:
            self.lib.fluid_synth_cc(self.synth, channel, first, second)
        elif command == 0xC0:
            self.lib.fluid_synth_program_change(self.synth, channel, first)

    def output_devices(self):
        devices = []
        callback_type = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p)
        callback = callback_type(lambda data, name, option: devices.append(option.decode("utf-8", errors="replace")))
        self.lib.fluid_settings_foreach_option(self.settings, b"audio.wasapi.device", None, callback)
        return devices

    def set_output_device(self, device):
        if device == self.output_device:
            return
        previous = self.output_device
        if self.driver:
            self.lib.delete_fluid_audio_driver(self.driver)
            self.driver = None
        self.lib.fluid_settings_setstr(self.settings, b"audio.wasapi.device", device.encode("utf-8"))
        self.driver = self.lib.new_fluid_audio_driver(self.settings, self.synth)
        if not self.driver:
            self.lib.fluid_settings_setstr(self.settings, b"audio.wasapi.device", previous.encode("utf-8"))
            self.driver = self.lib.new_fluid_audio_driver(self.settings, self.synth)
            if not self.driver:
                raise RuntimeError("Could not switch output or restore the previous audio device.")
            raise RuntimeError("Could not open the selected audio output. The previous output was restored.")
        self.output_device = device

    def close(self):
        if self.driver:
            self.lib.delete_fluid_audio_driver(self.driver)
            self.driver = None
        if self.timer:
            self.timer.timeEndPeriod(1)
            self.timer = None
        if self.synth:
            self.lib.delete_fluid_synth(self.synth)
            self.synth = None
        if self.settings:
            self.lib.delete_fluid_settings(self.settings)
            self.settings = None
