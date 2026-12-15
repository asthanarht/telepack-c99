"""Run `check`, `freeze`, then `run` on Windows ARM64. No destructive restarts."""
import argparse
import json
from pathlib import Path
import platform
import random
import struct
import sys
import tempfile
import zlib

ROOT = Path(__file__).resolve().parent
V1, V2, V3 = (ROOT.parent / n for n in ("telepack-c99", "telepack-v2", "telepack-v3"))
sys.path.insert(0, str(V1))
import benchmark as base

BUILD, RESULTS, ARCH = ROOT / "build", ROOT / "results", ROOT / "archives"
PROTO = json.loads((ROOT / "protocol.json").read_text())
BIN = {"v4": BUILD / "telepack.exe", "v3": V3 / "build" / "telepack.exe",
       "lz4": base.BIN["lz4"], "zstd": base.BIN["zstd"]}
EXT = {"v4": ".tpk", "v3": ".tpk", "lz4": ".lz4", "zstd": ".zst"}
FILES = ["telepack.c", "telepack.h", "test_telepack.c", "bench_telepack.c",
         "build.py", "experiment.py", "prepare_mhealth.py", "protocol.json", "SPEC.md"]


def event(label, **fields):
    with (RESULTS / "stages.jsonl").open("a") as out:
        print(json.dumps({"stage": label, "utc": base.utc(), **fields}), file=out)


def source(name):
    if name == "mhealth":
        return ROOT / "data" / "mhealth.raw"
    if name == "hapt-imu":
        return V2 / "data" / "hapt-imu.raw"
    return V1 / "data" / "heldout" / (name + ".raw")


def command(codec, op, src, dest, schema):
    if codec in ("v3", "v4"):
        args = [schema, src, dest, PROTO["rows"]] if op == "encode" else [src, dest]
        return [str(BIN[codec]), op, *map(str, args)]
    return base.command(codec, op, src, dest, PROTO["rows"])


def inspect(path, codec):
    if codec not in ("v3", "v4"):
        with path.open("rb") as f:
            h = f.read(5)
        assert h[:4] == (b"\x04\x22\x4d\x18" if codec == "lz4" else b"\x28\xb5\x2f\xfd") and h[4] & 4
        return {"content_checksum": True}
    version = int(codec[-1])
    frames = total = overhead = keyframes = exceptions = 0
    modes = {}
    with path.open("rb") as f:
        while True:
            h = f.read(40)
            assert h[:5] == b"TPK" + str(version).encode() + bytes([version])
            assert h[7] == 40 + h[6] and h[5] in (0, 1)
            n, mark, size, seq, before, crc = struct.unpack_from("<HHIQQI", h, 8)
            assert (seq, before) == (frames, total)
            assert mark == (1 if version == 3 else int(not h[5] and frames % 16 == 0))
            frame = h + f.read(h[6] + size)
            assert len(frame) == h[7] + size and zlib.crc32(frame[:32] + frame[36:]) == crc
            overhead += h[7]
            if h[5]:
                assert not size and not n and not f.read(1)
                break
            keyframes += mark if version == 4 else 1
            pos = h[7]
            for kind in frame[40:pos]:
                mode, length = struct.unpack_from("<BH", frame, pos)
                assert mode <= (6 if version == 3 else 8) and not (version == 4 and mode == 6)
                pos += 3
                overhead += 3
                if mode == 7:
                    assert kind in (3, 4) and frame[pos] < 10 and frame[pos + 1] <= n // 8
                    exceptions += frame[pos + 1]
                item = modes.setdefault(str(mode), {"blocks": 0, "values": 0, "payload": 0})
                item["blocks"] += 1
                item["values"] += n
                item["payload"] += length
                pos += length
            assert pos == len(frame)
            frames += 1
            total += n
    assert overhead + sum(v["payload"] for v in modes.values()) == path.stat().st_size
    return dict(rows=total, frames=frames, keyframes=keyframes, headers=overhead, exceptions=exceptions, modes=modes)


