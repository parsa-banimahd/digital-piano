import struct
import zlib


size = 256
pixels = bytearray()
for y in range(size):
    pixels.append(0)
    for x in range(size):
        if x < 12 or x >= 244 or y < 12 or y >= 244:
            color = (0, 0, 0, 0)
        elif y < 64 or y >= 210 or x < 25 or x >= 231:
            color = (28, 38, 55, 255)
        else:
            color = (245, 247, 250, 255)
            if any(abs(x - boundary) < 2 for boundary in (66, 107, 148, 189)):
                color = (65, 74, 87, 255)
            if y < 150 and any(left <= x < left + 24 for left in (54, 95, 177)):
                color = (19, 25, 35, 255)
        pixels.extend(color)


def chunk(name, data):
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data) & 0xFFFFFFFF)


png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
       + chunk(b"IDAT", zlib.compress(bytes(pixels), 9)) + chunk(b"IEND", b""))
with open("piano.ico", "wb") as icon:
    icon.write(struct.pack("<HHH", 0, 1, 1))
    icon.write(struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22))
    icon.write(png)
