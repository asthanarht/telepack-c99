"""Reproducible tests, training freeze, and Windows native-process measurements."""
import argparse
import csv
import ctypes
import datetime
import hashlib
import json
import os
import pathlib
import platform
import random
import statistics
import struct
import subprocess
import tempfile
import time
import zlib
from ctypes import wintypes

ROOT = pathlib.Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SCHEMA = "Tffffffddfib"
EXT = ".exe" if os.name == "nt" else ""
BIN = {name: ROOT / "build" / (name + EXT) for name in ("telepack", "lz4", "zstd")}
SUFFIX = {"telepack": ".tpk", "lz4": ".lz4", "zstd": ".zst"}
FROZEN_FILES = ["telepack.h", "telepack.c", "bench_telepack.c", "test_telepack.c",
                "build.py", "benchmark.py", "SPEC.md", "protocol.json"]


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, indent=2)
        f.write("\n")


def stage(name, **details):
    with (RESULTS / "stages.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"utc": utc(), "stage": name, **details}) + "\n")


def execute(command, expected=0):
    result = subprocess.run([str(x) for x in command], capture_output=True, text=True, timeout=1800)
    record = {"command": [str(x) for x in command], "returncode": result.returncode,
              "stdout": result.stdout, "stderr": result.stderr}
    if (expected == 0 and result.returncode != 0) or (expected != 0 and result.returncode == 0):
        raise RuntimeError(json.dumps(record))
    return record


def same(a, b):
    assert a.stat().st_size == b.stat().st_size
    with a.open("rb") as fa, b.open("rb") as fb:
        while True:
            left = fa.read(1024 * 1024)
            right = fb.read(1024 * 1024)
            assert left == right, (str(a), str(b))
            if not left:
                break
    assert sha(a) == sha(b)


def command(codec, direction, source, output, target):
    if codec == "telepack":
        args = ["encode", SCHEMA, source, output, str(target)] if direction == "encode" else ["decode", source, output]
    elif codec == "lz4":
        args = ["-q", "-1", "--content-size", source, output] if direction == "encode" else ["-q", "-d", source, output]
    else:
        args = ["-q", "-19", "--single-thread", "--check", source, "-o", output] if direction == "encode" else ["-q", "-d", source, "-o", output]
    return [str(BIN[codec]), *map(str, args)]


def frames(data):
    pos = 0
    result = []
    while pos < len(data):
        assert data[pos:pos + 4] == b"TPK1"
        size = data[pos + 7] + struct.unpack_from("<I", data, pos + 12)[0]
        frame = data[pos:pos + size]
        assert len(frame) == size
        assert zlib.crc32(frame[:32] + frame[36:]) == struct.unpack_from("<I", frame, 32)[0]
        result.append((pos, size))
        pos += size
    return result


def tests():
    log = []
    for label in ["test-telepack", "test-telepack-ubsan", "test-telepack-x64"]:
        binary = ROOT / "build" / (label + EXT)
        if binary.exists():
            log.append(execute([binary]))
    with tempfile.TemporaryDirectory(prefix="tp-tests-", dir=ROOT / "build") as directory:
        work = pathlib.Path(directory)
        source = work / "edge.raw"
        log.append(execute([BIN["telepack"], "generate", "0", "10000", "15937", source]))
        archive = work / "edge.tpk"
        restored = work / "edge.restored"
        log.append(execute(command("telepack", "encode", source, archive, 256)))
        log.append(execute(command("telepack", "decode", archive, restored, 256)))
        same(source, restored)
        data = archive.read_bytes()
        layout = frames(data)
        x64 = ROOT / "build" / ("telepack-x64" + EXT)
        if x64.exists():
            raw_x64, archive_x64 = work / "x64.raw", work / "x64.tpk"
            log.append(execute([x64, "generate", "0", "10000", "15937", raw_x64]))
            same(source, raw_x64)
            log.append(execute([x64, "encode", SCHEMA, source, archive_x64, "256"]))
            same(archive, archive_x64)
            decoded_x64 = work / "x64.restored"
            log.append(execute([x64, "decode", archive, decoded_x64]))
            same(source, decoded_x64)
        variants = {
            "truncated": data[:-1], "missing-end": data[:layout[-1][0]],
            "trailing": data + b"x", "bad-crc": data[:100] + bytes([data[100] ^ 1]) + data[101:],
            "reordered": data[layout[1][0]:layout[2][0]] + data[:layout[1][0]] + data[layout[2][0]:],
        }
        for name, value in variants.items():
            invalid, dest = work / (name + ".tpk"), work / (name + ".out")
            invalid.write_bytes(value)
            log.append(execute(command("telepack", "decode", invalid, dest, 256), expected=1))
            assert not dest.exists(), "failed CLI must remove its own partial output"
        # A forged CRC cannot legitimize illegal windows, widths, or field values.
        for kind, type_id, rows, payload in [
            ("reuse-before-window", 4, 2, b"\0\0\0\0\x01"),
            ("invalid-window", 4, 2, b"\0\0\0\0\xff\x0f"),
            ("int-width-65", 2, 2, b"\0" * 8 + b"\x41"),
            ("nonshortest-ts-bucket", 1, 3, b"\0" * 16 + b"\x01\0"),
        ]:
            head = bytearray(41)
            head[:4] = b"TPK1"
            head[4:8] = bytes([1, 0, 1, 41])
            struct.pack_into("<H", head, 8, rows)
            column = b"\x01" + struct.pack("<H", len(payload)) + payload
            struct.pack_into("<I", head, 12, len(column))
            head[40] = type_id
            forged = head + column
            struct.pack_into("<I", forged, 32, zlib.crc32(forged[:32] + forged[36:]))
            invalid, dest = work / (kind + ".tpk"), work / (kind + ".out")
            invalid.write_bytes(forged)
            log.append(execute(command("telepack", "decode", invalid, dest, 256), expected=1))
            assert not dest.exists()
        before = archive.read_bytes()
        log.append(execute(command("telepack", "encode", source, archive, 256), expected=1))
        assert archive.read_bytes() == before
        incomplete = work / "incomplete.raw"
        incomplete.write_bytes(source.read_bytes()[:-1])
        dest = work / "incomplete.tpk"
        log.append(execute(command("telepack", "encode", incomplete, dest, 256), expected=1))
        assert not dest.exists()
        for codec in ["lz4", "zstd"]:
            encoded, decoded = work / ("smoke" + SUFFIX[codec]), work / (codec + ".raw")
            log.append(execute(command(codec, "encode", source, encoded, 256)))
            log.append(execute(command(codec, "decode", encoded, decoded, 256)))
            same(source, decoded)
        result = {"utc": utc(), "commands": log, "raw_sha256": sha(source),
                  "tpk_sha256": sha(archive), "raw_bytes": source.stat().st_size,
                  "tpk_bytes": archive.stat().st_size, "frame_crc_independent_check": len(layout),
                  "cross_architecture": x64.exists(), "passed": True}
    save(RESULTS / "tests.json", result)
    stage("tests-passed", commands=len(log))
    print(json.dumps({k: v for k, v in result.items() if k != "commands"}))


def train():
    assert not (RESULTS / "freeze.json").exists(), "training is forbidden after freeze"
    protocol = json.loads((ROOT / "protocol.json").read_text())
    settings = protocol["training"]
    directory = ROOT / "data" / "training"
    directory.mkdir(parents=True, exist_ok=True)
    raw = directory / "training.raw"
    generation = execute([BIN["telepack"], "generate", "0", settings["rows"], settings["seed"], raw])
    trials = []
    for target in settings["row_targets"]:
        archive = directory / f"rows-{target}.tpk"
        restored = directory / f"rows-{target}.restored"
        enc = execute(command("telepack", "encode", raw, archive, target))
        dec = execute(command("telepack", "decode", archive, restored, target))
        same(raw, restored)
        trials.append({"target": target, "bytes": archive.stat().st_size, "sha256": sha(archive),
                       "encode": enc, "decode": dec, "roundtrip_sha256": sha(restored)})
        restored.unlink()
    chosen = min(trials, key=lambda x: (x["bytes"], -x["target"]))
    result = {"utc": utc(), "raw_bytes": raw.stat().st_size, "raw_sha256": sha(raw),
              "generation": generation, "trials": trials, "selected_target": chosen["target"]}
    save(RESULTS / "training.json", result)
    stage("training-complete", selected_target=chosen["target"])
    print(json.dumps({"selected_target": chosen["target"], "sizes": {x["target"]: x["bytes"] for x in trials}}))


def machine(path):
    with path.open("rb") as f:
        assert f.read(2) == b"MZ"
        f.seek(60)
        pos = int.from_bytes(f.read(4), "little")
        f.seek(pos)
        assert f.read(4) == b"PE\0\0"
        return int.from_bytes(f.read(2), "little")


def affinity_cpu():
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t),
                                          ctypes.POINTER(ctypes.c_size_t)]
    api.GetProcessAffinityMask.restype = wintypes.BOOL
    process, system = ctypes.c_size_t(), ctypes.c_size_t()
    if not api.GetProcessAffinityMask(wintypes.HANDLE(-1), ctypes.byref(process), ctypes.byref(system)):
        raise ctypes.WinError(ctypes.get_last_error())
    return (process.value & -process.value).bit_length() - 1


