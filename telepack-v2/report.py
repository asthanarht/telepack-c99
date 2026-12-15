"""Reduce immutable trial logs; verify all hashes and independently account for bytes."""
import csv
import json
from statistics import median

from experiment import ROOT, V1, RESULTS, PROTO, base, validate, inspect_archive

LABELS = {"v1": "Telepack v1", "v2": "Telepack v2", "lz4": "LZ4 -1", "zstd": "Zstd -19"}
NAMES = {"imu-high-noise": "Noisy IMU", "gps-odometry": "GPS/odometry",
         "battery-thermal": "Battery/thermal", "bursty-counters": "Bursty counters",
         "hapt-imu": "UCI HAPT (real)"}
TYPES = ["U64_TS", "I64", "F64", "F32", "BOOL_PACK"]


def write_csv(name, rows):
    with (RESULTS / name).open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def records(info):
    files = sorted((RESULTS / "trials").glob("*.json"))
    assert len(files) == len(info["schedule"]) == 60
    table = {}
    for path, expected in zip(files, info["schedule"], strict=True):
        t = json.loads(path.read_text())
        name, codec, r = expected
        assert [t["trace"], t["codec"], t["repeat"]] == expected
        assert t["raw_sha256"] == t["restored_sha256"] == info["inputs"][name]["sha256"]
        assert t["raw_bytes"] == info["inputs"][name]["bytes"]
        archive = ROOT / "archives" / t["archive"]
        assert archive.stat().st_size == t["bytes"] and base.sha(archive) == t["sha256"]
        for op in ("encode", "decode"):
            assert t[op]["returncode"] == 0 and t[op]["seconds"] > 0 and t[op]["peak_bytes"] > 0
        if codec == "v1":
            assert t["v2_decodes_legacy"]
        if r == 0:
            assert inspect_archive(archive, codec) == t["layout"]
        table.setdefault((name, codec), []).append(t)
    return table


def reduce_trials(table):
    rows, layouts = {}, {}
    for name in PROTO["traces"]:
        for codec in PROTO["codecs"]:
            group = table[name, codec]
            assert sorted(t["repeat"] for t in group) == list(range(PROTO["repeats"]))
            first = group[0]
            assert all(t["sha256"] == first["sha256"] and t["layout"] == first["layout"] for t in group)
            raw = first["raw_bytes"]
            row = {"trace": name, "codec": codec, "raw_bytes": raw, "archive_bytes": first["bytes"],
                   "ratio": raw / first["bytes"]}
            for op in ("encode", "decode"):
                seconds = [t[op]["seconds"] for t in group]
                row[op] = raw / median(seconds) / 1e6
                row[op + "_min_MB_s"] = raw / max(seconds) / 1e6
                row[op + "_max_MB_s"] = raw / min(seconds) / 1e6
                row[op + "_KiB"] = max(t[op]["peak_bytes"] for t in group) / 1024
            row.update(raw_sha256=first["raw_sha256"], archive_sha256=first["sha256"],
                       byte_equal_and_sha256=True)
            rows[name, codec] = row
            if codec in ("v1", "v2"):
                layout = first["layout"]
                total = {"headers": layout["headers"], **dict.fromkeys(TYPES, 0)}
                for key, value in layout["channel:type:mode"].items():
                    channel, kind, mode = map(int, key.split(":"))
                    total[TYPES[kind-1]] += value["bytes"]
                assert sum(total.values()) == first["bytes"]
                layouts[name, codec] = total
    write_csv("scoreboard.csv", [{"encode_MB_s" if k == "encode" else "decode_MB_s" if k == "decode" else k: v
                                  for k, v in row.items()} for row in rows.values()])
    write_csv("columns.csv", [{"trace": n, "codec": c, **v} for (n, c), v in layouts.items()])
    return rows, layouts