def verify_decode(binary, arc, raw, dest):
    base.execute([binary, "decode", arc, dest])
    base.same(raw, dest)
    result = {"raw_sha256": base.sha(raw), "archive_sha256": base.sha(arc), "restored_sha256": base.sha(dest)}
    dest.unlink()
    return result


def check():
    build = json.loads((RESULTS / "build.json").read_text())
    assert set(build["core_object_undefined_symbols"]) <= {"memcpy", "memset", "memcmp"}
    data = {"tests": {}, "legacy": {}, "portable": {}, "sources": {n: base.sha(ROOT / n) for n in FILES}}
    for n, spec in build["binaries"].items():
        assert base.sha(BUILD / n) == spec["sha256"]
        if n.startswith("test-"):
            data["tests"][n] = base.execute([BUILD / n])["stdout"].strip()
    assert len(data["tests"]) == 3
    with tempfile.TemporaryDirectory(dir=BUILD) as directory:
        temp = Path(directory)
        mixed = V1 / "examples" / "mixed.raw"
        for tag, arc in [("v1", V1 / "examples" / "mixed.tpk"), ("v2", V2 / "examples" / "mixed-v2.tpk")]:
            data["legacy"][tag] = verify_decode(BIN["v4"], arc, mixed, temp / "legacy.raw")
        # Feed both float widths, including non-finites, signed zero and a subnormal, through mode 7.
        edges = temp / "edges.raw"
        with edges.open("wb") as out:
            for i in range(1024):
                j = i % 256
                if j == 3:
                    out.write(struct.pack("<IQ", 0x7fa12345, 0x7ff81234deadbeef))
                elif j == 17:
                    out.write(struct.pack("<IQ", 0x80000000, 0x8000000000000000))
                elif j == 129:
                    out.write(struct.pack("<IQ", 1, 0x7ff0000000000000))
                else:
                    out.write(struct.pack("<fd", (j - 31) / 1000, (65 - j) / 100000))
        for name, raw, schema in [("training", V1 / "data" / "training" / "training.raw", base.SCHEMA),
                                  ("edges", edges, "fd")]:
            arc = temp / (name + ".tpk")
            base.execute(command("v4", "encode", raw, arc, schema))
            result = verify_decode(BIN["v4"], arc, raw, temp / "decoded.raw")
            for variant in ("telepack-x64.exe", "telepack-portable-crc.exe"):
                other = temp / (name + variant + ".tpk")
                base.execute([BUILD / variant, "encode", schema, raw, other, PROTO["rows"]])
                base.same(arc, other)
                assert verify_decode(BUILD / variant, arc, raw, temp / "decoded.raw") == result
            data["portable"][name] = {**result, "layout": inspect(arc, "v4")}
        assert data["portable"]["edges"]["layout"]["exceptions"] == 24
        assert data["portable"]["edges"]["layout"]["modes"]["7"]["blocks"] == 8
    base.save(RESULTS / "checks.json", data)
    event("checks-passed")
    print(data["tests"], data["portable"]["edges"])


def validate(info):
    for name, digest in info["files"].items():
        assert base.sha(ROOT / name) == digest, name
    for name, digest in info["binaries"].items():
        assert base.sha(BIN[name]) == digest, name
    for name, spec in info["inputs"].items():
        assert source(name).stat().st_size == spec["bytes"] and base.sha(source(name)) == spec["sha256"], name
    assert base.sha(V1 / "benchmark.py") == info["meter"]
    for file, digest in info["evidence"].items():
        assert base.sha(RESULTS / file) == digest


