"""Post-measurement accounting only; never changes the frozen codec or trials."""
import json
import pathlib
import struct
import zlib

ROOT = pathlib.Path(__file__).resolve().parent
RESULTS = ROOT / "results"
NAMES = {1: "U64_TS", 2: "I64", 3: "F64", 4: "F32", 5: "BOOL_PACK"}
WIDTHS = {1: 8, 2: 8, 3: 8, 4: 4, 5: 1}


def account(path):
    result = {"frame_headers": 0, "column_headers": 0, "data_frames": 0, "rows": 0,
              "columns": {name: {"raw_bytes": 0, "payload_bytes": 0, "raw_records": 0,
                                 "predictive_records": 0} for name in NAMES.values()}}
    with path.open("rb") as f:
        ended = False
        while not ended:
            prefix = f.read(40)
            assert len(prefix) == 40 and prefix[:4] == b"TPK1"
            payload = struct.unpack_from("<I", prefix, 12)[0]
            channels, head = prefix[6], prefix[7]
            body = f.read(head - 40 + payload)
            assert len(body) == head - 40 + payload
            data = prefix + body
            assert zlib.crc32(data[:32] + data[36:]) == struct.unpack_from("<I", prefix, 32)[0]
            result["frame_headers"] += head
            rows = struct.unpack_from("<H", prefix, 8)[0]
            ended = bool(prefix[5])
            if ended:
                assert rows == 0 and payload == 0
                assert struct.unpack_from("<Q", prefix, 16)[0] == result["data_frames"]
                assert struct.unpack_from("<Q", prefix, 24)[0] == result["rows"]
                break
            result["data_frames"] += 1
            result["rows"] += rows
            result["column_headers"] += 3 * channels
            pos = head
            for kind in data[40:head]:
                mode, length = struct.unpack_from("<BH", data, pos)
                assert mode in (0, 1)
                item = result["columns"][NAMES[kind]]
                item["raw_bytes"] += rows * WIDTHS[kind]
                item["payload_bytes"] += length
                item["predictive_records" if mode else "raw_records"] += 1
                pos += 3 + length
            assert pos == len(data)
        assert not f.read(1)
    result["archive_bytes"] = path.stat().st_size
    result["total_overhead"] = result["frame_headers"] + result["column_headers"]
    assert result["total_overhead"] + sum(c["payload_bytes"] for c in result["columns"].values()) == result["archive_bytes"]
    return result