def profiles():
    result = []
    for name in ["imu-high-noise", "gps-odometry"]:
        for version in ("v1", "v2"):
            runs = json.loads((RESULTS / f"paired-{version}-{name}.json").read_text())
            assert len(runs) == PROTO["repeats"]
            row = {"trace": name, "codec": version}
            for key in ("ingest", "emit_incl_crc", "parse_incl_crc", "scatter", "crc_replay"):
                row[key] = median(run[key] * 1000 / run["frequency"] for run in runs)
            result.append(row)
    write_csv("stage-ms.csv", result)
    return result


def inspect_real(archive):
    """Count the actual 13-bit group descriptors, independently of the codec."""
    widths = [0] * 64
    group_lanes = raw_lanes = packed_bits = signs = 0
    with archive.open("rb") as f:
        while True:
            head = f.read(46)
            assert head[:5] == b"TPK2\2" and head[40:] == bytes([3]) * 6
            if head[5]:
                assert not f.read(1)
                break
            rows = int.from_bytes(head[8:10], "little")
            for _ in range(6):
                mode = f.read(1)[0]
                size = int.from_bytes(f.read(2), "little")
                payload = f.read(size)
                if mode != 5:
                    if mode == 0:
                        raw_lanes += rows
                    continue
                pos = 64
                for i in range(1, rows, 32):
                    k = min(32, rows - i)
                    off, bit = divmod(pos, 8)
                    tag = (int.from_bytes(payload[off:off+3], "little") >> bit) & 8191
                    w = (tag >> 6) & 63
                    widths[w] += 1
                    group_lanes += k
                    packed_bits += w * k
                    signs += (tag >> 12) * k
                    pos += 13 + (tag >> 12) * k + w * k
                assert (pos + 7) // 8 == size
    return {"groups_by_magnitude_width": widths, "raw_values": raw_lanes, "group_lanes": group_lanes,
            "mean_magnitude_bits_per_lane": packed_bits / group_lanes, "sign_mask_bits": signs,
            "groups_at_least_48_bits_pct": 100 * sum(widths[48:]) / sum(widths)}


def savings(a, b):
    return 100 * (1 - a / b)


