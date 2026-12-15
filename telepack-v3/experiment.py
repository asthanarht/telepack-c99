"""telepack-v3 experiment: check -> freeze -> run -> post. Reuses the v1 process meter unchanged."""
import argparse
import ctypes
from ctypes import wintypes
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
V2 = ROOT.parent / "telepack-v2"
sys.path.insert(0, str(V1))
import benchmark as base

RESULTS = ROOT / "results"
BUILD = ROOT / "build"
PROTO = json.loads((ROOT / "protocol.json").read_text())
BIN = {"v2": V2 / "build" / "telepack.exe", "v3": BUILD / "telepack.exe",
       "lz4": base.BIN["lz4"], "zstd": base.BIN["zstd"]}
SUFFIX = {"v2": ".tpk", "v3": ".tpk", "lz4": ".lz4", "zstd": ".zst"}
FILES = ["telepack.c", "telepack.h", "bench_telepack.c", "test_telepack.c", "stats_telepack.c",
         "build.py", "experiment.py", "protocol.json", "SPEC.md"]
EXTRA = {"stats": BUILD / "stats-telepack.exe", "noprobe": BUILD / "telepack-noprobe.exe",
         "portable_crc": BUILD / "telepack-portable-crc.exe", "x64": BUILD / "telepack-x64.exe"}


def event(stage, **kwargs):
    with (RESULTS / "stages.jsonl").open("a") as out:
        print(json.dumps({"utc": base.utc(), "stage": stage, **kwargs}), file=out)


def source(name):
    if name == "hapt-imu":
        return V2 / "data" / "hapt-imu.raw"
    return V1 / "data" / "heldout" / (name + ".raw")


def manifest(name):
    folder = V2 if name == "hapt-imu" else V1
    return json.loads((folder / "results" / (name + ".input.json")).read_text())


def command(codec, direction, src, dst, schema, binary=None):
    if codec in ("v2", "v3"):
        args = ["encode", schema, src, dst, PROTO["row_target"]] if direction == "encode" else ["decode", src, dst]
        return [str(binary or BIN[codec]), *map(str, args)]
    return base.command(codec, direction, src, dst, PROTO["row_target"])


def system_times():
    idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
    value = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime
    return value(idle), value(kernel) + value(user)


