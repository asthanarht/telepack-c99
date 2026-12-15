"""Reduce immutable v3 trial logs; verify hashes, account bytes, and write the scoreboard and report."""
import csv
import json
import struct
from statistics import median

from experiment import ROOT, V2, RESULTS, PROTO, base, validate, inspect_archive, source

LABELS = {"v2": "Telepack v2", "v3": "Telepack v3", "lz4": "LZ4 -1", "zstd": "Zstd -19"}
NAMES = {"imu-high-noise": "Noisy IMU (synthetic)", "gps-odometry": "GPS/odometry (synthetic)",
         "battery-thermal": "Battery/thermal (synthetic)", "bursty-counters": "Bursty counters (synthetic)",
         "hapt-imu": "UCI HAPT IMU (real, dev)"}
TAGS = ["hit", "slot_trailing", "reuse_lead", "new_lead"]


def write_csv(name, rows):
    with (RESULTS / name).open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def records(info):
    files = sorted((RESULTS / "trials").glob("*.json"))
    assert len(files) == len(info["schedule"]) == len(PROTO["traces"]) * len(PROTO["codecs"]) * PROTO["repeats"]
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
        if codec == "v2":
            assert t["v3_decodes_v2"]
        if r == 0:
            assert inspect_archive(archive, codec) == t["layout"]
        table.setdefault((name, codec), []).append(t)
    return table


def float_modes(layout):
    out = {"mode5_blocks": 0, "mode5_bytes": 0, "mode6_blocks": 0, "mode6_bytes": 0, "other_float_blocks": 0}
    for key, value in layout["channel:type:mode"].items():
        channel, kind, mode = map(int, key.split(":"))
        if kind not in (3, 4):
            continue
        if mode in (5, 6):
            out[f"mode{mode}_blocks"] += value["blocks"]
            out[f"mode{mode}_bytes"] += value["bytes"]
        else:
            out["other_float_blocks"] += value["blocks"]
    return out


def reduce_trials(table):
    rows = {}
    for name in PROTO["traces"]:
        for codec in PROTO["codecs"]:
            group = table[name, codec]
            assert sorted(t["repeat"] for t in group) == list(range(PROTO["repeats"]))
            first = group[0]
            assert all(t["sha256"] == first["sha256"] and t["layout"] == first["layout"] for t in group)
            raw = first["raw_bytes"]
            row = {"trace": name, "codec": codec, "raw_bytes": raw, "archive_bytes": first["bytes"],
                   "ratio": raw / first["bytes"], "bits_per_raw_byte": 8 * first["bytes"] / raw}
            for op in ("encode", "decode"):
                seconds = [t[op]["seconds"] for t in group]
                row[op + "_MB_s"] = raw / median(seconds) / 1e6
                row[op + "_min_MB_s"] = raw / max(seconds) / 1e6
                row[op + "_max_MB_s"] = raw / min(seconds) / 1e6
                row[op + "_peak_KiB"] = max(t[op]["peak_bytes"] for t in group) / 1024
                row[op + "_system_busy_pct_median"] = median(t[op]["system_busy_percent"] for t in group)
            row.update(raw_sha256=first["raw_sha256"], archive_sha256=first["sha256"],
                       byte_equal_and_sha256=True)
            rows[name, codec] = row
    write_csv("scoreboard.csv", list(rows.values()))
    return rows


def savings(a, b):
    return 100 * (1 - a / b)


def verify_window(name, schema, stats):
    """Count possible hits in raw data, without using any codec ring or tag reader."""
    record = struct.Struct("<" + schema.translate(str.maketrans("Tifdb", "QQIQB")))
    seen = [set() for _ in schema]
    hits = residuals = frame_local = total = 0
    with source(name).open("rb") as raw, (ROOT / "archives" / (name + "-v3-0.tpk")).open("rb") as arc:
        while True:
            header = arc.read(40 + len(schema))
            if header[5]:
                break
            n = int.from_bytes(header[8:10], "little")
            columns = zip(*record.iter_unpack(raw.read(n * record.size)), strict=True)
            for c, values in enumerate(columns):
                mode, size = struct.unpack("<BH", arc.read(3))
                arc.seek(size, 1)
                if mode == 6:
                    residuals += n - 1
                    hits += sum(values[i] in values[max(i - 16, 0):i] for i in range(1, n))
                if name == "hapt-imu":
                    seen[c].update(values)
                    frame_local += n - len(set(values))
                    total += n
        assert not raw.read(1) and not arc.read(1)
    tags = stats["cache_xor_tags"]
    assert hits == tags["hit"]["count"] and residuals == sum(t["count"] for t in tags.values())
    result = {"eligible_hits": hits, "residuals": residuals}
    if total:
        result.update(all_values=total, repeat_earlier=total - sum(map(len, seen)), repeat_in_frame=frame_local)
    return result


