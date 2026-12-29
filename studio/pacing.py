"""Adjust quiet margins only. Raw takes are immutable, timestamps are PCM sample counts."""
from array import array
import wave

from storage import StudioError

PAUSES = {
    "Natural": {
        "phrase": 145, "sentence": 300, "paragraph": 440, "item": 315,
        "heading": 680, "table": 620, "callout": 760, "section": 1250,
    },
    "Roomy": {
        "phrase": 215, "sentence": 410, "paragraph": 630, "item": 460,
        "heading": 900, "table": 820, "callout": 980, "section": 1550,
    },
    "Original": {},
}


def margins(pcm, rate):
    # Stop at the first non-quiet sample. Never scan into pauses inside the speech.
    # Supported inputs are mono 16-bit little-endian WAVs on Windows.
    samples = array("h", pcm)
    limit = min(len(samples) // 2, int(rate * 1.5))
    head = next((i for i in range(limit) if abs(samples[i]) > 12), limit)
    tail = next((i for i in range(limit) if abs(samples[-1-i]) > 12), limit)
    return head, tail


def timeline(records, rate, pace):
    """Assign gaps once between two neighboring takes, keeping at least 45 ms of existing room."""
    if pace not in PAUSES:
        raise StudioError("Choose a supported pause setting.")
    trims = [[0, 0, 0] for _ in records]
    if pace != "Original":
        guard = round(rate * .045)
        for i, (before, after) in enumerate(zip(records, records[1:])):
            goal = round(rate * PAUSES[pace][before["after"]] / 1000)
            left, right = before["tail"], after["head"]
            remove = left + right - goal
            if remove < 0:
                trims[i][2] = -remove
            else:
                trims[i][1] = min(remove, max(0, left - guard))
                trims[i+1][0] = min(remove - trims[i][1], max(0, right - guard))
    index = []
    cursor = 0
    for r, (lead, tail, pad) in zip(records, trims):
        n = r["count"] - lead - tail
        index.append(dict(id=r["ids"][0], page=r["pages"][0], ids=r["ids"], pages=r["pages"],
                          start=cursor, frames=n + pad, take=r["take"], offset=lead,
                          audio_frames=n, gap_frames=pad, boundary=r["after"]))
        cursor += n + pad
    return cursor, index


def pcm_stream(paths, index, checkpoint):
    """Feed preview and both encoders identical bytes, with no intermediate book-sized WAV."""
    for path, entry in zip(paths, index, strict=True):
        checkpoint()
        with wave.open(str(path), "rb") as src:
            src.setpos(entry["offset"])
            pcm = src.readframes(entry["audio_frames"])
        if len(pcm) != 2 * entry["audio_frames"]:
            raise StudioError("A recording changed during playback preparation. Try exporting again.")
        yield pcm
        if entry["gap_frames"]:
            yield bytes(2 * entry["gap_frames"])
