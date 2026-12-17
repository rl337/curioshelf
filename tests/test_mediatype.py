"""Blob typing and the CAF to WAV copy that lets a browser play CAF sound."""
import struct
import wave
import io

from curioshelf.assets.mediatype import caf_to_wav, sniff


def caf(rate=48000, channels=1, bits=16, flags=2, samples=(0, 1000, -1000, 32767)):
    width = bits // 8
    fmt = ">" if not flags & 2 else "<"
    body = b"".join(struct.pack(fmt + {2: "h", 4: "i"}[width], s) for s in samples for _ in range(channels))
    desc = struct.pack(">d4sIIIII", rate, b"lpcm", flags, width * channels, 1, channels, bits)
    return b"caff" + struct.pack(">HH", 1, 0) + b"desc" + struct.pack(">q", 32) + desc + b"data" + struct.pack(">q", len(body) + 4) + b"\0\0\0\0" + body


def test_sniff_knows_the_sound_containers():
    assert sniff(caf()) == "audio/x-caf"
    assert sniff(b"\0\0\0\x18ftypM4A \0\0\0\0M4A mp42") == "audio/mp4"
    assert sniff(b"\0\0\0\x18ftypisom" + b"\0" * 20 + b"vide") == "video/mp4"
    assert sniff(b"fLaC....") == "audio/flac" and sniff(b"RIFF\0\0\0\0WAVEfmt ") == "audio/wav"
    assert sniff(b"junk") == "application/octet-stream"


def test_little_endian_pcm_caf_becomes_the_same_samples_in_a_wav():
    wav = caf_to_wav(caf())
    with wave.open(io.BytesIO(wav)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 48000, 4)
        assert struct.unpack("<4h", w.readframes(4)) == (0, 1000, -1000, 32767)


def test_big_endian_samples_are_swapped_and_stereo_kept():
    wav = caf_to_wav(caf(channels=2, flags=0))
    with wave.open(io.BytesIO(wav)) as w:
        assert w.getnchannels() == 2
        assert struct.unpack("<8h", w.readframes(4)) == (0, 0, 1000, 1000, -1000, -1000, 32767, 32767)


def test_24_bit_little_endian_is_kept_as_is():
    body = bytes([1, 2, 3, 4, 5, 6])
    desc = struct.pack(">d4sIIIII", 44100, b"lpcm", 2, 3, 1, 1, 24)
    data = b"caff" + struct.pack(">HH", 1, 0) + b"desc" + struct.pack(">q", 32) + desc + b"data" + struct.pack(">q", 10) + b"\0\0\0\0" + body
    wav = caf_to_wav(data)
    with wave.open(io.BytesIO(wav)) as w:
        assert w.getsampwidth() == 3 and w.readframes(2) == body


def test_compressed_or_foreign_data_gives_none():
    desc = struct.pack(">d4sIIIII", 44100, b"aac ", 0, 0, 1024, 2, 0)
    data = b"caff" + struct.pack(">HH", 1, 0) + b"desc" + struct.pack(">q", 32) + desc + b"data" + struct.pack(">q", 8) + b"\0" * 8
    assert caf_to_wav(data) is None and caf_to_wav(b"RIFF....") is None
