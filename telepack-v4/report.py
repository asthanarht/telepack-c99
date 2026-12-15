"""Audit the frozen schedule, archive hashes and complete sizes before reducing medians."""
import csv
import json
from statistics import median

from experiment import ARCH, PROTO, RESULTS, V3, base, inspect, validate

NAMES = {"imu-high-noise": "Noisy IMU", "gps-odometry": "GPS/odometry", "battery-thermal": "Battery/thermal",
         "bursty-counters": "Bursty counters", "hapt-imu": "UCI HAPT", "mhealth": "UCI MHEALTH"}
LABELS = {"v3": "v3 r1", "v4": "v4", "lz4": "LZ4 -1", "zstd": "Zstd -19"}


def write_csv(name, rows):
    with (RESULTS / name).open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def reduce(info, verified):
    records = {}
    with (V3 / "results" / "scoreboard.csv").open(newline="") as f:
        reference = {(r["trace"], r["codec"]): r["archive_sha256"] for r in csv.DictReader(f)}
    files = sorted((RESULTS / "trials").glob("*.json"))
    assert len(files) == len(info["schedule"]) == len(NAMES) * len(LABELS) * PROTO["repeats"]
    for path, expected in zip(files, info["schedule"], strict=True):
        t = json.loads(path.read_text())
        name, codec, rep = expected
        assert [t["trace"], t["codec"], t["repeat"]] == expected
        spec = info["inputs"][name]
        assert spec["bytes"] == t["raw_bytes"]
        assert spec["sha256"] == t["raw_sha256"] == t["restored_sha256"]
        arc = ARCH / t["archive"]
        assert arc.stat().st_size == t["archive_bytes"] and base.sha(arc) == t["archive_sha256"]
        if (name, codec) in reference:
            assert t["archive_sha256"] == reference[name, codec]
        if rep == 0:
            assert inspect(arc, codec) == t["layout"]
        if codec == "v3":
            assert t["decoded_by_v4"]["restored_sha256"] == spec["sha256"]
        if codec == "v4":
            audit = verified[name]["audit"]
            layout = t["layout"]
            assert audit["keyframes"] == layout["keyframes"]
            assert audit["hits"] + audit["misses"] == layout["modes"].get("8", {}).get("values", 0)
            assert audit["decimal_values"] == layout["modes"].get("7", {}).get("values", 0)
            assert audit["raw_exceptions"] == layout["exceptions"]
            for variant in verified[name]["portable"].values():
                assert variant["archive_sha256"] == t["archive_sha256"]
                assert variant["restored_sha256"] == spec["sha256"]
        records.setdefault((name, codec), []).append(t)
    rows = {}
    for name in PROTO["traces"]:
        for codec in PROTO["codecs"]:
            group = records[name, codec]
            assert sorted(r["repeat"] for r in group) == list(range(PROTO["repeats"]))
            assert len({r["archive_sha256"] for r in group}) == 1
            first = group[0]
            r = {k: first[k] for k in ("trace", "codec", "raw_bytes", "archive_bytes")}
            r["ratio"] = r["raw_bytes"] / r["archive_bytes"]
            for op in ("encode", "decode"):
                assert all(t[op]["returncode"] == 0 and t[op]["seconds"] > 0 and t[op]["peak_bytes"] > 0 for t in group)
                times = [t[op]["seconds"] for t in group]
                for key, fn in (("", median), ("_min", max), ("_max", min)):
                    r[op + key + "_MB_s"] = r["raw_bytes"] / 1e6 / fn(times)
                r[op + "_peak_KiB"] = max(t[op]["peak_bytes"] for t in group) / 1024
            r.update({k: first[k] for k in ("raw_sha256", "archive_sha256", "restored_sha256")})
            rows[name, codec] = r
    write_csv("scoreboard.csv", list(rows.values()))
    return rows