def freeze():
    assert os.name == "nt", "lifetime working-set/affinity measurement currently requires Windows"
    assert not (ROOT / "data" / "heldout").exists(), "held-out files must not exist before freeze"
    tests_result = json.loads((RESULTS / "tests.json").read_text())
    assert tests_result["passed"]
    protocol = json.loads((ROOT / "protocol.json").read_text())
    training = json.loads((RESULTS / "training.json").read_text())
    machines = {name: machine(path) for name, path in BIN.items()}
    assert len(set(machines.values())) == 1
    assert machines["telepack"] == 0xAA64 if platform.machine().lower() in {"arm64", "aarch64"} else machines["telepack"] == 0x8664
    schedule = [{"trace": trace["name"], "codec": codec, "repeat": repeat}
                for trace in protocol["heldout"] for codec in BIN
                for repeat in range(protocol["benchmarks"]["repetitions"])]
    random.Random(protocol["benchmarks"]["shuffle_seed"]).shuffle(schedule)
    record = {
        "utc": utc(), "files_sha256": {name: sha(ROOT / name) for name in FROZEN_FILES},
        "binary_sha256": {name: sha(path) for name, path in BIN.items()},
        "build_sha256": sha(RESULTS / "build.json"), "tests_sha256": sha(RESULTS / "tests.json"),
        "training_sha256": sha(RESULTS / "training.json"), "selected_target": training["selected_target"],
        "machines": machines, "platform": platform.platform(), "logical_cpus": os.cpu_count(),
        "cpu": affinity_cpu(), "schedule": schedule,
        "versions": {name: execute([path, "--version"]) for name, path in BIN.items() if name != "telepack"},
        "state_sizes": json.loads(execute([BIN["telepack"], "info"])["stdout"]),
        "baseline_source_sha256": {p.name: sha(p) for p in (ROOT / "tools").glob("*.zip")},
    }
    save(RESULTS / "freeze.json", record)
    stage("frozen", freeze_sha256=sha(RESULTS / "freeze.json"))
    print(json.dumps({"freeze_sha256": sha(RESULTS / "freeze.json"),
                      "selected_target": record["selected_target"], "trials": len(schedule), "cpu": record["cpu"]}))