def main():
    if not __debug__:
        raise SystemExit("Use Python without -O")
    info = json.loads((RESULTS / "freeze.json").read_text())
    validate(info)
    assert info["checks_sha256"] == base.sha(RESULTS / "checks.json")
    assert info["build_sha256"] == base.sha(RESULTS / "build.json")
    table = records(info)
    rows = reduce_trials(table)
    phase3 = {(r["trace"], r["codec"]): r for r in csv.DictReader((V2 / "results" / "scoreboard.csv").open())}
    reproduced = {}
    for (name, codec), r in phase3.items():
        if codec in ("v2", "lz4", "zstd"):
            assert r["archive_sha256"] == rows[name, codec]["archive_sha256"], (name, codec)
            reproduced[f"{name}:{codec}"] = True
    post = json.loads((RESULTS / "post.json").read_text())
    modes, windows = {}, {}
    for name in PROTO["traces"]:
        layout = table[name, "v3"][0]["layout"]
        modes[name] = float_modes(layout)
        windows[name] = verify_window(name, info["inputs"][name]["schema"], post[name]["stats"])
        assert post[name]["v3_bytes"] == rows[name, "v3"]["archive_bytes"]
        assert rows[name, "v3"]["archive_bytes"] <= rows[name, "v2"]["archive_bytes"]
    (RESULTS / "diagnosis.json").write_text(json.dumps(windows, indent=2) + "\n")
    verdict = []
    for n in PROTO["traces"]:
        v = rows[n, "v3"]
        stats = post[n]["stats"]["cache_xor_tags"]
        coded = sum(stats[t]["count"] for t in TAGS)
        verdict.append({
            "trace": n, "v3_bytes": v["archive_bytes"], "v2_bytes": rows[n, "v2"]["archive_bytes"],
            **{f"savings_vs_{c}_pct": savings(v["archive_bytes"], rows[n, c]["archive_bytes"]) for c in ("v2", "lz4", "zstd")},
            "encode_MB_s": v["encode_MB_s"], "decode_MB_s": v["decode_MB_s"],
            "encode_vs_v2": v["encode_MB_s"] / rows[n, "v2"]["encode_MB_s"],
            "decode_vs_v2": v["decode_MB_s"] / rows[n, "v2"]["decode_MB_s"],
            "faster_than_lz4_and_zstd_both_ways": all(v[op + "_MB_s"] > max(rows[n, c][op + "_MB_s"] for c in ("lz4", "zstd"))
                                                      for op in ("encode", "decode")),
            "smaller_than_zstd": v["archive_bytes"] < rows[n, "zstd"]["archive_bytes"],
            **modes[n],
            "mode6_values_after_first": coded,
            **{f"{t}_pct": (100 * stats[t]["count"] / coded if coded else 0) for t in TAGS},
            "mode6_payload_bits_per_value": (sum(stats[t]["bits"] for t in TAGS) / coded if coded else 0),
            "noprobe_bytes": post[n]["noprobe_bytes"],
            "probe_cost_bytes": rows[n, "v3"]["archive_bytes"] - post[n]["noprobe_bytes"]})
    write_csv("verdict.csv", verdict)
    (RESULTS / "summary.json").write_text(json.dumps({"verdict": verdict, "reproduced_phase3_hashes": reproduced}, indent=2) + "\n")

    vd = {v["trace"]: v for v in verdict}
    h = vd["hapt-imu"]
    synth = [n for n in PROTO["traces"] if n != "hapt-imu"]
    lines = [
        "# Telepack v3 | Last 16 samples + individual XOR (TPK3 revision 1)", "",
        "## Headline", "",
        f"- **UCI HAPT (real, development data):** v3 **{h['v3_bytes']:,} B** vs v2 {h['v2_bytes']:,} B "
        f"(**{h['savings_vs_v2_pct']:+.2f}%**), but still **{-h['savings_vs_zstd_pct']:.1f}% larger than Zstd-19** "
        f"({rows['hapt-imu','zstd']['archive_bytes']:,} B) and {-h['savings_vs_lz4_pct']:.1f}% larger than LZ4 "
        f"({rows['hapt-imu','lz4']['archive_bytes']:,} B). The float fix works; it does not close the gap.",
        f"- **Synthetic traces:** v3 bytes vs v2: " + ", ".join(f"{NAMES[n].split(' (')[0]} {vd[n]['savings_vs_v2_pct']:+.3f}%" for n in synth) +
        ". Mode 6 replaces mode 5/raw only on strict savings.",
        f"- **Speed cost:** HAPT encode {h['encode_MB_s']:.1f} MB/s vs v2 {rows['hapt-imu','v2']['encode_MB_s']:.1f} "
        f"({h['encode_vs_v2']:.2f}x). A mode-6 miss evaluates all 16 XOR references after the exact-match scan.",
        "- **Revision:** the unpublished distinct-value FIFO was incorrect. Revision 1 advances on every sample, including "
        "hits. Its header rejects revision 0, whose slot references can mean different values. No draft timings reused.", "",
        "Positive savings = fewer bytes than the comparator; negative = larger.", "",
        "## Complete on-disk bytes and single-core end-to-end throughput", "",
        "Median of 3 fresh-process runs per direction, pinned to CPU 0, including process start, file I/O, "
        "row/column conversion, CRC and shutdown. Peak = max lifetime working set of the native child (KiB). "
        "`busy` = median machine-wide CPU busy % during the measurement (shared host).", "",
        "| Trace | Codec | Bytes | Ratio | Enc MB/s | Dec MB/s | Enc KiB | Dec KiB | busy enc/dec |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for (n, c), r in rows.items():
        lines.append(f"| {NAMES[n]} | {LABELS[c]} | {r['archive_bytes']:,} | {r['ratio']:.3f} | {r['encode_MB_s']:.1f} | "
                     f"{r['decode_MB_s']:.1f} | {r['encode_peak_KiB']:,.0f} | {r['decode_peak_KiB']:,.0f} | "
                     f"{r['encode_system_busy_pct_median']:.0f}% / {r['decode_system_busy_pct_median']:.0f}% |")
    lines += ["", "## V3 verdict per trace", "",
              "| Trace | vs v2 | vs LZ4 | vs Zstd-19 | Enc vs v2 | Dec vs v2 | Faster than LZ4 & Zstd both ways? |",
              "|---|---:|---:|---:|---:|---:|---|"]
    for v in verdict:
        lines.append(f"| {NAMES[v['trace']]} | {v['savings_vs_v2_pct']:+.2f}% | {v['savings_vs_lz4_pct']:+.2f}% | "
                     f"{v['savings_vs_zstd_pct']:+.2f}% | {v['encode_vs_v2']:.2f}x | {v['decode_vs_v2']:.2f}x | "
                     f"{'Yes' if v['faster_than_lz4_and_zstd_both_ways'] else 'No'} |")
    lines += ["", "## Where mode 6 is chosen and what it emits", "",
              "Float column blocks by chosen mode (v3 archives), and decoder-side tag counts from the `TP_STATS` build. "
              "Bits/value is the mean mode-6 cost per value after each block's literal first value, excluding the "
              "3-byte record header and byte padding.", "",
              "| Trace | Mode-5 blocks | Mode-6 blocks | Hit | Slot+trailing | Reuse lead | New lead | Mode-6 bits/value |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for v in verdict:
        lines.append(f"| {NAMES[v['trace']]} | {v['mode5_blocks']:,} | {v['mode6_blocks']:,} | {v['hit_pct']:.1f}% | "
                     f"{v['slot_trailing_pct']:.1f}% | {v['reuse_lead_pct']:.1f}% | {v['new_lead_pct']:.1f}% | "
                     f"{v['mode6_payload_bits_per_value']:.2f} |")
    lines += ["", "## Probe ablation (post-run, size only)", "",
              "The encoder abandons mode 6 after 32 values if it is not ahead of mode 5's first group. "
              "`TP_NO_PROBE` always finishes mode 6. Cost = v3 bytes minus no-probe bytes.", "",
              "| Trace | v3 bytes | No-probe bytes | Probe cost |", "|---|---:|---:|---:|"]
    for v in verdict:
        lines.append(f"| {NAMES[v['trace']]} | {v['v3_bytes']:,} | {v['noprobe_bytes']:,} | {v['probe_cost_bytes']:+,} B |")
    lines += ["", "## Integrity", "",
              f"All {len(info['schedule'])} trials passed full byte comparison and SHA-256 against the packed binary input. Every repeat of "
              "a codec/input produced a byte-identical archive. Every TPK frame was CRC-checked independently in Python "
              "and its bytes fully accounted. The v3 decoder restored every v2 archive. v2, LZ4 and Zstd archive hashes "
              f"reproduce Phase 3 exactly on all {len(reproduced)} shared trace/codec pairs. "
              "Native, x64 and UBSan checks passed, including tag-level hit and eviction checks. "
              "x64 and portable-CRC builds emitted byte-identical archives on IEEE specials, training and HAPT. "
              f"Encoder state {info['state']['encoder_bytes']:,} B, decoder {info['state']['decoder_bytes']:,} B (unchanged from v2; "
              "the 128-B ring is per-column stack), zero heap allocations in the core.", ""]
    w = windows["hapt-imu"]
    lines += ["## Independent repeat count", "",
              "For every mode-6 column on every trace, the number of hits from scanning the original preceding "
              "16 samples equals the decoder's tag-0 count. On HAPT this is "
              f"{w['eligible_hits']:,} hits out of {w['residuals']:,} mode-6 residuals. Across all {w['all_values']:,} "
              f"HAPT values, {w['repeat_earlier']:,} repeat a bit pattern earlier on that axis; only {w['repeat_in_frame']:,} "
              "repeat within the current frame. These counts measure opportunity, not matches selected by Zstd.", ""]
    lines += ["## Limits", "",
              "- HAPT informed the design; all five traces have been seen. This is a regression comparison, not a blind test.",
              "- Local freeze on a shared Windows ARM64 machine, not independent preregistration. No clock lock or cache flush.",
              "- One real IMU dataset cannot establish general behaviour for all sensors.", "",
              "## Data attribution", "",
              "- UCI HAPT: Reyes-Ortiz, Anguita, Oneto & Parra (2015), DOI 10.24432/C54G7M, CC BY 4.0. All 61 raw "
              "acc/gyro pairs as six binary64 fields.", ""]
    (RESULTS / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"verdict": verdict}, indent=1))


if __name__ == "__main__":
    main()
