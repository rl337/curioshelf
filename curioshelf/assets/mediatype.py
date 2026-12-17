"""What a blob is, from its first bytes, and a playable copy of sound the browsers cannot play as stored."""
from __future__ import annotations

import struct


def sniff(data: bytes) -> str:
    """The media type of `data` ('application/octet-stream' when unknown)."""
    head = data[:512].lstrip()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:3] == b"GIF":
        return "image/gif"
    if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in data[:2048]):
        return "image/svg+xml"
    if data[:4] == b"OggS":
        return "audio/ogg"
    if data[:3] == b"ID3" or data[:2] == b"\xff\xfb":
        return "audio/mpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data[:4] == b"fLaC":
        return "audio/flac"
    if data[:4] == b"caff":
        return "audio/x-caf"
    if data[4:8] == b"ftyp":
        early = data[:65536]
        return "audio/mp4" if data[8:12] in (b"M4A ", b"M4B ") or (b"soun" in early and b"vide" not in early) else "video/mp4"
    return "application/octet-stream"


def caf_to_wav(data: bytes) -> bytes | None:
    """A WAV with the same samples as a linear-PCM CAF, or None when the CAF holds something else (compressed audio).

    Only the container changes: browsers other than Safari cannot open CAF, and every browser opens WAV.  Big-endian samples are
    byte-swapped; 8, 16, 24 and 32-bit integers and 32 and 64-bit floats are kept as they are."""
    if data[:4] != b"caff":
        return None
    pos, desc, pcm = 8, None, None
    try:
        while pos + 12 <= len(data):
            kind, size = data[pos:pos + 4], struct.unpack(">q", data[pos + 4:pos + 12])[0]
            body = pos + 12
            if kind == b"desc":
                desc = struct.unpack(">d4sIIIII", data[body:body + 32])
            elif kind == b"data":
                end = len(data) if size < 0 else body + size
                pcm = data[body + 4:end]                      # the first four bytes are the edit count
                break
            if size < 0:
                break
            pos = body + size
    except struct.error:
        return None
    if desc is None or pcm is None or desc[1] != b"lpcm":
        return None
    rate, _, flags, bytes_per_packet, frames_per_packet, channels, bits = desc
    width = bytes_per_packet // max(channels, 1) if frames_per_packet == 1 else 0
    is_float, little = bool(flags & 1), bool(flags & 2)
    if width not in (1, 2, 3, 4, 8) or bits > width * 8 or (is_float and width not in (4, 8)) or channels < 1:
        return None
    if not little and width > 1:
        swapped = bytearray(len(pcm))
        usable = len(pcm) // width * width
        for i in range(width):
            swapped[i:usable:width] = pcm[width - 1 - i:usable:width]
        pcm = bytes(swapped[:usable])
    elif width == 1 and not is_float:
        pcm = bytes((b + 128) & 255 for b in pcm) if flags & 4 else pcm   # CAF 8-bit is signed unless flagged otherwise; WAV's is unsigned
    pcm = pcm[: len(pcm) // (width * channels) * (width * channels)]
    fmt_tag = 3 if is_float else 1
    block = width * channels
    fmt = struct.pack("<HHIIHH", fmt_tag, channels, int(rate), int(rate) * block, block, width * 8)
    body = b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body