def timestamp_buckets(path, target):
    counts = {str(width): 0 for width in (0, 7, 9, 12, 32, 64)}
    with path.open("rb") as f:
        while block := f.read(61 * target):
            previous = previous_delta = 0
            for index in range(len(block) // 61):
                timestamp = struct.unpack_from("<Q", block, 61 * index)[0]
                delta = timestamp - previous
                if index >= 2:
                    residual = (delta - previous_delta) & ((1 << 64) - 1)
                    z = ((residual << 1) ^ (-(residual >> 63))) & ((1 << 64) - 1)
                    width = next((w for w in (0, 7, 9, 12, 32, 64) if z < (1 << w)), None)
                    assert width is not None
                    counts[str(width)] += 1
                previous, previous_delta = timestamp, delta
    return counts


def main():
    rows = json.loads((RESULTS / "scoreboard.json").read_text())
    frozen = json.loads((RESULTS / "freeze.json").read_text())
    training = json.loads((RESULTS / "training.json").read_text())
    accounting = {r["trace"]: account(ROOT / "archives" / f'{r["trace"]}-telepack-0.tpk')
                  for r in rows if r["codec"] == "telepack"}
    buckets = timestamp_buckets(ROOT / "data" / "heldout" / "bursty-counters.raw",
                                frozen["selected_target"])
    (RESULTS / "bursty-timestamp-buckets.json").write_text(json.dumps(buckets, indent=2) + "\n")
    (RESULTS / "column-accounting.json").write_text(json.dumps(accounting, indent=2) + "\n")
    names = sorted(accounting)
    by = {(r["trace"], r["codec"]): r for r in rows}
    lines = [
        "# telepack-c99: frozen Phase 2 measurements", "",
        "Four held-out synthetic traces, each 1,000,000 rows / **61,000,000 raw bytes**.",
        "Raw is the packed 61-byte representation, not padded ABI structs.",
        "No real-robot trace or real-world generalization claim is made.", "",
        "## Complete on-disk scoreboard", "",
        "All archive bytes include format headers and checksums. MB/s uses decimal",
        "uncompressed bytes divided by complete-process wall time, median of three.",
        "RAM is maximum lifetime native-process working set, in KiB; encode and",
        "decode are measured separately. Raw has no codec encode/decode timing.", "",
        "| Trace | Codec | Archive bytes | Raw/archive | Encode MB/s | Decode MB/s | Encode peak KiB | Decode peak KiB |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name in names:
        for codec in ["telepack", "lz4", "zstd"]:
            r = by[name, codec]
            lines.append(f'| {name} | {codec} | {r["archive_bytes"]:,} | {r["ratio_raw_over_archive"]:.3f} | '
                         f'{r["encode_MB_s"]:.2f} | {r["decode_MB_s"]:.2f} | '
                         f'{r["encode_peak_KiB"]:,.0f} | {r["decode_peak_KiB"]:,.0f} |')
    lines += ["", "## Falsification verdict", "",
              "Positive size savings means telepack is smaller; negative means it is larger.", "",
              "| Trace | Savings vs Zstd-19 | Savings vs LZ4 | >=30% smaller than Zstd? | Faster than both, both directions? | >=300 MB/s both? | >=500 MB/s both? |",
              "|---|---:|---:|---|---|---|---|"]
    decisions = []
    for name in names:
        tp, lz, zs = (by[name, c] for c in ("telepack", "lz4", "zstd"))
        saving = 100 * (1 - tp["archive_bytes"] / zs["archive_bytes"])
        saving_lz = 100 * (1 - tp["archive_bytes"] / lz["archive_bytes"])
        faster = all(tp[d] > max(lz[d], zs[d]) for d in ("encode_MB_s", "decode_MB_s"))
        speed = min(tp["encode_MB_s"], tp["decode_MB_s"])
        decisions.append({"trace": name, "savings_vs_zstd_percent": saving,
                          "savings_vs_lz4_percent": saving_lz, "size_target": saving >= 30,
                          "faster_than_both": faster, "speed_300": speed >= 300, "speed_500": speed >= 500})
        yes = lambda flag: "PASS" if flag else "FAIL"
        lines.append(f"| {name} | {saving:.2f}% | {saving_lz:.2f}% | {yes(saving >= 30)} | "
                     f"{yes(faster)} | {yes(speed >= 300)} | {yes(speed >= 500)} |")
    totals = {codec: sum(r["archive_bytes"] for r in rows if r["codec"] == codec)
              for codec in ("telepack", "lz4", "zstd")}
    aggregate = 100 * (1 - totals["telepack"] / totals["zstd"])
    lines += ["", f'Total raw: **244,000,000 B**. One archive per trace totals: telepack '
              f'**{totals["telepack"]:,} B**, LZ4 **{totals["lz4"]:,} B**, Zstd-19 '
              f'**{totals["zstd"]:,} B**. Aggregate savings vs Zstd: **{aggregate:.2f}%**.', "",
              "The size and speed objectives are judged separately. A smaller output",
              "does not establish the requested high-throughput objective.", "",
              "## Exact wire overhead and per-type accounting", "",
              "Each million-row trace has 3,907 data frames and one end frame.",
              "Repeated 52-byte schema headers consume 203,216 B; column record",
              "headers consume 140,652 B; total structural overhead is **343,868 B**.",
              "CRC fields are already included in those headers, not added again.", "",
              "| Trace | Timestamp payload B | Integer payload B | F64 payload B | F32 payload B | Boolean payload B | Header bytes |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for name, a in sorted(accounting.items()):
        assert a["data_frames"] == 3907 and a["rows"] == 1000000 and a["total_overhead"] == 343868
        counts = " | ".join(f'{a["columns"][kind]["payload_bytes"]:,}' for kind in
                            ["U64_TS", "I64", "F64", "F32", "BOOL_PACK"])
        lines.append(f'| {name} | {counts} | {a["total_overhead"]:,} |')
    residuals = sum(buckets.values())
    lines += ["", "The bursty trace is the size failure: telepack is **17.82% larger",
              "than Zstd-19**. Its irregular timestamps alone occupy **4,488,195 B**.",
              f'Of {residuals:,} within-frame DoD residuals, **{buckets["32"]:,} '
              f'({100 * buckets["32"] / residuals:.2f}%)** select the 32-bit bucket.',
              "That bucket costs 37 bits including its prefix; the specified bucket",
              "set has no 16/17-bit option. This is a directly measured inefficiency",
              "for irregular sampling, not evidence that the I64 counter channel",
              "itself dominates. No new bucket was added after the freeze.", "",
              "Constant floats still cost a control bit per sample, Boolean channels",
              "always cost one bit per sample, and each frame resets XOR windows.",
              "Random mantissas and changing exponents limit the XOR window gain.",
              "Raw escapes prevent payload inflation but cannot remove information",
              "from uncorrelated measurements. Zstd can instead exploit long runs",
              "and cross-field byte repetition across much larger histories.",
              "These are mechanisms and accounting observations, not a profiling-based",
              "attribution of CPU time. No hot-loop bottleneck was experimentally isolated.", "",
              "## Training, integrity, resources", "",
              f'Frozen batch target: **{frozen["selected_target"]}**. Training archives:',
              *[f'- {t["target"]} rows: {t["bytes"]:,} B.' for t in training["trials"]], "",
              "All 36 measured encode/decode trials passed full byte comparison and",
              "SHA256 equality. Each trace/codec produced identical archive hashes",
              "across its three repetitions. Restored temporary files were removed",
              "only after verification; raw inputs and all 36 archives remain locally.",
              "Test fixtures include IEEE signed zero, subnormals, infinities,",
              "signaling/quiet NaN payloads, malformed windows/buckets, CRC errors,",
              "truncation, frame reordering, missing end markers and output protection.",
              "Native ARM64, x64, and ARM64 UBSan test binaries each passed",
              "399,314 checks. The 610,000-byte cross-architecture fixture produced",
              "identical 198,724-byte archives.", "",
              "Encoder and decoder each occupy **37,472 B**, below 64 KiB, with",
              "no allocation imports in the freestanding core object. Caller frame",
              "storage can require another **33,064 B**. The sample CLI reserves",
              "**197,416 B** of additional static I/O/row storage. These are not",
              "substitutes for the measured process peaks in the scoreboard.", "",
              "## Measurement limits", "",
              f'Host: Windows ARM64; Snapdragon X1E80100. All timed executables are',
              f'native ARM64, single-thread, pinned after spawn to logical CPU **{frozen["cpu"]}**.',
              "LZ4 v1.11.1 default level 1; Zstd v1.5.7 level 19; native Zig/Clang",
              "builds with -O3. Exact commands, versions and hashes are retained.",
              "No CPU-frequency lock, cold-cache control, exclusive machine access,",
              "or statistical significance claim is made. Three runs quantify local",
              "variability, not the population of robotics workloads.",
              "The prospective protocol and SHA256 freeze are local records, not an",
              "independently registered study. Generator code/regimes were specified",
              "before training and held-out generation; none were tuned on held-out",
              "results. No post-freeze codec/model optimization was performed.", "",
              "This meets the prototype/integrity/memory implementation goals.",
              "Any failed performance target remains failed; no baseline wrapper",
              "or hidden alternative codec was introduced to improve the scoreboard.", ""]
    (RESULTS / "verdict.json").write_text(json.dumps({"per_trace": decisions, "total_bytes": totals,
                                                    "aggregate_savings_vs_zstd_percent": aggregate}, indent=2) + "\n")
    (RESULTS / "REPORT.md").write_text("\n".join(lines))
    print(json.dumps({"total_bytes": totals, "aggregate_savings_vs_zstd_percent": aggregate,
                      "decisions": decisions}, indent=2))


if __name__ == "__main__":
    main()
