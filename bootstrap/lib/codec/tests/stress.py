"""Optional large stream, capacity and independent PNG decoder checks."""
import base64
import random
import shutil
import subprocess
import tempfile
import zlib


def invoke(cmd, **kwargs):
    proc = subprocess.run(cmd, stderr=subprocess.PIPE, timeout=120, check=True, **kwargs)
    if proc.stderr:
        raise AssertionError((cmd, proc.stderr))
    return proc.stdout


def streaming(command):
    # A whole encoded string does not fit in workspace. Compare in blocks
    # that are each a multiple of three to keep exact output boundaries.
    block = 3 * 1024 * 1024
    rng = random.Random(4648)
    with tempfile.TemporaryFile() as raw, tempfile.TemporaryFile() as text, tempfile.TemporaryFile() as result:
        for _ in range(11):
            raw.write(rng.randbytes(block))
        raw.write(b"\0!")
        raw.seek(0)
        invoke([*command, "encode"], stdin=raw, stdout=text)
        raw.seek(0)
        text.seek(0)
        while data := raw.read(block):
            reference = base64.b64encode(data)
            if text.read(len(reference)) != reference:
                raise AssertionError("Base64 mismatch in large stream")
        if text.read(1):
            raise AssertionError("Unexpected Base64 suffix")
        text.seek(0)
        invoke([*command, "decode"], stdin=text, stdout=result)
        raw.seek(0)
        result.seek(0)
        while data := raw.read(block):
            if result.read(len(data)) != data:
                raise AssertionError("Large stream did not round trip")
        if result.read(1):
            raise AssertionError("Unexpected binary suffix")


def zlib_limit(command):
    limit = bytes(range(256)) * 32768
    stream = invoke(command, input=limit, stdout=subprocess.PIPE)
    data = zlib.decompressobj()
    if data.decompress(stream) != limit or not data.eof or data.unused_data:
        raise AssertionError("zlib exact fit")
    result = subprocess.run(command, input=limit + b"x", capture_output=True, timeout=30)
    if (result.returncode, result.stdout, result.stderr) != (2, b"", b"input exceeds 8388608\n"):
        raise AssertionError("zlib oversized input")


def decoded_frames(command):
    decoder = shutil.which("ffmpeg")
    if not decoder:
        print("Optional FFmpeg PNG check skipped")
        return
    rng = random.Random(2083)
    for width, height in ((1, 1), (496, 368), (1920, 1080)):
        pixels = rng.randbytes(3 * width * height)
        png = invoke([*command, str(width), str(height)], input=pixels, stdout=subprocess.PIPE)
        actual = invoke([decoder, "-loglevel", "error", "-threads", "1", "-i", "pipe:0",
                         "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                        input=png, stdout=subprocess.PIPE)
        if actual != pixels:
            raise AssertionError(("PNG decode", width, height))
    print("FFmpeg decoded three RGB24 frames with identical pixel bytes")
