NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
CHORDS = (
    ("", frozenset((0, 4, 7))),
    ("m", frozenset((0, 3, 7))),
    ("dim", frozenset((0, 3, 6))),
    ("aug", frozenset((0, 4, 8))),
    ("sus2", frozenset((0, 2, 7))),
    ("sus4", frozenset((0, 5, 7))),
    ("7", frozenset((0, 4, 7, 10))),
    ("maj7", frozenset((0, 4, 7, 11))),
    ("m7", frozenset((0, 3, 7, 10))),
    ("m(maj7)", frozenset((0, 3, 7, 11))),
    ("m7b5", frozenset((0, 3, 6, 10))),
    ("dim7", frozenset((0, 3, 6, 9))),
)


def note_name(note):
    return f"{NOTE_NAMES[note % 12]}{note // 12 - 1}"


def possible_chord(notes):
    if not notes:
        return None
    bass = min(notes) % 12
    pitches = {note % 12 for note in notes}
    if len(pitches) < 3:
        return None
    roots = [bass] + sorted(pitches - {bass})
    for root in roots:
        intervals = frozenset((pitch - root) % 12 for pitch in pitches)
        for suffix, pattern in CHORDS:
            if intervals == pattern:
                name = NOTE_NAMES[root] + suffix
                return name if bass == root else f"{name}/{NOTE_NAMES[bass]}"
    return None
