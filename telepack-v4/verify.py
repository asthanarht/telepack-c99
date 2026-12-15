"""Post-run portability checks and an independent reference for TPK4 cache decisions."""
import argparse
from collections import Counter
import json
from pathlib import Path
import struct
import tempfile

from experiment import ARCH, BIN, BUILD, PROTO, RESULTS, ROOT, V1, V2, base, event, source, validate, verify_decode


def audit(name, spec):
    row = struct.Struct("<" + spec["schema"].translate(str.maketrans("Tifdb", "QQIQB")))
    channels = len(spec["schema"])
    bits = min(8, (2048 // channels).bit_length() - 1)
    epochs = hits = cross = misses = decimal = exceptions = 0
    powers = Counter()
    with source(name).open("rb") as raw, (ARCH / (name + "-v4-0.tpk")).open("rb") as arc:
        while True:
            h = arc.read(40 + channels)
            if h[5]:
                break
            index = int.from_bytes(h[16:24], "little")
            if index % 16 == 0:
                epochs += 1
                tables = [{0: (0, None)} for _ in range(channels)]
            count = int.from_bytes(h[8:10], "little")
            values = zip(*row.iter_unpack(raw.read(count * row.size)), strict=True)
            for c, samples in enumerate(values):
                mode, length = struct.unpack("<BH", arc.read(3))
                payload = arc.read(length)
                if h[40+c] not in (3, 4):
                    continue
                word = 32 if h[40+c] == 4 else 64
                if mode == 7:
                    decimal += count
                    powers[payload[0]] += 1
                    exceptions += payload[1]
                    width = word // 8
                    last = -1
                    for j in range(payload[1]):
                        p = 2 + j * (width + 1)
                        i = payload[p]
                        assert last < i < count
                        assert int.from_bytes(payload[p+1:p+1+width], "little") == samples[i]
                        last = i
                table = tables[c]
                previous = pos = 0
                if mode == 8:
                    stream = int.from_bytes(payload, "little")
                for value in samples:
                    slot = ((value * 0x9e3779b97f4a7c15) & ((1 << 64) - 1)) >> (64 - bits)
                    if mode == 8:
                        entry = table.get(slot)
                        if entry and entry[0] == value:
                            hits += 1
                            cross += entry[1] is not None and entry[1] < index
                            width = bits + 1
                            expected = slot << 1
                        else:
                            misses += 1
                            x = value ^ previous
                            low = x & ((1 << (word - 1)) - 1)
                            levels = (0, 8, 12, 16, 18, 20, 22, 24)
                            code = max(i for i, lead in enumerate(levels) if low.bit_length() + lead < word)
                            width = 5 + word - 1 - levels[code]
                            expected = 1 | (code << 1) | ((x >> (word - 1)) << 4) | (low << 5)
                        assert (stream >> pos) & ((1 << width) - 1) == expected, (name, index, c, pos)
                        pos += width
                        previous = value
                    table[slot] = value, index
                if mode == 8:
                    assert (pos + 7) // 8 == length and not stream >> pos
        assert not raw.read(1) and not arc.read(1)
    return dict(keyframes=epochs, hits=hits, hits_from_earlier_frames=cross, misses=misses,
                decimal_values=decimal, raw_exceptions=exceptions, decimal_blocks_by_power=powers)


def main(historical):
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    assert len(list((RESULTS / "trials").glob("*.json"))) == len(info["schedule"])
    build = json.loads((RESULTS / "build.json").read_text())
    results = {}
    with tempfile.TemporaryDirectory(dir=BUILD) as directory:
        temp = Path(directory)
        for name, spec in info["inputs"].items():
            raw, arc = source(name), ARCH / (name + "-v4-0.tpk")
            entry = results[name] = {"audit": audit(name, spec), "portable": {}, "historical": {}}
            for exe in ("telepack-x64.exe", "telepack-portable-crc.exe"):
                binary = BUILD / exe
                assert base.sha(binary) == build["binaries"][exe]["sha256"]
                other = temp / "other.tpk"
                base.execute([binary, "encode", spec["schema"], raw, other, PROTO["rows"]])
                base.same(arc, other)
                entry["portable"][exe] = verify_decode(binary, arc, raw, temp / "check.raw")
                other.unlink()
            if historical:
                old = {"v3-draft": ROOT.parent / "telepack-v3-draft" / "archives" / (name + "-v3-0.tpk")}
                if name != "mhealth":
                    old["v2"] = V2 / "archives" / (name + "-v2-0.tpk")
                    if name != "hapt-imu":
                        old["v1"] = V1 / "archives" / (name + "-telepack-0.tpk")
                for tag, path in old.items():
                    entry["historical"][tag] = verify_decode(BIN["v4"], path, raw, temp / "legacy.raw")
            print(name, entry["audit"], list(entry["historical"]), flush=True)
    validate(info)
    base.save(RESULTS / "verified.json", results)
    event("verified", historical=historical)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Do not disable assertions.")
    parser = argparse.ArgumentParser()
    parser.add_argument("--historical", action="store_true", help="Also decode retained v1/v2 and draft v3 corpora")
    main(parser.parse_args().historical)
