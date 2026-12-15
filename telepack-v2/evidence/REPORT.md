# Telepack v2 | Phase 3 results

**2 of 5** inputs exceeded 500 MB/s in both directions (Battery/thermal, Bursty counters). These are single-core CLI results, not bit-packer timings.

The four synthetic inputs total 244,000,000 bytes. V2 totals **55,129,624 B**, versus 64,497,194 B for v1, 117,636,964 B for LZ4 and 74,674,839 B for Zstd. V2 savings vs Zstd: **+26.17%**.

On the independent real IMU data, v2 savings vs Zstd were **-261.11%**. Positive savings mean fewer bytes; negative means a larger archive. Real and synthetic results are kept separate.

## Complete disk and single-core results

Every synthetic input is 61,000,000 B (1,000,000 packed rows). HAPT is 53,893,056 B (1,122,772 rows). The ratio is raw/archive. Peak memory is the maximum lifetime working set of the native child process in KiB, not the core state or Python host.

| Trace | Codec | Bytes | Ratio | Enc MB/s | Dec MB/s | Enc KiB | Dec KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| Noisy IMU | Telepack v1 | 29,486,812 | 2.069 | 134.92 | 145.95 | 6,396 | 6,396 |
| Noisy IMU | Telepack v2 | 28,618,613 | 2.131 | 466.89 | 491.20 | 6,412 | 6,408 |
| Noisy IMU | LZ4 -1 | 47,065,674 | 1.296 | 175.07 | 229.95 | 15,480 | 37,912 |
| Noisy IMU | Zstd -19 | 33,314,301 | 1.831 | 1.48 | 124.94 | 98,568 | 16,108 |
| GPS/odometry | Telepack v1 | 18,861,414 | 3.234 | 155.67 | 152.19 | 6,392 | 6,392 |
| GPS/odometry | Telepack v2 | 16,883,445 | 3.613 | 474.16 | 467.66 | 6,408 | 6,404 |
| GPS/odometry | LZ4 -1 | 42,201,279 | 1.445 | 168.89 | 241.60 | 15,160 | 37,600 |
| GPS/odometry | Zstd -19 | 27,050,103 | 2.255 | 1.09 | 153.29 | 98,556 | 16,052 |
| Battery/thermal | Telepack v1 | 2,038,577 | 29.923 | 266.79 | 249.16 | 6,392 | 6,388 |
| Battery/thermal | Telepack v2 | 740,866 | 82.336 | 872.05 | 683.44 | 6,404 | 6,400 |
| Battery/thermal | LZ4 -1 | 6,082,441 | 10.029 | 439.55 | 302.40 | 12,724 | 26,972 |
| Battery/thermal | Zstd -19 | 2,334,522 | 26.130 | 2.01 | 443.33 | 98,356 | 15,916 |
| Bursty counters | Telepack v1 | 14,110,391 | 4.323 | 186.57 | 172.08 | 6,396 | 6,396 |
| Bursty counters | Telepack v2 | 8,886,700 | 6.864 | 637.98 | 605.04 | 6,404 | 6,400 |
| Bursty counters | LZ4 -1 | 22,287,570 | 2.737 | 237.15 | 249.14 | 13,876 | 36,256 |
| Bursty counters | Zstd -19 | 11,975,913 | 5.094 | 1.44 | 285.28 | 98,452 | 16,036 |
| UCI HAPT (real) | Telepack v1 | 43,001,886 | 1.253 | 121.24 | 140.79 | 6,400 | 6,392 |
| UCI HAPT (real) | Telepack v2 | 47,045,304 | 1.146 | 391.33 | 334.78 | 6,576 | 6,408 |
| UCI HAPT (real) | LZ4 -1 | 29,748,842 | 1.812 | 160.61 | 201.56 | 15,936 | 37,084 |
| UCI HAPT (real) | Zstd -19 | 13,028,043 | 4.137 | 1.11 | 194.31 | 98,576 | 15,980 |

## V2 comparisons

| Trace | Savings vs v1 | vs LZ4 | vs Zstd | Enc speedup vs v1 | Dec speedup vs v1 | Both >500? | Faster than LZ4 and Zstd both ways? |
|---|---:|---:|---:|---:|---:|---|---|
| Noisy IMU | +2.94% | +39.19% | +14.10% | 3.46x | 3.37x | No | Yes |
| GPS/odometry | +10.49% | +59.99% | +37.58% | 3.05x | 3.07x | No | Yes |
| Battery/thermal | +63.66% | +87.82% | +68.26% | 3.27x | 2.74x | Yes | Yes |
| Bursty counters | +37.02% | +60.13% | +25.80% | 3.42x | 3.52x | Yes | Yes |
| UCI HAPT (real) | -9.40% | -58.14% | -261.11% | 3.23x | 2.38x | No | Yes |

## Bursty counters: where the bytes went