def freeze():
    ref = json.loads((V3 / "results" / "freeze.json").read_text())
    inputs = ref["inputs"].copy()
    metadata = json.loads((RESULTS / "mhealth.input.json").read_text())
    assert metadata["sha256"] == PROTO["mhealth_sha256"] and metadata["schema"] == "d" * 23 + "i"
    inputs["mhealth"] = {k: metadata[k] for k in ("sha256", "bytes", "schema")}
    assert set(inputs) == set(PROTO["traces"])
    assert not list(ARCH.glob("*"))
    assert platform.machine().lower() in ("arm64", "aarch64") and all(base.machine(p) == 0xaa64 for p in BIN.values())
    checks = json.loads((RESULTS / "checks.json").read_text())
    build = json.loads((RESULTS / "build.json").read_text())
    binaries = {k: base.sha(p) for k, p in BIN.items()}
    assert binaries["v4"] == build["binaries"]["telepack.exe"]["sha256"]
    for k in ("v3", "lz4", "zstd"):
        assert binaries[k] == ref["binaries"][k]
    state = json.loads(base.execute([BIN["v4"], "info"])["stdout"])
    assert max(state["encoder_bytes"], state["decoder_bytes"]) < 65536
    schedule = [[n, c, r] for n in PROTO["traces"] for c in PROTO["codecs"] for r in range(PROTO["repeats"])]
    random.Random(PROTO["seed"]).shuffle(schedule)
    info = dict(utc=base.utc(), files=checks["sources"], inputs=inputs, schedule=schedule, binaries=binaries,
                state=state, platform=platform.platform(), meter=base.sha(V1 / "benchmark.py"),
                reference=base.sha(V3 / "results" / "freeze.json"), versions=ref["baseline_versions"],
                evidence={n: base.sha(RESULTS / n) for n in ("checks.json", "build.json", "mhealth.input.json")})
    validate(info)
    base.save(RESULTS / "freeze.json", info)
    digest = base.sha(RESULTS / "freeze.json")
    event("freeze", sha256=digest)
    print(digest, state, len(schedule))


def run():
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    ARCH.mkdir(exist_ok=True)
    trials = RESULTS / "trials"
    trials.mkdir(exist_ok=True)
    hashes = {}
    for i, (name, codec, rep) in enumerate(info["schedule"]):
        stem = f"{name}-{codec}-{rep}"
        record = trials / f"{i:02d}-{stem}.json"
        raw, arc, restored = source(name), ARCH / (stem + EXT[codec]), ARCH / (stem + ".restored")
        spec = info["inputs"][name]
        if record.exists():
            trial = json.loads(record.read_text())
            assert base.sha(arc) == trial["archive_sha256"]
        else:
            if arc.exists() or restored.exists():
                raise RuntimeError("Unconfirmed trial: " + stem)
            trial = dict(trace=name, codec=codec, repeat=rep, archive=arc.name, raw_bytes=spec["bytes"],
                         raw_sha256=spec["sha256"])
            for op, src, dst in [("encode", raw, arc), ("decode", arc, restored)]:
                cmd = command(codec, op, src, dst, spec["schema"])
                result = base.measure(cmd, PROTO["cpu"])
                result["command"] = [Path(a).name for a in cmd]
                trial[op] = result
            base.same(raw, restored)
            trial.update(utc=base.utc(), archive_bytes=arc.stat().st_size, archive_sha256=base.sha(arc),
                         restored_sha256=base.sha(restored), layout=inspect(arc, codec))
            assert trial["restored_sha256"] == spec["sha256"]
            restored.unlink()
            if codec == "v3":
                trial["decoded_by_v4"] = verify_decode(BIN["v4"], arc, raw, restored)
            base.save(record, trial)
            event("trial", index=i, name=stem, size=trial["archive_bytes"])
            print(f"{i+1}/{len(info['schedule'])} {stem} {trial['archive_bytes']}", flush=True)
        assert hashes.setdefault((name, codec), trial["archive_sha256"]) == trial["archive_sha256"]
    validate(info)
    event("complete", trials=len(info["schedule"]))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Do not disable assertions.")
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["check", "freeze", "run"])
    stage = parser.parse_args().stage
    {"check": check, "freeze": freeze, "run": run}[stage]()