def main():
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    verified = json.loads((RESULTS / "verified.json").read_text())
    rows = reduce(info, verified)
    summary = []
    for name in PROTO["traces"]:
        v = rows[name, "v4"]
        r = dict(trace=name, raw_bytes=v["raw_bytes"], v4_bytes=v["archive_bytes"],
                 encode_MB_s=v["encode_MB_s"], decode_MB_s=v["decode_MB_s"],
                 encode_400=v["encode_MB_s"] >= 400, speedup_vs_v3=v["encode_MB_s"]/rows[name,"v3"]["encode_MB_s"])
        for other in ("v3", "lz4", "zstd"):
            size = rows[name, other]["archive_bytes"]
            r["vs_" + other + "_pct"] = (v["archive_bytes"] / size - 1) * 100
        summary.append(r)
    write_csv("summary.csv", summary)
    count = sum(r["encode_400"] for r in summary)
    sizes = info["state"]
    hapt = verified["hapt-imu"]["audit"]
    health = verified["mhealth"]["audit"]
    misses = [f"{NAMES[r['trace']]} ({r['encode_MB_s']:.1f} MB/s)" for r in summary if not r["encode_400"]]
    lines = ["# Telepack v4: six-trace regression results", "",
             f"**{count}/6 traces reached 400 MB/s encode.** The v3 baseline is the corrected last-16-sample "
             "implementation (TPK3 revision 1), not the earlier distinct-value FIFO.", "",
             "All inputs have been seen. MHEALTH was evaluated in the earlier draft and motivated this design. "
             "Neither UCI result estimates performance on an unseen sensor population.", "",
             "The end-to-end encode target was missed on " + " and ".join(misses) + "." if misses else
             "Every trace met the end-to-end encode target.", "",
             "## Archive changes and encode speed", "",
             "Negative changes mean **smaller** than the named comparator. Rates use uncompressed decimal MB/s.", "",
             "| Trace | v4 bytes | vs v3 | vs LZ4 | vs Zstd | Encode | Decode | Encode vs v3 | 400+ encode |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---|"]
    for s in summary:
        lines.append(f"| {NAMES[s['trace']]} | {s['v4_bytes']:,} | {s['vs_v3_pct']:+.2f}% | {s['vs_lz4_pct']:+.2f}% | "
                     f"{s['vs_zstd_pct']:+.2f}% | {s['encode_MB_s']:.1f} | {s['decode_MB_s']:.1f} | "
                     f"{s['speedup_vs_v3']:.2f}x | {'Yes' if s['encode_400'] else 'No'} |")
    lines += ["", "## Complete archives and end-to-end timings", "",
              "Median of three sequential, shuffled, fresh native Windows ARM64 processes per direction, pinned "
              "to logical CPU 0 after launch. Timing includes startup, I/O, row conversion, checksums and exit; "
              "verification is excluded. Raw/packed is the compression factor. Peaks are maximum process working sets, "
              "not embedded state. Shared host; no frequency lock or cache flush. Min/max rates and hashes are in scoreboard.csv.", "",
              "| Trace | Codec | Raw bytes | Archive bytes | Raw/packed | Enc MB/s | Dec MB/s | Enc KiB | Dec KiB |",
              "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for (n, c), r in rows.items():
        lines.append(f"| {NAMES[n]} | {LABELS[c]} | {r['raw_bytes']:,} | {r['archive_bytes']:,} | {r['ratio']:.3f} | "
                     f"{r['encode_MB_s']:.1f} | {r['decode_MB_s']:.1f} | {r['encode_peak_KiB']:,.0f} | {r['decode_peak_KiB']:,.0f} |")
    lines += ["", "## What was actually encoded", "",
              "Decimal counts include exceptions. Hash hits count only values encoded in mode 8. Prior-frame hits "
              "use a slot last populated before this frame, not potential matches in an unbounded dictionary.", "",
              "| Trace | Keyframes | Decimal values | Exceptions | Hash hits | Prior-frame hits | Hash misses |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for n, meta in verified.items():
        a = meta["audit"]
        lines.append(f"| {NAMES[n]} | {a['keyframes']:,} | {a['decimal_values']:,} | {a['raw_exceptions']:,} | "
                     f"{a['hits']:,} | {a['hits_from_earlier_frames']:,} | {a['misses']:,} |")
    historical = sum(len(meta["historical"]) for meta in verified.values())
    lines += ["", "The two UCI workloads exercise different mechanisms. MHEALTH used decimal blocks for "
              f"{health['decimal_values']:,} sensor fields; {health['raw_exceptions']:,} of those were literal exceptions. "
              f"HAPT used decimal blocks for {hapt['decimal_values']:,} fields. Its hash mode obtained "
              f"{hapt['hits_from_earlier_frames']:,} hits on prior-frame samples but still had to emit "
              f"{hapt['misses']:,} XOR misses. The table is bounded; a collision evicts the earlier bit pattern. "
              "The counts are observed coding choices, not isolated causal estimates of savings.", "",
              "## Integrity and limits", "",
              f"- {len(info['schedule'])} trials passed byte comparison and SHA-256. Full on-disk sizes include all metadata, "
              "key markers, exception payloads, CRC and EOS. All repeat hashes agreed. The separate Python audit checked "
              "every hash tag and exception against the source bit patterns, and all TPK lengths and frame CRCs.",
              f"- v4 decoded v1/v2 samples, every measured v3 archive and {historical} additional retained legacy archives. "
              "ARM64 hardware CRC, software CRC and x64 output agreed on all six traces.",
              f"- State: encoder {sizes['encoder_bytes']:,} B, decoder {sizes['decoder_bytes']:,} B, both including the "
              f"16,384-byte table. Separate caller frame capacity {sizes['max_frame_bytes']:,} B. No heap calls in the core. "
              "Decoder seeks start on a keyframe and require at most 16 frames including the target.",
              "- Quantized binary values need not be short decimals. Values that fail exact reconstruction are stored as "
              "raw exceptions or in a nondecimal mode. One hash slot cannot keep colliding values, and all slots reset at keyframes.",
              "- UCI HAPT: Reyes-Ortiz et al., DOI 10.24432/C54G7M, all 61 six-axis recordings. UCI MHEALTH: Banos et al., "
              "DOI 10.24432/C5TW22, all 10 subjects, 23 binary64 values and one int64 label. Both CC BY 4.0. "
              "Identity refers to the packed binary input, not spelling or whitespace in the original decimal logs.",
              "- ALP-inspired decimal mode: Afroozeh, Kuffo and Boncz, SIGMOD 2024, DOI 10.1145/3626717. Not ALP wire compatible.",
              f"- Freeze SHA-256: `{base.sha(RESULTS / 'freeze.json')}`.", ""]
    (RESULTS / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:19]))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required.")
    main()