V1 was 2,134,478 B above Zstd. Even deleting its entire I64 and Boolean payloads (413,714 B) could not close that gap. The clock mode packs intervals relative to the frame minimum instead of paying a 37-bit prefix-plus-residual cost for most irregular changes. Savings below are exact, including any countervailing float changes.

| Component | V1 B | V2 B | Bytes saved |
|---|---:|---:|---:|
| headers | 343,868 | 343,868 | +0 |
| U64_TS | 4,488,195 | 2,058,605 | +2,429,590 |
| I64 | 288,714 | 68,220 | +220,494 |
| F64 | 3,152,428 | 2,670,677 | +481,751 |
| F32 | 5,712,186 | 3,739,423 | +1,972,763 |
| BOOL_PACK | 125,000 | 5,907 | +119,093 |

## Why the real IMU result differs

The HAPT stream uses only six binary64 axes. In its TPK2 archive, **98.16%** of grouped XOR windows use at least 48 magnitude bits per lane. The weighted mean is **54.50** before sign masks, descriptors, anchors and framing. One wide XOR sets the width for up to 32 lanes, even if most individual samples need fewer bits. The timestamp, run and Boolean modes have no opportunity to help this schema. These are measurements of the saved file, not an estimate of the sensor's entropy. There was no retry using reduced precision or a different selection of recordings.

## Stage profiling

Median milliseconds over three additional paired passes per 61 MB input, timed per frame with QueryPerformanceCounter. Ingest and scatter include row/column conversion. Encode frame and parse frame include CRC. CRC replay separately scans the full encoded frames (including the checksum field); it is not additive. These times exclude file I/O. No hardware branch-miss counters were collected.

| Trace | Codec | Ingest | Encode frame | Parse frame | Scatter | CRC replay |
|---|---|---:|---:|---:|---:|---:|
| Noisy IMU | v1 | 129.75 | 333.38 | 142.36 | 109.67 | 47.19 |
| Noisy IMU | v2 | 8.68 | 52.40 | 25.03 | 8.92 | 9.41 |
| GPS/odometry | v1 | 145.33 | 226.15 | 268.19 | 105.56 | 29.60 |
| GPS/odometry | v2 | 9.89 | 32.23 | 39.27 | 6.85 | 5.55 |

## Indexed random access (exploratory)

Exploratory, post-freeze. Warm OS cache; no cache flush. Timed random fseek, read, decoder initialization, CRC, frame decode, row iteration and packing; excludes index construction and source-byte check. Median of three run-level percentiles.

One deterministic random row per frame, shuffled across all frames. The reader starts at an externally indexed offset without decoding earlier frames. V1 uses equivalent counter seeding because it has no public seek initializer. This measures cached-file access, not physical storage latency. Values are microseconds.

| Input | V1 median | V2 median | V1 p95 | V2 p95 |
|---|---:|---:|---:|---:|
| Noisy IMU | 46.30 | 22.00 | 77.40 | 35.60 |
| GPS/odometry | 66.60 | 24.50 | 105.00 | 39.10 |
| Battery/thermal | 33.10 | 11.10 | 38.70 | 23.20 |
| Bursty counters | 24.70 | 17.90 | 47.90 | 32.50 |
| UCI HAPT (real) | 63.40 | 27.50 | 112.60 | 54.90 |

## Integrity and limits

All 60 trials passed full byte comparison and SHA-256 against their packed binary inputs. All repeats per codec/input gave byte-identical archives. Original synthetic v1 and baseline archive hashes match Phase 2. The v2 decoder also restored all v1 trial archives outside timing. Every TPK frame was independently CRC-checked with Python zlib; native comparators used content checksums. Complete files include headers and EOS.

Encoder **41,568 B**, decoder **37,472 B**. No heap allocation in the library. Caller frame storage up to 33,064 B and CLI static I/O/row buffers (197,416 B including frame) are separate. The 64 KiB limit applies to encoder state, not total application RAM.

Fresh native Windows ARM64 processes on logical CPU 0, pinned immediately after spawn. Decimal MB/s = raw bytes / median wall time of three runs / 1,000,000. Includes startup, conversion, file I/O, checksums and shutdown, not external SHA-256 verification. No cache flush, exclusive access or clock lock. See scoreboard.csv for ranges. The four original workloads are regression cases informed by Phase 2, not new blind tests. Configuration and randomized order were frozen locally before v2 evaluation. One real corpus cannot establish generality for all sensors.

**Real data:** Reyes-Ortiz, Anguita, Oneto & Parra (2015), [UCI HAPT](https://doi.org/10.24432/C54G7M), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). All 61 pairs of 50 Hz raw accelerometer and gyroscope logs, concatenated in experiment order. The conversion parses six decimal axes to little-endian binary64 per synchronized row. No labels, synthetic fields, interpolation, overlapping feature windows or duplicated runs. The original text formatting is not part of the binary lossless guarantee.
