"""Build the C99 prototype and optional official native baseline CLIs."""
import argparse
import hashlib
import json
import pathlib
import platform
import struct
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parent


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cc", required=True, help="Compiler executable, including zig.exe")
    p.add_argument("--baselines", action="store_true")
    p.add_argument("--cross", action="store_true", help="Additional Windows x64 correctness binaries (Zig)")
    p.add_argument("--sanitize", action="store_true")
    a = p.parse_args()
    cc_path = pathlib.Path(a.cc).resolve()
    cc = [str(cc_path)] + (["cc"] if cc_path.stem == "zig" else [])
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    (ROOT / "results").mkdir(exist_ok=True)
    ext = ".exe" if platform.system() == "Windows" else ""
    records = []

    def run(args):
        command = cc + [str(x) for x in args]
        start = time.perf_counter()
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
        records.append({"command": command, "seconds": time.perf_counter() - start,
                        "exit": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
        if result.returncode:
            print(result.stderr)
            (ROOT / "results" / "build-failure.json").write_text(json.dumps(records, indent=2))
            raise SystemExit(result.returncode)

    flags = ["-std=c99", "-O3", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
             "-fno-fast-math", "-ffp-contract=off"]
    binaries = []
    for tag, extra in [("", [])] + ([("-x64", ["-target", "x86_64-windows-gnu"])] if a.cross else []):
        for name, source in [("telepack", "bench_telepack.c"), ("test-telepack", "test_telepack.c")]:
            output = build / (name + tag + ext)
            run(flags + extra + ["telepack.c", source, "-o", output])
            binaries.append(output)
    if a.sanitize:
        output = build / ("test-telepack-ubsan" + ext)
        run(flags + ["-O1", "-g", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                     "telepack.c", "test_telepack.c", "-o", output])
        binaries.append(output)
    obj = build / "telepack-core.obj"
    run(flags + ["-ffreestanding", "-fno-builtin", "-c", "telepack.c", "-o", obj])
    undefined = []
    if platform.system() == "Windows":
        data = obj.read_bytes()
        _, _, _, table, count, _, _ = struct.unpack_from("<HHIIIHH", data)
        strings = table + 18 * count
        i = 0
        while i < count:
            at = table + 18 * i
            name, value, section, _, storage, aux = struct.unpack_from("<8sIhHBB", data, at)
            if name[:4] == b"\0" * 4:
                pos = strings + int.from_bytes(name[4:], "little")
                name = data[pos:data.index(b"\0", pos)]
            name = name.rstrip(b"\0").decode("ascii")
            if section == 0 and storage == 2 and value == 0:
                undefined.append(name)
            i += 1 + aux
        assert not any(n.lstrip("_") in {"malloc", "calloc", "realloc", "free", "aligned_alloc"} for n in undefined)
    if a.baselines:
        lz = ROOT / "tools" / "lz4-1.11.1"
        sources = sorted((lz / "lib").glob("*.c")) + sorted((lz / "programs").glob("*.c"))
        output = build / ("lz4" + ext)
        run(["-std=c99", "-O3", "-DNDEBUG", "-D_WIN32_WINNT=0x0601", "-I", lz / "lib",
             *sources, "-o", output])
        binaries.append(output)
        zs = ROOT / "tools" / "zstd-1.5.7"
        sources = []
        for part in ["common", "compress", "decompress", "dictBuilder"]:
            sources += sorted((zs / "lib" / part).glob("*.c"))
        sources += sorted((zs / "programs").glob("*.c"))
        output = build / ("zstd" + ext)
        run(["-std=c99", "-O3", "-DNDEBUG", "-DZSTD_LEGACY_SUPPORT=0", "-DXXH_NAMESPACE=ZSTD_",
             "-D_WIN32_WINNT=0x0601", "-I", zs / "lib", "-I", zs / "lib" / "common",
             *sources, "-o", output])
        binaries.append(output)
    report = {
        "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "compiler": str(cc_path), "compiler_sha256": sha(cc_path),
        "compiler_version": subprocess.check_output(cc + ["--version"], text=True),
        "platform": platform.platform(), "commands": records,
        "binaries": {f.name: {"bytes": f.stat().st_size, "sha256": sha(f)} for f in binaries},
        "core_object_undefined_symbols": undefined,
    }
    (ROOT / "results" / "build.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({"binaries": list(report["binaries"]), "undefined_core_symbols": undefined}))


if __name__ == "__main__":
    main()
