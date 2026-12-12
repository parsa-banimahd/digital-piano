import ctypes
import queue
import sys


class MidiInCaps(ctypes.Structure):
    _fields_ = [("manufacturer", ctypes.c_ushort), ("product", ctypes.c_ushort),
                ("version", ctypes.c_uint32), ("name", ctypes.c_wchar * 32),
                ("support", ctypes.c_uint32)]


class MidiInputs:
    def __init__(self, on_message, on_reset):
        self.on_message = on_message
        self.on_reset = on_reset
        self.queue = queue.SimpleQueue()
        self.devices = {}
        self.names = ()
        self.generation = 0
        self.available = sys.platform == "win32"
        if not self.available:
            return
        self.winmm = ctypes.WinDLL("winmm")
        self.callback_type = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint,
                                              ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)
        self.winmm.midiInGetNumDevs.restype = ctypes.c_uint
        self.winmm.midiInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MidiInCaps), ctypes.c_uint]
        self.winmm.midiInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint,
                                         self.callback_type, ctypes.c_size_t, ctypes.c_uint]
        for name in ("midiInStart", "midiInStop", "midiInReset", "midiInClose"):
            getattr(self.winmm, name).argtypes = [ctypes.c_void_p]

    def refresh(self):
        if not self.available:
            return
        names = []
        for index in range(self.winmm.midiInGetNumDevs()):
            caps = MidiInCaps()
            if self.winmm.midiInGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                names.append((index, caps.name))
        names = tuple(names)
        if names != self.names:
            self.close_devices()
            self.on_reset()
            self.names = names
        for index, name in names:
            if index in self.devices:
                continue
            generation = self.generation

            def receive(handle, message, instance, data, timestamp, device=index, version=generation):
                if message == 0x3C3:
                    self.queue.put((version, device, data))

            callback = self.callback_type(receive)
            handle = ctypes.c_void_p()
            if self.winmm.midiInOpen(ctypes.byref(handle), index, callback, 0, 0x30000) == 0:
                if self.winmm.midiInStart(handle) == 0:
                    self.devices[index] = (handle, callback, name)
                else:
                    self.winmm.midiInClose(handle)

    def drain(self):
        while True:
            try:
                generation, device, data = self.queue.get_nowait()
            except queue.Empty:
                return
            if generation == self.generation:
                self.on_message(device, data)

    def close_devices(self):
        self.generation += 1
        for handle, callback, name in self.devices.values():
            self.winmm.midiInStop(handle)
            self.winmm.midiInReset(handle)
            self.winmm.midiInClose(handle)
        self.devices.clear()

    def close(self):
        if self.available:
            self.close_devices()