def main():
    if not __debug__:
        raise SystemExit("Use Python without -O")
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    assert info["checks_sha256"] == base.sha(RESULTS / "checks.json")
    assert info["build_sha256"] == base.sha(RESULTS / "build.json")
    rows, layouts = reduce_trials(records(info))
    old = json.loads((V1 / "results" / "scoreboard.json").read_text())
    for record in old:
        key = record["trace"], "v1" if record["codec"] == "telepack" else record["codec"]
        assert record["archive_sha256"] == rows[key]["archive_sha256"], key
    stages = profiles()
    real_widths = inspect_real(ROOT / "archives" / "hapt-imu-v2-0.tpk")
    (RESULTS / "real-widths.json").write_text(json.dumps(real_widths, indent=2) + "\n")
    verdict = []
    for n in PROTO["traces"]:
        v = rows[n,"v2"]
        comparisons = {f"savings_vs_{c}_pct": savings(v["archive_bytes"], rows[n,c]["archive_bytes"])
                       for c in ("v1", "lz4", "zstd")}
        verdict.append({"trace": n, **comparisons, "encode_MB_s": v["encode"], "decode_MB_s": v["decode"],
                        "both_above_500": min(v["encode"], v["decode"]) > 500,
                        "fastest_both": all(v[op] > max(rows[n,c][op] for c in ("lz4","zstd"))
                                            for op in ("encode","decode")),
                        "encode_speedup_vs_v1": v["encode"] / rows[n,"v1"]["encode"],
                        "decode_speedup_vs_v1": v["decode"] / rows[n,"v1"]["decode"]})
    write_csv("verdict.csv", verdict)
    passed = [NAMES[v["trace"]] for v in verdict if v["both_above_500"]]
    synth = [n for n in NAMES if n != "hapt-imu"]
    totals = {c: sum(rows[n,c]["archive_bytes"] for n in synth) for c in LABELS}
    real = verdict[-1]
    lines = [
        "# Telepack v2 | Phase 3 results", "",
        f"**{len(passed)} of 5** inputs exceeded 500 MB/s in both directions "
        f"({', '.join(passed) or 'none'}). These are single-core CLI results, not bit-packer timings.", "",
        f"The four synthetic inputs total 244,000,000 bytes. V2 totals **{totals['v2']:,} B**, "
        f"versus {totals['v1']:,} B for v1, {totals['lz4']:,} B for LZ4 and {totals['zstd']:,} B for Zstd. "
        f"V2 savings vs Zstd: **{savings(totals['v2'],totals['zstd']):+.2f}%**.", "",
        f"On the independent real IMU data, v2 savings vs Zstd were **{real['savings_vs_zstd_pct']:+.2f}%**. "
        "Positive savings mean fewer bytes; negative means a larger archive. Real and synthetic results are kept separate.", "",
        "## Complete disk and single-core results", "",
        "Every synthetic input is 61,000,000 B (1,000,000 packed rows). HAPT is 53,893,056 B "
        "(1,122,772 rows). The ratio is raw/archive. Peak memory is the maximum lifetime working "
        "set of the native child process in KiB, not the core state or Python host.", "",
        "| Trace | Codec | Bytes | Ratio | Enc MB/s | Dec MB/s | Enc KiB | Dec KiB |",
        "|---|---|---:|---:|---:|---:|---:|---:|"]
    for (n,c), r in rows.items():
        lines.append(f'| {NAMES[n]} | {LABELS[c]} | {r["archive_bytes"]:,} | {r["ratio"]:.3f} | '
                     f'{r["encode"]:.2f} | {r["decode"]:.2f} | {r["encode_KiB"]:,.0f} | {r["decode_KiB"]:,.0f} |')
    lines += ["", "## V2 comparisons", "",
              "| Trace | Savings vs v1 | vs LZ4 | vs Zstd | Enc speedup vs v1 | Dec speedup vs v1 | Both >500? | Faster than LZ4 and Zstd both ways? |",
              "|---|---:|---:|---:|---:|---:|---|---|"]
    for v in verdict:
        lines.append(f'| {NAMES[v["trace"]]} | {v["savings_vs_v1_pct"]:+.2f}% | {v["savings_vs_lz4_pct"]:+.2f}% | '
                     f'{v["savings_vs_zstd_pct"]:+.2f}% | {v["encode_speedup_vs_v1"]:.2f}x | {v["decode_speedup_vs_v1"]:.2f}x | '
                     f'{"Yes" if v["both_above_500"] else "No"} | {"Yes" if v["fastest_both"] else "No"} |')
    before, after = (layouts["bursty-counters", c] for c in ("v1","v2"))
    gap = rows["bursty-counters","v1"]["archive_bytes"] - rows["bursty-counters","zstd"]["archive_bytes"]
    lines += ["", "## Bursty counters: where the bytes went", "",
              f"V1 was {gap:,} B above Zstd. Even deleting its entire I64 and Boolean payloads "
              f"({before['I64']+before['BOOL_PACK']:,} B) could not close that gap. "
              "The clock mode packs intervals relative to the frame minimum instead of paying "
              "a 37-bit prefix-plus-residual cost for most irregular changes. Savings below "
              "are exact, including any countervailing float changes.", "",
              "| Component | V1 B | V2 B | Bytes saved |", "|---|---:|---:|---:|"]
    for key in before:
        lines.append(f"| {key} | {before[key]:,} | {after[key]:,} | {before[key]-after[key]:+,} |")
    lines += ["", "## Why the real IMU result differs", "",
              f'The HAPT stream uses only six binary64 axes. In its TPK2 archive, '
              f'**{real_widths["groups_at_least_48_bits_pct"]:.2f}%** of grouped XOR windows use at least 48 '
              f'magnitude bits per lane. The weighted mean is **{real_widths["mean_magnitude_bits_per_lane"]:.2f}** '
              "before sign masks, descriptors, anchors and framing. One wide XOR sets the width "
              "for up to 32 lanes, even if most individual samples need fewer bits. "
              "The timestamp, run and Boolean modes have no opportunity to help this schema. "
              "These are measurements of the saved file, not an estimate of the sensor's entropy. "
              "There was no retry using reduced precision or a different selection of recordings."]
    lines += ["", "## Stage profiling", "",
              "Median milliseconds over three additional paired passes per 61 MB input, timed "
              "per frame with QueryPerformanceCounter. Ingest and scatter include row/column "
              "conversion. Encode frame and parse frame include CRC. CRC replay separately "
              "scans the full encoded frames (including the checksum field); it is not additive. "
              "These times exclude file I/O. No hardware branch-miss counters were collected.", "",
              "| Trace | Codec | Ingest | Encode frame | Parse frame | Scatter | CRC replay |",
              "|---|---|---:|---:|---:|---:|---:|"]
    for p in stages:
        lines.append(f'| {NAMES[p["trace"]]} | {p["codec"]} | {p["ingest"]:.2f} | {p["emit_incl_crc"]:.2f} | '
                     f'{p["parse_incl_crc"]:.2f} | {p["scatter"]:.2f} | {p["crc_replay"]:.2f} |')
    if (RESULTS / "seek.json").exists():
        seek = json.loads((RESULTS / "seek.json").read_text())
        assert seek["source_sha256"] == base.sha(ROOT / "seek_probe.c")
        lines += ["", "## Indexed random access (exploratory)", "", seek["note"], "",
                  "One deterministic random row per frame, shuffled across all frames. "
                  "The reader starts at an externally indexed offset without decoding earlier frames. "
                  "V1 uses equivalent counter seeding because it has no public seek initializer. "
                  "This measures cached-file access, not physical storage latency. Values are microseconds.", "",
                  "| Input | V1 median | V2 median | V1 p95 | V2 p95 |",
                  "|---|---:|---:|---:|---:|"]
        for n, stats in seek["summary"].items():
            a, b = stats["v1"], stats["v2"]
            lines.append(f'| {NAMES[n]} | {a["median_us"]:.2f} | {b["median_us"]:.2f} | '
                         f'{a["p95_us"]:.2f} | {b["p95_us"]:.2f} |')
    lines += ["", "## Integrity and limits", "",
              "All 60 trials passed full byte comparison and SHA-256 against their packed binary inputs. "
              "All repeats per codec/input gave byte-identical archives. Original synthetic v1 and "
              "baseline archive hashes match Phase 2. The v2 decoder also restored all v1 trial "
              "archives outside timing. Every TPK frame was independently CRC-checked with Python "
              "zlib; native comparators used content checksums. Complete files include headers and EOS.", "",
              f'Encoder **{info["state"]["encoder_bytes"]:,} B**, decoder **{info["state"]["decoder_bytes"]:,} B**. '
              "No heap allocation in the library. Caller frame storage up to 33,064 B and CLI "
              "static I/O/row buffers (197,416 B including frame) are separate. The 64 KiB limit "
              "applies to encoder state, not total application RAM.", "",
              "Fresh native Windows ARM64 processes on logical CPU 0, pinned immediately after spawn. "
              "Decimal MB/s = raw bytes / median wall time of three runs / 1,000,000. Includes "
              "startup, conversion, file I/O, checksums and shutdown, not external SHA-256 verification. "
              "No cache flush, exclusive access or clock lock. See scoreboard.csv for ranges. "
              "The four original workloads are regression cases informed by Phase 2, not new blind tests. "
              "Configuration and randomized order were frozen locally before v2 evaluation. "
              "One real corpus cannot establish generality for all sensors.", "",
              "**Real data:** Reyes-Ortiz, Anguita, Oneto & Parra (2015), "
              "[UCI HAPT](https://doi.org/10.24432/C54G7M), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). "
              "All 61 pairs of 50 Hz raw accelerometer and gyroscope logs, concatenated in experiment order. "
              "The conversion parses six decimal axes to little-endian binary64 per synchronized row. "
              "No labels, synthetic fields, interpolation, overlapping feature windows or duplicated runs. "
              "The original text formatting is not part of the binary lossless guarantee.", ""]
    (RESULTS / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"totals_synthetic": totals, "verdict": verdict, "bursty": [before, after]}, indent=2))


if __name__ == "__main__":
    main()
