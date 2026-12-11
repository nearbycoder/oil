"""Compare the Darwin backend against the standard Linux backend."""
from pathlib import Path
import struct
import subprocess
import sys

from verify import expect, verify_image


def branch(start, end, link=False):
    return (0x94000000 if link else 0x14000000) | (((end - start) // 4) & 0x3FFFFFF)


def execute(tmp, runner, image, args=(), data=b""):
    # Run the exact entry code with the Darwin main(argc, argv) calling
    # convention inside a disposable Linux ARM64 executable.
    end, constants = verify_image(image)
    base, entry, function = 0x400000, 128, 768
    test = bytearray(end + len(constants))
    test[function:] = image[function:len(test)]
    struct.pack_into("<16sHHIQQQIHHHHHH", test, 0, b"\x7fELF\x02\x01\x01", 2, 183,
                     1, base + entry, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    struct.pack_into("<IIQQQQQQ", test, 64, 1, 5, 0, base, base, len(test), len(test), 65536)
    struct.pack_into("<5I", test, entry, 0xF94003E0, 0x910023E1,
                     branch(entry + 8, function, True), 0xD2800BA8, 0xD4000001)
    path = tmp / "arm-main"
    path.write_bytes(test)
    path.chmod(0o700)
    return subprocess.run([*runner, path, *args], input=data, capture_output=True, timeout=10)


def verify(tmp, arch, runner):
    command = [*runner, tmp / f"shared-{arch}"]
    seed = [*runner, f"../../seeds/oil-linux-{arch}"]
    cases = [
        (b"fn main()->unit{}", 0),
        (b"fn twice(u:u64)->u64{wrap_mul(u,2)}"
         b"fn main()->unit needs{native}{let x:u64=twice(21);process_exit(x)}", 42),
        (b"fn f(n:u64)->u64{if n!=0{65535/n}else{0}}"
         b"fn main()->unit needs{native}{process_exit(f(128))}", 255),
        (b"fn main()->unit needs{native}{let r=fold i in range(20) with n=0{wrap_add(n,i)};"
         b"process_exit(r)}", 190),
        (b"fn exit(n:u64)->unit needs{native}{process_exit(n)} "
         b"fn main()->unit needs{native}{for i in range(20){if i==11{exit(i)}}}", 11),
        (b"fn main()->unit needs{native}{let r=err(19);"
         b"match r{ok(v){process_exit(v)}err(e){process_exit(e)}}}", 19),
    ]
    for i, (source, expected) in enumerate(cases):
        src = tmp / "shared.oil"
        src.write_bytes(source)
        native = tmp / f"reference-{arch}-{i}"
        apple = tmp / f"target-{arch}-{i}"
        subprocess.run([*seed, "build", src, "-o", native], check=True, timeout=10)
        oracle = subprocess.run([*runner, native], capture_output=True, timeout=10)
        expect((oracle.returncode, oracle.stdout, oracle.stderr), (expected, b"", b""))
        subprocess.run([*command, src, "-o", apple], check=True, timeout=10)
        image = apple.read_bytes()
        verify_image(image)
        other = tmp / f"target-{'x64' if arch == 'arm64' else 'arm64'}-{i}"
        if other.exists():
            expect(image, other.read_bytes())
        if arch == "arm64":
            actual = execute(tmp, runner, image)
            expect((actual.returncode, actual.stdout, actual.stderr), (expected, b"", b""))
    for source in [
        b"fn main()->unit{let i:u64=true;}",
        b"fn main()->unit{process_exit(1)}",
        b"fn main()->unit{let x=9/0;}",
        b"fn main()->unit{let x=18446744073709551615+1;}",
        b"fn main()->unit{let x=3-4;}",
        b"fn main()->unit{let x=2;let x=3;}",
    ]:
        src.write_bytes(source)
        denied = tmp / "invalid"
        reference = subprocess.run([*seed, "check", src], capture_output=True, timeout=10)
        actual = subprocess.run([*command, src, "-o", denied], capture_output=True, timeout=10)
        expect((reference.returncode, actual.returncode, denied.exists()), (2, 2, False))
        expect(actual.stderr, reference.stderr)
    print(f"Verified shared checker and compiled Darwin control flow from linux-{arch}")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2], sys.argv[3:])
