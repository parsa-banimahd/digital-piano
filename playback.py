import ctypes
import os
import wave


DWORD = ctypes.c_uint32
WORD = ctypes.c_uint16


class WaveCaps(ctypes.Structure):
    _fields_ = [("manufacturer", WORD), ("product", WORD), ("version", DWORD),
                ("name", ctypes.c_wchar * 32), ("formats", DWORD), ("channels", WORD),
                ("reserved", WORD), ("support", DWORD)]


class WaveFormat(ctypes.Structure):
    _fields_ = [("tag", WORD), ("channels", WORD), ("rate", DWORD), ("bytes_per_second", DWORD),
                ("block_align", WORD), ("bits", WORD), ("extra_size", WORD)]


class WaveHeader(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("length", DWORD), ("recorded", DWORD),
                ("user", ctypes.c_size_t), ("flags", DWORD), ("loops", DWORD),
                ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


class MMTime(ctypes.Structure):
    _fields_ = [("kind", DWORD), ("value", DWORD), ("extra", DWORD)]


def output_devices():
    if os.name != "nt":
        return []
    library = ctypes.WinDLL("winmm")
    library.waveOutGetNumDevs.restype = ctypes.c_uint
    library.waveOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(WaveCaps), ctypes.c_uint]
    result = []
    for index in range(library.waveOutGetNumDevs()):
        caps = WaveCaps()
        if library.waveOutGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            result.append((caps.name, index))
    return result


class WavePlayer:
    def __init__(self, device=None):
        if os.name != "nt":
            raise RuntimeError("Audio playback is available on Windows.")
        self.library = ctypes.WinDLL("winmm")
        self.library.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint,
                                             ctypes.POINTER(WaveFormat), ctypes.c_size_t, ctypes.c_size_t, DWORD]
        for name in ("waveOutPause", "waveOutRestart", "waveOutReset", "waveOutClose"):
            getattr(self.library, name).argtypes = [ctypes.c_void_p]
        for name in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
            getattr(self.library, name).argtypes = [ctypes.c_void_p, ctypes.POINTER(WaveHeader), ctypes.c_uint]
        self.library.waveOutGetPosition.argtypes = [ctypes.c_void_p, ctypes.POINTER(MMTime), ctypes.c_uint]
        self.library.waveOutGetErrorTextW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
        self.device_id = 0xffffffff if device is None else device
        self.handle = ctypes.c_void_p()
        self.opened = False
        self.paused = False
        self.buffers = []
        self.source = None

    def check(self, code):
        if code:
            text = ctypes.create_unicode_buffer(256)
            self.library.waveOutGetErrorTextW(code, text, len(text))
            raise RuntimeError(text.value or f"Audio error {code}")

    def play(self, path):
        self.stop()
        try:
            self.source = wave.open(os.fspath(path), "rb")
            self.rate = self.source.getframerate()
            self.channels = self.source.getnchannels()
            self.width = self.source.getsampwidth()
            self.total_frames = self.source.getnframes()
            if self.source.getcomptype() != "NONE" or self.width not in (1, 2, 3, 4):
                raise ValueError("Only uncompressed PCM WAV files are supported.")
            align = self.channels * self.width
            format_info = WaveFormat(1, self.channels, self.rate, self.rate * align, align, self.width * 8, 0)
            self.check(self.library.waveOutOpen(ctypes.byref(self.handle), self.device_id,
                                                ctypes.byref(format_info), 0, 0, 0))
            self.opened = True
            self.paused = False
            self.base_frame = 0
            self.pump()
        except Exception:
            self.stop()
            raise

    def pump(self):
        if not self.opened:
            return False
        for header, buffer in self.buffers[:]:
            if header.flags & 1:
                self.check(self.library.waveOutUnprepareHeader(self.handle, ctypes.byref(header), ctypes.sizeof(header)))
                self.buffers.remove((header, buffer))
        while len(self.buffers) < 4:
            data = self.source.readframes(4096)
            if not data:
                break
            buffer = ctypes.create_string_buffer(data)
            header = WaveHeader(ctypes.cast(buffer, ctypes.c_void_p), len(data), 0, 0, 0, 0, None, 0)
            self.check(self.library.waveOutPrepareHeader(self.handle, ctypes.byref(header), ctypes.sizeof(header)))
            self.buffers.append((header, buffer))
            self.check(self.library.waveOutWrite(self.handle, ctypes.byref(header), ctypes.sizeof(header)))
        return bool(self.buffers)

    def playing(self):
        return self.pump()

    def position(self):
        if not self.opened:
            return 0.0
        value = MMTime(2, 0, 0)
        self.check(self.library.waveOutGetPosition(self.handle, ctypes.byref(value), ctypes.sizeof(value)))
        if value.kind == 2:
            frames = value.value
        elif value.kind == 4:
            frames = value.value // (self.channels * self.width)
        elif value.kind == 1:
            frames = value.value * self.rate // 1000
        else:
            frames = 0
        return min(self.total_frames, self.base_frame + frames) / self.rate

    def length(self):
        return self.total_frames / self.rate if self.opened else 0.0

    def toggle_pause(self):
        if self.opened:
            if self.paused:
                self.check(self.library.waveOutRestart(self.handle))
            else:
                self.check(self.library.waveOutPause(self.handle))
            self.paused = not self.paused

    def seek(self, seconds):
        if not self.opened:
            return
        paused = self.paused
        self.check(self.library.waveOutReset(self.handle))
        for header, _ in self.buffers:
            self.check(self.library.waveOutUnprepareHeader(self.handle, ctypes.byref(header), ctypes.sizeof(header)))
        self.buffers.clear()
        self.base_frame = min(self.total_frames, max(0, round(seconds * self.rate)))
        self.source.setpos(self.base_frame)
        if paused:
            self.check(self.library.waveOutPause(self.handle))
        self.pump()

    def stop(self):
        if self.opened:
            self.library.waveOutReset(self.handle)
            for header, _ in self.buffers:
                self.library.waveOutUnprepareHeader(self.handle, ctypes.byref(header), ctypes.sizeof(header))
            self.buffers.clear()
            self.library.waveOutClose(self.handle)
            self.handle = ctypes.c_void_p()
            self.opened = False
            self.paused = False
        if self.source is not None:
            self.source.close()
            self.source = None