def busy_percent(before, after):
    idle, total = after[0] - before[0], after[1] - before[1]
    return round(100.0 * (1 - idle / total), 1) if total else None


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
            assert int.from_bytes(head[10:12], "little") == (1 if version == 3 else 0)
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
                assert mode <= (5 if version == 2 else 6)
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
    """Pre-freeze compatibility, IEEE edge case and cross-build checks."""
    tests = {}
    for tag in ["", "-x64", "-ubsan"]:
        tests["test-telepack" + tag] = base.execute([BUILD / ("test-telepack" + tag + ".exe")])["stdout"].strip()
    raw = V1 / "examples" / "mixed.raw"
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        temp = pathlib.Path(tmp)
        for legacy, archive in [("v1", V1 / "examples" / "mixed.tpk"), ("v2", V2 / "examples" / "mixed-v2.tpk")]:
            base.execute(command("v3", "decode", archive, temp / (legacy + ".out"), base.SCHEMA))
            base.same(raw, temp / (legacy + ".out"))
            tests[legacy + "_example_decoded_by_v3"] = True
        archive = temp / "mixed-v3.tpk"
        base.execute(command("v3", "encode", raw, archive, base.SCHEMA))
        data = archive.read_bytes()
        cases = [data[:-1], data + b"x", data[:100] + bytes([data[100] ^ 1]) + data[101:],
                 data.replace(b"TPK3\x03", b"TPK2\x02", 1)]
        for i, blob in enumerate(cases):
            bad, out = temp / f"{i}.tpk", temp / f"{i}.raw"
            bad.write_bytes(blob)
            failure = base.execute(command("v3", "decode", bad, out, base.SCHEMA), expected=1)
            assert failure["returncode"] == 1 and not out.exists()
            tests["invalid-" + str(i)] = failure["stderr"].strip()
        edges = temp / "edges.raw"
        binary32 = [0, 0x80000000, 0x7f800000, 0xff800000, 0x7fc12345, 0x7fa54321, 1, 0x7f7fffff]
        binary64 = [0, 0x8000000000000000, 0x7ff0000000000000, 0xfff0000000000000,
                    0x7ff8123456789abc, 0x7ff0000000000042, 1, 0x7fefffffffffffff]
        edges.write_bytes(b"".join(struct.pack("<IQ", f, d) for f, d in zip(binary32, binary64)) * 65)
        development = {"ieee": (edges, "fd"),
                       "training": (V1 / "data" / "training" / "training.raw", base.SCHEMA),
                       "hapt-imu": (source("hapt-imu"), PROTO["schemas"]["hapt-imu"])}
        for name, (path, schema) in development.items():
            arm = temp / (name + ".tpk")
            base.execute(command("v3", "encode", path, arm, schema))
            for variant in ("x64", "portable_crc"):
                other = temp / f"{name}-{variant}.tpk"
                base.execute([EXTRA[variant], "encode", schema, path, other, PROTO["row_target"]])
                base.same(arm, other)
            restored = temp / (name + ".restored")
            base.execute([EXTRA["x64"], "decode", arm, restored])
            base.same(path, restored)
            native = temp / (name + ".native")
            base.execute(command("v3", "decode", arm, native, schema))
            base.same(path, native)
            tests["development-" + name] = {"raw_sha256": base.sha(path), "archive_bytes": arm.stat().st_size,
                                            "restored_sha256": base.sha(native),
                                            "archive_sha256": base.sha(arm), "x64_identical": True,
                                            "portable_crc_identical": True, "x64_decode": True,
                                            "layout": inspect_archive(arm, "v3")}
        modes = tests["development-ieee"]["layout"]["channel:type:mode"]
        assert "0:4:6" in modes and "1:3:6" in modes
    tests["sources"] = {name: base.sha(ROOT / name) for name in FILES}
    tests["binary"] = base.sha(BIN["v3"])
    base.save(RESULTS / "checks.json", tests)
    event("checks-passed")
    print(tests["test-telepack"], {k: v["archive_bytes"] for k, v in tests.items() if k.startswith("development")})


def validate(info):
    for name, digest in info["files"].items():
        assert base.sha(ROOT / name) == digest, name
    for name, digest in {**info["binaries"], **info["extra_binaries"]}.items():
        assert base.sha(BIN.get(name, EXTRA.get(name))) == digest, name
    for name, data in info["inputs"].items():
        assert source(name).stat().st_size == data["bytes"] and base.sha(source(name)) == data["sha256"]
    assert base.sha(V1 / "benchmark.py") == info["meter_sha256"]


def freeze():
    checks = json.loads((RESULTS / "checks.json").read_text())
    build = json.loads((RESULTS / "build.json").read_text())
    v2_freeze = json.loads((V2 / "results" / "freeze.json").read_text())
    assert set(build["core_object_undefined_symbols"]) <= {"memcpy", "memcmp", "memset"}
    assert {base.machine(p) for p in BIN.values()} == {0xAA64}
    assert platform.machine().lower() in ("arm64", "aarch64")
    assert not list((ROOT / "archives").glob("*"))
    for codec in ("v2", "lz4", "zstd"):
        assert base.sha(BIN[codec]) == v2_freeze["binaries"][codec], codec
    inputs = {}
    for name in PROTO["traces"]:
        m = manifest(name)
        schema = PROTO["schemas"].get(name, PROTO["schemas"]["synthetic"])
        inputs[name] = {"sha256": m["sha256"], "bytes": m["bytes"], "schema": schema}
        assert inputs[name] == v2_freeze["inputs"][name], name
    schedule = [[name, codec, r] for name in inputs for codec in PROTO["codecs"] for r in range(PROTO["repeats"])]
    random.Random(PROTO["order_seed"]).shuffle(schedule)
    info = {"utc": base.utc(), "files": checks["sources"], "meter_sha256": base.sha(V1 / "benchmark.py"),
            "binaries": {k: base.sha(p) for k, p in BIN.items()},
            "extra_binaries": {k: base.sha(p) for k, p in EXTRA.items()},
            "inputs": inputs, "schedule": schedule,
            "state": json.loads(base.execute([BIN["v3"], "info"])["stdout"]),
            "baseline_versions": {k: base.execute([BIN[k], "--version"])["stdout"].strip() for k in ("lz4", "zstd")},
            "v2_freeze_sha256": base.sha(V2 / "results" / "freeze.json"),
            "build_sha256": base.sha(RESULTS / "build.json"), "checks_sha256": base.sha(RESULTS / "checks.json"),
            "platform": platform.platform(), "cpu": PROTO["cpu"]}
    assert info["binaries"]["v3"] == checks["binary"] == build["binaries"]["telepack.exe"]["sha256"]
    assert info["state"]["encoder_bytes"] < 65536 and info["state"]["decoder_bytes"] < 65536
    validate(info)
    base.save(RESULTS / "freeze.json", info)
    digest = base.sha(RESULTS / "freeze.json")
    event("frozen", sha256=digest)
    print(digest, len(schedule), info["state"], info["baseline_versions"])


