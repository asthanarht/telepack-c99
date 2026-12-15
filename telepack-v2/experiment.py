"""Phase 3 CLI. Import the original process meter instead of changing its timing rules."""
import argparse
import json
import pathlib
import platform
import random
import struct
import sys
import tempfile
import zlib

ROOT = pathlib.Path(__file__).resolve().parent
V1 = ROOT.parent / "telepack-c99"
sys.path.insert(0, str(V1))
import benchmark as base

RESULTS = ROOT / "results"
BUILD = ROOT / "build"
PROTO = json.loads((ROOT / "protocol.json").read_text())
BIN = {"v1": base.BIN["telepack"], "v2": BUILD / "telepack.exe",
       "lz4": base.BIN["lz4"], "zstd": base.BIN["zstd"]}
SUFFIX = {"v1": ".tpk", "v2": ".tpk", "lz4": ".lz4", "zstd": ".zst"}
FILES = ["telepack.c", "telepack.h", "bench_telepack.c", "test_telepack.c",
         "profile_stages.c", "build.py", "experiment.py", "prepare_hapt.py",
         "protocol.json", "SPEC.md"]


def event(stage, **kwargs):
    with (RESULTS / "stages.jsonl").open("a") as out:
        print(json.dumps({"utc": base.utc(), "stage": stage, **kwargs}), file=out)


def source(name):
    folder = ROOT / "data" if name == "hapt-imu" else V1 / "data" / "heldout"
    return folder / (name + ".raw")


def command(codec, direction, src, dst, schema):
    if codec in ("v1", "v2"):
        args = ["encode", schema, src, dst, PROTO["row_target"]] if direction == "encode" else ["decode", src, dst]
        return [str(BIN[codec]), *map(str, args)]
    return base.command(codec, direction, src, dst, PROTO["row_target"])


def inspect_archive(path, codec):
    stats = {}
    with path.open("rb") as f:
        if codec in ("lz4", "zstd"):
            magic = b"\x04\x22\x4d\x18" if codec == "lz4" else b"\x28\xb5\x2f\xfd"
            header = f.read(5)
            assert header[:4] == magic and header[4] & 4, "baseline content checksum off"
            return {"content_checksum": True}
        version = int(codec[-1])
        total = index = overhead = 0
        while True:
            head = f.read(40)
            assert len(head) == 40 and head[:5] == b"TPK" + str(version).encode() + bytes([version])
            rows = int.from_bytes(head[8:10], "little")
            size, seq, before, crc = struct.unpack_from("<IQQI", head, 12)
            assert (seq, before) == (index, total) and head[7] == 40 + head[6]
            frame = head + f.read(head[6] + size)
            assert len(frame) == head[7] + size and zlib.crc32(frame[:32] + frame[36:]) == crc
            overhead += head[7]
            if head[5]:
                assert head[5] == 1 and not rows and not size and not f.read(1)
                break
            pos = head[7]
            for channel, kind in enumerate(frame[40:pos]):
                mode, length = struct.unpack_from("<BH", frame, pos)
                entry = stats.setdefault(f"{channel}:{kind}:{mode}", {"blocks": 0, "bytes": 0})
                entry["blocks"] += 1
                entry["bytes"] += length
                overhead += 3
                pos += 3 + length
            assert pos == len(frame)
            index += 1
            total += rows
    assert overhead + sum(s["bytes"] for s in stats.values()) == path.stat().st_size
    return {"rows": total, "data_frames": index, "headers": overhead, "channel:type:mode": stats}