def verify_freeze(record):
    for name, digest in record["files_sha256"].items():
        assert sha(ROOT / name) == digest, f"source changed after freeze: {name}"
    for name, digest in record["binary_sha256"].items():
        assert sha(BIN[name]) == digest, f"binary changed after freeze: {name}"


def measure(cmd, cpu):
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ("peak", "working", "pp", "p", "pn", "n", "pf", "ppf")]
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    api.SetProcessAffinityMask.restype = wintypes.BOOL
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    start = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        if not api.SetProcessAffinityMask(int(p._handle), 1 << cpu):
            raise ctypes.WinError(ctypes.get_last_error())
        out, err = p.communicate(timeout=1800)
        elapsed = time.perf_counter() - start
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(int(p._handle), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        assert counters.peak > 0
        result = {"command": cmd, "seconds": elapsed, "peak_bytes": counters.peak,
                  "stdout": out.decode(errors="replace"), "stderr": err.decode(errors="replace"),
                  "returncode": p.returncode}
        if p.returncode:
            stage("measurement-failed", **result)
            raise RuntimeError(json.dumps(result))
        return result
    except BaseException:
        if p.poll() is None:
            p.kill()
            p.communicate()
        raise


def run():
    frozen = json.loads((RESULTS / "freeze.json").read_text())
    verify_freeze(frozen)
    protocol = json.loads((ROOT / "protocol.json").read_text())
    heldout = ROOT / "data" / "heldout"
    heldout.mkdir(parents=True, exist_ok=True)
    manifests = {}
    for profile, trace in enumerate(protocol["heldout"], 1):
        raw = heldout / (trace["name"] + ".raw")
        manifest_path = RESULTS / (trace["name"] + ".input.json")
        if not manifest_path.exists():
            assert not raw.exists(), "unconfirmed generation: inspect before retrying"
            generated = execute([BIN["telepack"], "generate", profile, trace["rows"], trace["seed"], raw])
            assert raw.stat().st_size == trace["rows"] * protocol["raw_record_bytes"]
            save(manifest_path, {"utc": utc(), "bytes": raw.stat().st_size, "sha256": sha(raw),
                                 "generation": generated, "trace": trace})
        manifest = json.loads(manifest_path.read_text())
        assert raw.stat().st_size == manifest["bytes"] and sha(raw) == manifest["sha256"]
        manifests[trace["name"]] = manifest
    archives = ROOT / "archives"
    archives.mkdir(exist_ok=True)
    for index, trial in enumerate(frozen["schedule"]):
        name, codec, repeat = trial["trace"], trial["codec"], trial["repeat"]
        result_path = RESULTS / "trials" / f"{index:02d}-{name}-{codec}-{repeat}.json"
        if result_path.exists():
            continue
        source = heldout / (name + ".raw")
        archive = archives / f"{name}-{codec}-{repeat}{SUFFIX[codec]}"
        restored = archives / f"{name}-{codec}-{repeat}.restored"
        assert not archive.exists() and not restored.exists(), "unconfirmed trial: inspect before retrying"
        encoded = measure(command(codec, "encode", source, archive, frozen["selected_target"]), frozen["cpu"])
        decoded = measure(command(codec, "decode", archive, restored, frozen["selected_target"]), frozen["cpu"])
        same(source, restored)
        result = {**trial, "utc": utc(), "input_bytes": source.stat().st_size,
                  "input_sha256": manifests[name]["sha256"], "archive_bytes": archive.stat().st_size,
                  "archive_sha256": sha(archive), "restored_sha256": sha(restored),
                  "encode": encoded, "decode": decoded, "roundtrip": True}
        save(result_path, result)
        restored.unlink()
        stage("trial-complete", index=index, trace=name, codec=codec, repeat=repeat,
              archive_bytes=result["archive_bytes"])
        print(f'{index + 1}/{len(frozen["schedule"])} {name} {codec} bytes={result["archive_bytes"]}', flush=True)
    verify_freeze(frozen)
    report()


def report():
    frozen = json.loads((RESULTS / "freeze.json").read_text())
    verify_freeze(frozen)
    trials = [json.loads(p.read_text()) for p in sorted((RESULTS / "trials").glob("*.json"))]
    assert len(trials) == len(frozen["schedule"])
    rows = []
    for name in sorted({t["trace"] for t in trials}):
        for codec in BIN:
            group = [t for t in trials if t["trace"] == name and t["codec"] == codec]
            assert len(group) == 3 and {t["repeat"] for t in group} == {0, 1, 2}
            assert len({t["archive_sha256"] for t in group}) == 1
            assert all(t["input_sha256"] == t["restored_sha256"] and t["roundtrip"] for t in group)
            raw_bytes, archive_bytes = group[0]["input_bytes"], group[0]["archive_bytes"]
            item = {"trace": name, "codec": codec, "raw_bytes": raw_bytes, "archive_bytes": archive_bytes,
                    "ratio_raw_over_archive": raw_bytes / archive_bytes,
                    "encode_MB_s": raw_bytes / statistics.median(t["encode"]["seconds"] for t in group) / 1e6,
                    "decode_MB_s": raw_bytes / statistics.median(t["decode"]["seconds"] for t in group) / 1e6,
                    "encode_peak_KiB": max(t["encode"]["peak_bytes"] for t in group) / 1024,
                    "decode_peak_KiB": max(t["decode"]["peak_bytes"] for t in group) / 1024,
                    "archive_sha256": group[0]["archive_sha256"], "roundtrip": True}
            rows.append(item)
    (RESULTS / "scoreboard.json").write_text(json.dumps(rows, indent=2) + "\n")
    with (RESULTS / "scoreboard.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["test", "train", "freeze", "run", "report"])
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    try:
        {"test": tests, "train": train, "freeze": freeze, "run": run, "report": report}[args.stage]()
    except BaseException as error:
        stage("failed", command=args.stage, error=repr(error))
        raise