def run():
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    archives = ROOT / "archives"
    archives.mkdir(exist_ok=True)
    (RESULTS / "trials").mkdir(exist_ok=True)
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
                before = system_times()
                result = base.measure(cmd, info["cpu"])
                result["system_busy_percent"] = busy_percent(before, system_times())
                result["command"] = [pathlib.Path(x).name if pathlib.Path(x).is_absolute() else x for x in cmd]
                measurements[direction] = result
            base.same(source(name), restored)
            assert base.sha(restored) == meta["sha256"]
            trial = {"trace": name, "codec": codec, "repeat": rep, "utc": base.utc(),
                     "raw_bytes": meta["bytes"], "raw_sha256": meta["sha256"], "restored_sha256": base.sha(restored),
                     "archive": archive.name, "bytes": archive.stat().st_size, "sha256": base.sha(archive),
                     "layout": inspect_archive(archive, codec), **measurements}
            if codec == "v2":
                with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
                    other = pathlib.Path(tmp) / "legacy.raw"
                    base.execute(command("v3", "decode", archive, other, meta["schema"]))
                    base.same(source(name), other)
                    trial["v3_decodes_v2"] = True
            base.save(output, trial)
            restored.unlink()
            event("trial", index=index, name=stem, bytes=trial["bytes"])
            print(f'{index+1}/{len(info["schedule"])} {stem} {trial["bytes"]}', flush=True)
        else:
            trial = json.loads(output.read_text())
            assert base.sha(archive) == trial["sha256"]
        assert history.setdefault((name, codec), trial["sha256"]) == trial["sha256"]
    validate(info)
    event("complete", trials=len(info["schedule"]))


def post():
    """After all trials: mode-6 tag statistics and the probe ablation (sizes only, single encode)."""
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    assert len(list((RESULTS / "trials").glob("*.json"))) == len(info["schedule"])
    out = {}
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        temp = pathlib.Path(tmp)
        for name, meta in info["inputs"].items():
            archive = ROOT / "archives" / f"{name}-v3-0.tpk"
            stats = json.loads(base.execute([EXTRA["stats"], archive])["stdout"])
            ablation = temp / (name + "-noprobe.tpk")
            base.execute(command("v3", "encode", source(name), ablation, meta["schema"], EXTRA["noprobe"]))
            restored = temp / (name + ".raw")
            base.execute(command("v3", "decode", ablation, restored, meta["schema"]))
            base.same(source(name), restored)
            restored.unlink()
            out[name] = {"stats": stats, "v3_bytes": archive.stat().st_size,
                         "noprobe_bytes": ablation.stat().st_size, "noprobe_sha256": base.sha(ablation)}
            print(name, out[name]["v3_bytes"], out[name]["noprobe_bytes"], flush=True)
    base.save(RESULTS / "post.json", out)
    validate(info)
    event("post-complete")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions are required; do not use -O")
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["check", "freeze", "run", "post"])
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    try:
        {"check": check, "freeze": freeze, "run": run, "post": post}[args.stage]()
    except Exception as exc:
        event("failed", stage_name=args.stage, reason=str(exc))
        raise