def check():
    tests = {}
    for tag in ["", "-x64", "-ubsan"]:
        tests["test-telepack" + tag] = base.execute([BUILD / ("test-telepack" + tag + ".exe")])["stdout"].strip()
    examples = ROOT / "examples"
    examples.mkdir(exist_ok=True)
    raw = V1 / "examples" / "mixed.raw"
    archive = examples / "mixed-v2.tpk"
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        temp = pathlib.Path(tmp)
        original = V1 / "examples" / "mixed.tpk"
        base.execute(command("v2", "decode", original, temp / "v1.out", base.SCHEMA))
        base.same(raw, temp / "v1.out")
        base.execute(command("v2", "encode", raw, archive, base.SCHEMA))
        base.execute([BUILD / "telepack-x64.exe", "encode", base.SCHEMA, raw, temp / "x64.tpk"])
        base.same(archive, temp / "x64.tpk")
        base.execute([BUILD / "telepack-x64.exe", "decode", archive, temp / "restored"])
        base.same(raw, temp / "restored")
        tests["example"] = {"raw_sha256": base.sha(raw), "archive_sha256": base.sha(archive),
                            "bytes": archive.stat().st_size, "cross_architecture": True,
                            "v1_decode": True, "layout": inspect_archive(archive, "v2")}
        data = archive.read_bytes()
        cases = [data[:-1], data[:-52], data + b"x", data[:-52] + original.read_bytes()[-52:],
                 data[:100] + bytes([data[100] ^ 1]) + data[101:]]
        for i, blob in enumerate(cases):
            bad, out = temp / f"{i}.tpk", temp / f"{i}.raw"
            bad.write_bytes(blob)
            failure = base.execute(command("v2", "decode", bad, out, base.SCHEMA), expected=1)
            assert failure["returncode"] == 1 and not out.exists()
            tests["invalid-" + str(i)] = failure["stderr"].strip()
        tr = V1 / "data" / "training" / "training.raw"
        base.execute(command("v2", "encode", tr, temp / "train.tpk", base.SCHEMA))
        base.execute(command("v2", "decode", temp / "train.tpk", temp / "train.raw", base.SCHEMA))
        base.same(tr, temp / "train.raw")
        tests["training"] = {"raw_sha256": base.sha(tr), "archive_bytes": (temp / "train.tpk").stat().st_size,
                             "archive_sha256": base.sha(temp / "train.tpk")}
    tests["sources"] = {name: base.sha(ROOT / name) for name in FILES}
    tests["binary"] = base.sha(BIN["v2"])
    base.save(RESULTS / "checks.json", tests)
    event("checks-passed")
    print(tests["test-telepack"], tests["training"], tests["example"]["bytes"])


def validate(info):
    for name, digest in info["files"].items():
        assert base.sha(ROOT / name) == digest, name
    for name, digest in info["binaries"].items():
        assert base.sha(BIN[name]) == digest, name
    for name, data in info["inputs"].items():
        assert source(name).stat().st_size == data["bytes"] and base.sha(source(name)) == data["sha256"]
    assert base.sha(V1 / "benchmark.py") == info["meter_sha256"]
    for name, digest in info["profiles"].items():
        assert base.sha(BUILD / name) == digest


def freeze():
    checks = json.loads((RESULTS / "checks.json").read_text())
    old = json.loads((V1 / "results" / "freeze.json").read_text())
    build = json.loads((RESULTS / "build.json").read_text())
    assert set(build["core_object_undefined_symbols"]) <= {"memcpy", "memcmp", "memset"}
    assert {base.machine(p) for p in BIN.values()} == {0xAA64}
    assert platform.machine().lower() in ("arm64", "aarch64")
    assert not list((ROOT / "archives").glob("*"))
    inputs = {}
    for name in PROTO["traces"]:
        real = name == "hapt-imu"
        manifest = json.loads(((ROOT if real else V1) / "results" / (name + ".input.json")).read_text())
        inputs[name] = {"sha256": manifest["sha256"], "bytes": manifest["bytes"],
                        "schema": PROTO["schemas"][name if real else "synthetic"]}
    schedule = [[name, codec, r] for name in inputs for codec in PROTO["codecs"] for r in range(PROTO["repeats"])]
    random.Random(PROTO["order_seed"]).shuffle(schedule)
    info = {"utc": base.utc(), "files": checks["sources"], "meter_sha256": base.sha(V1 / "benchmark.py"),
            "profiles": {p.name: base.sha(p) for p in BUILD.glob("profile-*.exe")},
            "binaries": {k: base.sha(p) for k, p in BIN.items()}, "inputs": inputs, "schedule": schedule,
            "state": json.loads(base.execute([BIN["v2"], "info"])["stdout"]),
            "baseline_versions": {k: base.execute([BIN[k], "--version"])["stdout"].strip() for k in ("lz4", "zstd")},
            "v1_reference_hashes": old["binary_sha256"], "build_sha256": base.sha(RESULTS / "build.json"),
            "checks_sha256": base.sha(RESULTS / "checks.json"),
            "platform": platform.platform(), "cpu": PROTO["cpu"]}
    assert info["binaries"]["v2"] == checks["binary"] == build["binaries"]["telepack.exe"]["sha256"]
    assert info["state"]["encoder_bytes"] < 65536
    validate(info)
    base.save(RESULTS / "freeze.json", info)
    digest = base.sha(RESULTS / "freeze.json")
    event("frozen", sha256=digest)
    print(digest, len(schedule), info["state"], info["baseline_versions"])


