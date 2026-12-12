import struct
import wave


def duration(path):
    try:
        if path.suffix.lower() == ".wav":
            with wave.open(str(path), "rb") as audio:
                return audio.getnframes() / audio.getframerate()
        if path.suffix.lower() not in (".mid", ".midi") or path.stat().st_size > 32 * 1024 * 1024:
            return None
        return midi_duration(path.read_bytes())
    except (OSError, ValueError, EOFError, wave.Error, struct.error, ZeroDivisionError, IndexError):
        return None


def midi_duration(data):
    result = midi_timeline(data)
    return result[1] if result is not None else None


def midi_timeline(data):
    if len(data) < 14 or data[:4] != b"MThd":
        return None
    header_length, format_type, tracks, division = struct.unpack_from(">IHHH", data, 4)
    if header_length < 6 or format_type not in (0, 1) or division == 0 or division & 0x8000:
        return None
    position = 8 + header_length
    timeline = []
    sequence = 0
    end_tick = 0

    def variable(buffer, offset):
        value = 0
        for _ in range(4):
            byte = buffer[offset]
            offset += 1
            value = (value << 7) | (byte & 0x7f)
            if not byte & 0x80:
                return value, offset
        raise ValueError("Invalid MIDI variable length")

    for _ in range(tracks):
        if data[position:position + 4] != b"MTrk":
            return None
        size = struct.unpack_from(">I", data, position + 4)[0]
        track = data[position + 8:position + 8 + size]
        if len(track) != size:
            return None
        position += 8 + size
        offset = 0
        tick = 0
        running = None
        while offset < len(track):
            delta, offset = variable(track, offset)
            tick += delta
            status = track[offset]
            if status & 0x80:
                offset += 1
                if status < 0xf0:
                    running = status
                else:
                    running = None
            elif running is not None:
                status = running
            else:
                return None
            if status == 0xff:
                kind = track[offset]
                length, offset = variable(track, offset + 1)
                if offset + length > len(track):
                    return None
                if kind == 0x51 and length == 3:
                    timeline.append((tick, 0, sequence, int.from_bytes(track[offset:offset + 3], "big")))
                    sequence += 1
                offset += length
            elif status in (0xf0, 0xf7):
                length, offset = variable(track, offset)
                offset += length
            elif status < 0xf0:
                length = 1 if status & 0xf0 in (0xc0, 0xd0) else 2
                if offset + length > len(track) or any(byte & 0x80 for byte in track[offset:offset + length]):
                    return None
                message = status | (track[offset] << 8)
                if length == 2:
                    message |= track[offset + 1] << 16
                timeline.append((tick, 1, sequence, message))
                sequence += 1
                offset += length
            else:
                return None
            if offset > len(track):
                return None
        end_tick = max(end_tick, tick)
    seconds = 0.0
    last_tick = 0
    tempo = 500000
    messages = []
    for tick, kind, _, value in sorted(timeline):
        seconds += (tick - last_tick) * tempo / (division * 1000000)
        last_tick = tick
        if kind == 0:
            tempo = value
        else:
            messages.append((seconds, value))
    seconds += (end_tick - last_tick) * tempo / (division * 1000000)
    return messages, seconds