def profile(info):
    for name in ("imu-high-noise", "gps-odometry"):
        for version in ("v1", "v2"):
            path = RESULTS / f"paired-{version}-{name}.json"
            if path.exists():
                continue
            passes = []
            for _ in range(PROTO["repeats"]):
                stats = json.loads(base.execute([BUILD / f"profile-{version}.exe", source(name)])["stdout"])
                assert stats["raw_bytes"] == info["inputs"][name]["bytes"]
                passes.append(stats)
            base.save(path, passes)
    event("paired-profiles-complete")


def run():
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    profile(info)
    archives = ROOT / "archives"
    archives.mkdir(exist_ok=True)
    history = {}
    for index, (name, codec, rep) in enumerate(info["schedule"]):
        meta = info["inputs"][name]
        stem = f"{name}-{codec}-{rep}"
        output = RESULTS / "trials" / f"{index:02d}-{stem}.json"
        archive = archives / (stem + SUFFIX[codec])
        restored = archives / (stem + ".restored")
        if not output.exists():
            if archive.exists() or restored.exists():
                raise RuntimeError("Unconfirmed prior trial: " + stem)
            measurements = {}
            for direction, src, dst in [("encode", source(name), archive), ("decode", archive, restored)]:
                cmd = command(codec, direction, src, dst, meta["schema"])
                result = base.measure(cmd, info["cpu"])
                result["command"] = [pathlib.Path(x).name if pathlib.Path(x).is_absolute() else x for x in cmd]
                measurements[direction] = result
            base.same(source(name), restored)
            assert base.sha(restored) == meta["sha256"]
            trial = {"trace": name, "codec": codec, "repeat": rep, "utc": base.utc(),
                     "raw_bytes": meta["bytes"], "raw_sha256": meta["sha256"], "restored_sha256": base.sha(restored),
                     "archive": archive.name, "bytes": archive.stat().st_size, "sha256": base.sha(archive),
                     "layout": inspect_archive(archive, codec), **measurements}
            if codec == "v1":
                with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
                    other = pathlib.Path(tmp) / "legacy.raw"
                    base.execute(command("v2", "decode", archive, other, meta["schema"]))
                    base.same(source(name), other)
                    trial["v2_decodes_legacy"] = True
            base.save(output, trial)
            restored.unlink()
            event("trial", index=index, name=stem, bytes=trial["bytes"])
            print(f'{index+1}/{len(info["schedule"])} {stem} {trial["bytes"]}', flush=True)
        else:
            trial = json.loads(output.read_text())
            assert base.sha(archive) == trial["sha256"]
        assert history.setdefault((name,codec), trial["sha256"]) == trial["sha256"]
    validate(info)
    event("complete", trials=len(info["schedule"]))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions are required; do not use -O")
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["check", "freeze", "run"])
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    try:
        {"check": check, "freeze": freeze, "run": run}[args.stage]()
    except Exception as exc:
        event("failed", stage_name=args.stage, reason=str(exc))
        raise
