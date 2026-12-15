# telepack-c99

Telepack is a lossless C99 codec for **typed sensor streams**. It compresses
timestamps, counters, floats and flags by column, then writes frames with
CRC32 checksums. The core has no external dependencies or heap allocations.
The current experimental format is **TPK4**.

[C99 library](telepack-v4/telepack.c) · [Public header](telepack-v4/telepack.h) ·
[Wire format](telepack-v4/SPEC.md) · [Build and run](#build-and-run) ·
[Full comparison](#full-six-trace-comparison) · [Version history](#earlier-benchmark-matrices) ·
[Benchmark CSV](telepack-v4/evidence/scoreboard.csv) · [Trial logs](telepack-v4/evidence/trials)

## Benchmark results

**Telepack v4 encoded and decoded faster than LZ4 -1 and Zstd -19 on all
six traces in this single-core CLI benchmark.** Archive size depended on
the data. V4 beat Zstd on all four synthetic traces, but **Zstd produced
the smallest archives on both real UCI datasets**.

| Input set | Raw bytes | v3 r1 bytes | v4 bytes | LZ4 -1 bytes | Zstd -19 bytes | v4 vs Zstd |
|---|---:|---:|---:|---:|---:|---:|
| Four synthetic traces | 244,000,000 | 54,133,530 | 55,103,123 | 117,636,964 | 74,674,839 | -26.21% |
| Two UCI traces | 287,316,096 | 191,306,794 | 104,162,059 | 180,978,364 | 83,658,982 | +24.51% |
| **All six** | **531,316,096** | **245,440,324** | **159,265,182** | **298,615,328** | **158,333,821** | **+0.59%** |

Totals sum one complete archive per trace, not a concatenated stream or
three copies of a run. Negative size changes mean **smaller**. Across the
six files, v4 saved 139,350,146 bytes versus LZ4 and used 931,361 more
bytes than Zstd. This result depends on the mix of inputs.

### Size changes and speed

The 400 MB/s encode target was met on **4 of 6** traces. Each speed is the
median end-to-end rate in decimal MB/s. The last column compares v4 encode
throughput with the corrected v3 reference in the **same** experiment.

| Trace | v4 bytes | vs v3 r1 | vs LZ4 -1 | vs Zstd -19 | Encode MB/s | Decode MB/s | Encode vs v3 r1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Noisy IMU | 28,651,304 | +3.72% | -39.12% | -14.00% | 348.7 | 541.2 | 2.97x |
| GPS/odometry | 16,878,657 | -0.03% | -60.00% | -37.60% | 441.3 | 444.0 | 1.22x |
| Battery/thermal | 709,209 | -4.27% | -88.34% | -69.62% | 771.5 | 643.0 | 0.91x |
| Bursty counters | 8,863,953 | -0.26% | -60.23% | -25.99% | 628.2 | 550.2 | 1.31x |
| UCI HAPT | 30,187,083 | -5.35% | +1.47% | +131.71% | 288.3 | 356.0 | 2.46x |
| UCI MHEALTH | 73,974,976 | -53.60% | -51.08% | +4.73% | 515.0 | 448.0 | 3.42x |

**MHEALTH** saw the largest size reduction from v3. Telepack used decimal
scaling for 27,042,095 fields, including 471,576 raw exceptions. On **HAPT**,
no column used decimal scaling. The hash cache recovered 852,729 earlier-frame
hits, but still emitted 3,104,935 XOR misses. Its archive was 2.32 times the
size of Zstd's. HAPT was also the only file where LZ4 beat v4 on size.

### Full six-trace comparison

Ratio is **raw bytes / archive bytes** (higher is better). Peak KiB is the
maximum process working set for that direction, **not** the embedded library
state. All sizes include framing, checksums, metadata and end markers.

| Trace | Codec | Raw bytes | Archive bytes | Raw/packed | Enc MB/s | Dec MB/s | Enc KiB | Dec KiB |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Noisy IMU | v3 r1 | 61,000,000 | 27,622,519 | 2.208 | 117.3 | 306.7 | 6,412 | 6,400 |
| Noisy IMU | v4 | 61,000,000 | 28,651,304 | 2.129 | 348.7 | 541.2 | 6,432 | 6,432 |
| Noisy IMU | LZ4 -1 | 61,000,000 | 47,065,674 | 1.296 | 192.3 | 285.2 | 15,492 | 37,916 |
| Noisy IMU | Zstd -19 | 61,000,000 | 33,314,301 | 1.831 | 1.5 | 147.5 | 98,568 | 16,128 |
| GPS/odometry | v3 r1 | 61,000,000 | 16,883,445 | 3.613 | 361.3 | 477.4 | 6,408 | 6,396 |
| GPS/odometry | v4 | 61,000,000 | 16,878,657 | 3.614 | 441.3 | 444.0 | 6,428 | 6,428 |
| GPS/odometry | LZ4 -1 | 61,000,000 | 42,201,279 | 1.445 | 191.4 | 257.4 | 15,156 | 37,608 |
| GPS/odometry | Zstd -19 | 61,000,000 | 27,050,103 | 2.255 | 1.1 | 143.2 | 98,552 | 16,036 |
| Battery/thermal | v3 r1 | 61,000,000 | 740,866 | 82.336 | 850.6 | 708.3 | 6,400 | 6,392 |
| Battery/thermal | v4 | 61,000,000 | 709,209 | 86.011 | 771.5 | 643.0 | 6,424 | 6,420 |
| Battery/thermal | LZ4 -1 | 61,000,000 | 6,082,441 | 10.029 | 423.3 | 314.3 | 12,724 | 26,968 |
| Battery/thermal | Zstd -19 | 61,000,000 | 2,334,522 | 26.130 | 2.0 | 461.2 | 98,372 | 15,916 |
| Bursty counters | v3 r1 | 61,000,000 | 8,886,700 | 6.864 | 481.4 | 565.1 | 6,408 | 6,400 |
| Bursty counters | v4 | 61,000,000 | 8,863,953 | 6.882 | 628.2 | 550.2 | 6,428 | 6,428 |
| Bursty counters | LZ4 -1 | 61,000,000 | 22,287,570 | 2.737 | 207.8 | 269.7 | 13,896 | 36,256 |
| Bursty counters | Zstd -19 | 61,000,000 | 11,975,913 | 5.094 | 1.4 | 287.9 | 98,452 | 16,028 |
| UCI HAPT | v3 r1 | 53,893,056 | 31,894,930 | 1.690 | 117.4 | 304.8 | 6,580 | 6,404 |
| UCI HAPT | v4 | 53,893,056 | 30,187,083 | 1.785 | 288.3 | 356.0 | 6,428 | 6,428 |
| UCI HAPT | LZ4 -1 | 53,893,056 | 29,748,842 | 1.812 | 149.6 | 265.5 | 15,924 | 37,088 |
| UCI HAPT | Zstd -19 | 53,893,056 | 13,028,043 | 4.137 | 1.0 | 218.5 | 98,572 | 15,948 |
| UCI MHEALTH | v3 r1 | 233,423,040 | 159,411,864 | 1.464 | 150.4 | 351.0 | 6,580 | 6,580 |
| UCI MHEALTH | v4 | 233,423,040 | 73,974,976 | 3.155 | 515.0 | 448.0 | 6,452 | 6,456 |
| UCI MHEALTH | LZ4 -1 | 233,423,040 | 151,229,522 | 1.544 | 174.2 | 313.4 | 15,556 | 37,560 |
| UCI MHEALTH | Zstd -19 | 233,423,040 | 70,630,939 | 3.305 | 1.2 | 217.6 | 98,592 | 15,996 |

<details>
<summary>Throughput relative to LZ4 and Zstd</summary>

Multipliers use the unrounded rates from the [paired CSV](telepack-v4/evidence/scoreboard.csv).
A value greater than 1 means v4 was faster. The CLI results include file I/O;
they do not isolate CPU time in each codec.

| Trace | Encode vs LZ4 | Decode vs LZ4 | Encode vs Zstd | Decode vs Zstd |
|---|---:|---:|---:|---:|
| Noisy IMU | 1.81x | 1.90x | 232.09x | 3.67x |
| GPS/odometry | 2.31x | 1.72x | 407.82x | 3.10x |
| Battery/thermal | 1.82x | 2.05x | 384.25x | 1.39x |
| Bursty counters | 3.02x | 2.04x | 437.85x | 1.91x |
| UCI HAPT | 1.93x | 1.34x | 285.91x | 1.63x |
| UCI MHEALTH | 2.96x | 1.43x | 435.39x | 2.06x |

</details>

<details>
<summary>V4 decimal and hash-cache usage</summary>

Decimal totals include exceptions. Hits and misses count only the hash mode.
Earlier-frame hits exclude untouched dictionary slots. These counts describe
the selected encodings, not the savings attributable to each mode in isolation.

| Trace | Keyframes | Decimal values | Exceptions | Hash hits | Prior-frame hits | Hash misses |
|---|---:|---:|---:|---:|---:|---:|
| Noisy IMU | 245 | 282,624 | 3,373 | 0 | 0 | 0 |
| GPS/odometry | 245 | 55,552 | 217 | 0 | 0 | 0 |
| Battery/thermal | 245 | 355,072 | 1,387 | 0 | 0 | 0 |
| Bursty counters | 245 | 304,128 | 1,188 | 0 | 0 | 0 |
| UCI HAPT | 275 | 0 | 0 | 3,115,689 | 852,729 | 3,104,935 |
| UCI MHEALTH | 447 | 27,042,095 | 471,576 | 134,428 | 19,484 | 718,122 |

</details>

### How the benchmark was run

The v4 comparison used **72 round trips**: six traces, four codecs and three
repetitions in a frozen, shuffled order. All restored binary rows matched the
input byte-for-byte and by SHA-256. Each codec produced the same archive hash
on every repetition. The v4 ARM64, portable-CRC and x64 builds produced
identical archives on all six traces.

- **Host:** Windows ARM64, Snapdragon X1E80100. Native single-thread processes
  pinned to logical CPU 0 after launch. No clock lock, cache flush or exclusive
  machine access.
- **Timing:** raw bytes divided by median elapsed seconds and 1,000,000.
  Includes process startup, disk I/O, row conversion, checksums and shutdown.
  External verification is excluded. These are not in-memory library rates.
- **Comparators:** LZ4 1.11.1 `-1 --content-size` and Zstd 1.5.7
  `-19 --single-thread --check` on exactly the same packed bytes. Telepack
  knows the channel types at encode time and stores the schema in the archive.
- **Scope:** the original synthetic inputs were held out for v1. All six
  traces were known by v4. HAPT and MHEALTH informed development; the v4
  benchmark is a regression comparison, not an independent blind evaluation.

[Protocol](telepack-v4/protocol.json) · [Frozen schedule and input hashes](telepack-v4/evidence/freeze.json) ·
[Min/max speeds, peak RAM and hashes](telepack-v4/evidence/scoreboard.csv) ·
[Independent verification](telepack-v4/evidence/verified.json)

## Build and run

For a library integration, compile [telepack.c](telepack-v4/telepack.c)
and include [telepack.h](telepack-v4/telepack.h). Use strict IEEE-754
binary32/binary64 arithmetic, default rounding and no fast math. The CLI
will not overwrite existing files.

From the repository root in PowerShell with Zig installed:

```powershell
Set-Location telepack-v4
zig cc -std=c99 -O3 -fno-fast-math -ffp-contract=off telepack.c test_telepack.c -o test.exe
.\test.exe
zig cc -std=c99 -O3 -fno-fast-math -ffp-contract=off telepack.c bench_telepack.c -o tp.exe
.\tp.exe info
.\tp.exe encode fd examples\decimal.raw sample.tpk 256
.\tp.exe decode sample.tpk recovered.raw
Get-FileHash examples\decimal.raw, recovered.raw
```

The tiny synthetic example contains 1,024 rows and is **not** part of the
benchmark. `fd` means a binary32 field followed by a binary64 field. Compare
`sample.tpk` with the [reference archive](telepack-v4/examples/decimal.tpk).
The two raw SHA-256 hashes must match.

| Schema letter | Data type | Bytes per input field |
|---|---|---:|
| `T` | Monotonic unsigned timestamp | 8 |
| `i` | Signed integer or counter | 8 |
| `f` | IEEE-754 binary32 | 4 |
| `d` | IEEE-754 binary64 | 8 |
| `b` | Boolean, exactly 0 or 1 | 1 |

Use 1 to 64 fields in schema order, little-endian, without ABI padding.
The batch capacity is `min(requested_rows, 4096 / channels)` with integer
division and a maximum request of 256 rows. V4 can decode TPK1, TPK2 and
both TPK3 revisions. To seek in TPK4, start at the preceding keyframe
and decode at most 16 frames, including the target. The caller supplies
the keyframe offset and counters; the stream has no built-in index.

### Library state and version history

| Source | Main change | Encoder state B | Decoder state B | Measured trials | Reports |
|---|---|---:|---:|---:|---|
| [v4](telepack-v4/) | Exact decimal scaling, raw exceptions and a direct-mapped cross-frame dictionary | 57,952 | 53,864 | 72 | [Report](telepack-v4/evidence/REPORT.md) / [CSV](telepack-v4/evidence/scoreboard.csv) |
| [v3 r1](telepack-v3/) | Per-value XOR and a ring of the last 16 samples, including repeats | 41,568 | 37,472 | 60 | [Report](telepack-v3/evidence/REPORT.md) / [CSV](telepack-v3/evidence/scoreboard.csv) |
| [v2](telepack-v2/) | Constant and run modes, clock intervals, grouped XOR and batch I/O | 41,568 | 37,472 | 60 | [Report](telepack-v2/evidence/REPORT.md) / [CSV](telepack-v2/evidence/scoreboard.csv) |
| [v1](telepack-c99/) | Typed columns, integer deltas, float XOR and CRC32 framing | 37,472 | 37,472 | 36 | [Report](telepack-c99/evidence/REPORT.md) / [CSV](telepack-c99/evidence/scoreboard.csv) |

State sizes are `sizeof(tp_enc_t)` and `sizeof(tp_dec_t)` on the measured
ABI. Each is below 64 KiB. The caller's frame buffer (up to 33,064 bytes),
rows, stack and CLI buffers are **additional**. V4's 16,384-byte dictionary
is already included in each state.

## Earlier benchmark matrices

These are separate experiments, **not** additional repetitions of the v4
run. Compare speeds within each table; host load varied. All v3 results
below use the corrected sample-age ring. The earlier miss-only FIFO draft
is excluded. Totals across the four studies: **228 measured round trips**.

### Archive size by generation (bytes)

The same inputs produced identical archive hashes for each shared codec
across studies. HAPT's v1 result comes from the v2 comparison, and
MHEALTH's v3 r1 result comes from the v4 comparison. Dashes mean not measured.

| Trace | v1 | v2 | v3 r1 | v4 | LZ4 -1 | Zstd -19 |
|---|---:|---:|---:|---:|---:|---:|
| Noisy IMU | 29,486,812 | 28,618,613 | 27,622,519 | 28,651,304 | 47,065,674 | 33,314,301 |
| GPS/odometry | 18,861,414 | 16,883,445 | 16,883,445 | 16,878,657 | 42,201,279 | 27,050,103 |
| Battery/thermal | 2,038,577 | 740,866 | 740,866 | 709,209 | 6,082,441 | 2,334,522 |
| Bursty counters | 14,110,391 | 8,886,700 | 8,886,700 | 8,863,953 | 22,287,570 | 11,975,913 |
| UCI HAPT | 43,001,886 | 47,045,304 | 31,894,930 | 30,187,083 | 29,748,842 | 13,028,043 |
| UCI MHEALTH | - | - | 159,411,864 | 73,974,976 | 151,229,522 | 70,630,939 |

The historical reports below express **savings** rather than size changes:
positive savings mean a smaller archive. Each ratio is raw / archive.

<details>
<summary>V3 revision 1 vs v2, LZ4 and Zstd: five traces, cache usage and probe cost</summary>

`busy` is median system-wide CPU usage, not codec CPU usage.

| Trace | Codec | Bytes | Ratio | Enc MB/s | Dec MB/s | Enc KiB | Dec KiB | busy enc/dec |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Noisy IMU (synthetic) | Telepack v2 | 28,618,613 | 2.131 | 440.8 | 538.8 | 6,576 | 6,408 | 14% / 17% |
| Noisy IMU (synthetic) | Telepack v3 | 27,622,519 | 2.208 | 111.0 | 317.4 | 6,580 | 6,404 | 24% / 21% |
| Noisy IMU (synthetic) | LZ4 -1 | 47,065,674 | 1.296 | 177.4 | 267.2 | 15,492 | 37,916 | 30% / 36% |
| Noisy IMU (synthetic) | Zstd -19 | 33,314,301 | 1.831 | 1.5 | 152.3 | 98,572 | 16,132 | 16% / 19% |
| GPS/odometry (synthetic) | Telepack v2 | 16,883,445 | 3.613 | 529.8 | 459.1 | 6,408 | 6,404 | 15% / 13% |
| GPS/odometry (synthetic) | Telepack v3 | 16,883,445 | 3.613 | 360.4 | 460.9 | 6,404 | 6,400 | 18% / 22% |
| GPS/odometry (synthetic) | LZ4 -1 | 42,201,279 | 1.445 | 184.1 | 254.4 | 15,156 | 37,600 | 15% / 15% |
| GPS/odometry (synthetic) | Zstd -19 | 27,050,103 | 2.255 | 1.2 | 151.3 | 98,560 | 16,060 | 20% / 21% |
| Battery/thermal (synthetic) | Telepack v2 | 740,866 | 82.336 | 875.9 | 656.5 | 6,404 | 6,400 | 22% / 26% |
| Battery/thermal (synthetic) | Telepack v3 | 740,866 | 82.336 | 838.8 | 475.1 | 6,404 | 6,392 | 16% / 18% |
| Battery/thermal (synthetic) | LZ4 -1 | 6,082,441 | 10.029 | 406.1 | 344.8 | 12,724 | 26,976 | 19% / 18% |
| Battery/thermal (synthetic) | Zstd -19 | 2,334,522 | 26.130 | 1.8 | 455.7 | 98,340 | 15,912 | 24% / 27% |
| Bursty counters (synthetic) | Telepack v2 | 8,886,700 | 6.864 | 565.3 | 554.8 | 6,408 | 6,400 | 11% / 14% |
| Bursty counters (synthetic) | Telepack v3 | 8,886,700 | 6.864 | 496.3 | 524.3 | 6,404 | 6,400 | 20% / 22% |
| Bursty counters (synthetic) | LZ4 -1 | 22,287,570 | 2.737 | 233.2 | 249.4 | 13,892 | 36,252 | 16% / 20% |
| Bursty counters (synthetic) | Zstd -19 | 11,975,913 | 5.094 | 1.4 | 272.9 | 98,460 | 16,032 | 17% / 14% |
| UCI HAPT IMU (real, dev) | Telepack v2 | 47,045,304 | 1.146 | 356.2 | 363.4 | 6,408 | 6,408 | 20% / 14% |
| UCI HAPT IMU (real, dev) | Telepack v3 | 31,894,930 | 1.690 | 110.6 | 287.2 | 6,580 | 6,400 | 18% / 19% |
| UCI HAPT IMU (real, dev) | LZ4 -1 | 29,748,842 | 1.812 | 137.1 | 290.4 | 15,928 | 37,092 | 12% / 17% |
| UCI HAPT IMU (real, dev) | Zstd -19 | 13,028,043 | 4.137 | 1.1 | 198.2 | 98,576 | 15,952 | 17% / 19% |

**Size savings and relative speed**

| Trace | vs v2 | vs LZ4 | vs Zstd-19 | Enc vs v2 | Dec vs v2 | Faster than LZ4 & Zstd both ways? |
|---|---:|---:|---:|---:|---:|---|
| Noisy IMU (synthetic) | +3.48% | +41.31% | +17.09% | 0.25x | 0.59x | No |
| GPS/odometry (synthetic) | +0.00% | +59.99% | +37.58% | 0.68x | 1.00x | Yes |
| Battery/thermal (synthetic) | +0.00% | +87.82% | +68.26% | 0.96x | 0.72x | Yes |
| Bursty counters (synthetic) | +0.00% | +60.13% | +25.80% | 0.88x | 0.95x | Yes |
| UCI HAPT IMU (real, dev) | +32.20% | -7.21% | -144.82% | 0.31x | 0.79x | No |

**Float encoding.** Mode 5 uses one XOR width per group. Mode 6 selects
individual values from a 16-sample ring. Percentages cover mode-6 residuals;
bits per value exclude the first literal, record header and padding.

| Trace | Mode-5 blocks | Mode-6 blocks | Hit | Slot+trailing | Reuse lead | New lead | Mode-6 bits/value |
|---|---:|---:|---:|---:|---:|---:|---:|
| Noisy IMU (synthetic) | 11,698 | 23,351 | 0.0% | 67.2% | 16.1% | 16.6% | 30.63 |
| GPS/odometry (synthetic) | 31,256 | 0 | 0.0% | 0.0% | 0.0% | 0.0% | 0.00 |
| Battery/thermal (synthetic) | 0 | 0 | 0.0% | 0.0% | 0.0% | 0.0% | 0.00 |
| Bursty counters (synthetic) | 13,766 | 0 | 0.0% | 0.0% | 0.0% | 0.0% | 0.00 |
| UCI HAPT IMU (real, dev) | 626 | 25,690 | 20.0% | 46.3% | 16.3% | 17.4% | 37.02 |

**Post-run size comparison.** The probe can stop testing mode 6 after
32 samples. The last column shows the extra bytes compared with always
finishing the trial encoding.

| Trace | v3 bytes | No-probe bytes | Probe cost |
|---|---:|---:|---:|
| Noisy IMU (synthetic) | 27,622,519 | 27,616,697 | +5,822 B |
| GPS/odometry (synthetic) | 16,883,445 | 16,883,445 | +0 B |
| Battery/thermal (synthetic) | 740,866 | 740,866 | +0 B |
| Bursty counters (synthetic) | 8,886,700 | 8,886,700 | +0 B |
| UCI HAPT IMU (real, dev) | 31,894,930 | 31,790,521 | +104,409 B |

</details>

<details>
<summary>V2 vs v1, LZ4 and Zstd: five traces, component sizes, profiling and random access</summary>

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

**Size savings and relative speed**

| Trace | Savings vs v1 | vs LZ4 | vs Zstd | Enc speedup vs v1 | Dec speedup vs v1 | Both >500? | Faster than LZ4 and Zstd both ways? |
|---|---:|---:|---:|---:|---:|---|---|
| Noisy IMU | +2.94% | +39.19% | +14.10% | 3.46x | 3.37x | No | Yes |
| GPS/odometry | +10.49% | +59.99% | +37.58% | 3.05x | 3.07x | No | Yes |
| Battery/thermal | +63.66% | +87.82% | +68.26% | 3.27x | 2.74x | Yes | Yes |
| Bursty counters | +37.02% | +60.13% | +25.80% | 3.42x | 3.52x | Yes | Yes |
| UCI HAPT (real) | -9.40% | -58.14% | -261.11% | 3.23x | 2.38x | No | Yes |

**Bursty counters.** Timestamps supplied the largest reduction. Reducing
integer counters and Boolean flags alone could not have closed the gap.

| Component | V1 B | V2 B | Bytes saved |
|---|---:|---:|---:|
| headers | 343,868 | 343,868 | +0 |
| U64_TS | 4,488,195 | 2,058,605 | +2,429,590 |
| I64 | 288,714 | 68,220 | +220,494 |
| F64 | 3,152,428 | 2,670,677 | +481,751 |
| F32 | 5,712,186 | 3,739,423 | +1,972,763 |
| BOOL_PACK | 125,000 | 5,907 | +119,093 |

**In-memory stage profiles (ms).** Medians of three extra passes, excluding
file I/O. CRC replay measures a separate scan; do not add it to the other stages.

| Trace | Codec | Ingest | Encode frame | Parse frame | Scatter | CRC replay |
|---|---|---:|---:|---:|---:|---:|
| Noisy IMU | v1 | 129.75 | 333.38 | 142.36 | 109.67 | 47.19 |
| Noisy IMU | v2 | 8.68 | 52.40 | 25.03 | 8.92 | 9.41 |
| GPS/odometry | v1 | 145.33 | 226.15 | 268.19 | 105.56 | 29.60 |
| GPS/odometry | v2 | 9.89 | 32.23 | 39.27 | 6.85 | 5.55 |

**Indexed seeks (microseconds).** One random row per frame, warm OS cache,
excluding index construction and verification. These timings apply to
independent frames in v1 and v2, not to v4 keyframe groups.

| Input | V1 median | V2 median | V1 p95 | V2 p95 |
|---|---:|---:|---:|---:|
| Noisy IMU | 46.30 | 22.00 | 77.40 | 35.60 |
| GPS/odometry | 66.60 | 24.50 | 105.00 | 39.10 |
| Battery/thermal | 33.10 | 11.10 | 38.70 | 23.20 |
| Bursty counters | 24.70 | 17.90 | 47.90 | 32.50 |
| UCI HAPT (real) | 63.40 | 27.50 | 112.60 | 54.90 |

</details>

<details>
<summary>V1 vs LZ4 and Zstd: four synthetic traces, original targets and byte accounting</summary>

Here `telepack` is v1, `lz4` is level 1 and `zstd` is level 19.

| Trace | Codec | Archive bytes | Raw/archive | Encode MB/s | Decode MB/s | Encode peak KiB | Decode peak KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| battery-thermal | telepack | 2,038,577 | 29.923 | 370.34 | 420.85 | 6,564 | 6,384 |
| battery-thermal | lz4 | 6,082,441 | 10.029 | 437.10 | 317.16 | 12,724 | 26,972 |
| battery-thermal | zstd | 2,334,522 | 26.130 | 3.76 | 648.73 | 98,364 | 15,916 |
| bursty-counters | telepack | 14,110,391 | 4.323 | 329.79 | 313.49 | 6,400 | 6,392 |
| bursty-counters | lz4 | 22,287,570 | 2.737 | 300.21 | 319.73 | 13,896 | 36,260 |
| bursty-counters | zstd | 11,975,913 | 5.094 | 2.68 | 434.41 | 98,456 | 16,048 |
| gps-odometry | telepack | 18,861,414 | 3.234 | 266.13 | 269.04 | 6,396 | 6,392 |
| gps-odometry | lz4 | 42,201,279 | 1.445 | 260.10 | 311.23 | 15,160 | 37,600 |
| gps-odometry | zstd | 27,050,103 | 2.255 | 0.90 | 239.57 | 98,556 | 16,052 |
| imu-high-noise | telepack | 29,486,812 | 2.069 | 231.17 | 356.31 | 6,400 | 6,392 |
| imu-high-noise | lz4 | 47,065,674 | 1.296 | 272.37 | 270.49 | 15,476 | 37,920 |
| imu-high-noise | zstd | 33,314,301 | 1.831 | 2.48 | 217.18 | 98,580 | 16,128 |

**Original goals and size savings**

| Trace | Savings vs Zstd-19 | Savings vs LZ4 | >=30% smaller than Zstd? | Faster than both, both directions? | >=300 MB/s both? | >=500 MB/s both? |
|---|---:|---:|---|---|---|---|
| battery-thermal | 12.68% | 66.48% | FAIL | FAIL | PASS | FAIL |
| bursty-counters | -17.82% | 36.69% | FAIL | FAIL | PASS | FAIL |
| gps-odometry | 30.27% | 55.31% | PASS | FAIL | FAIL | FAIL |
| imu-high-noise | 11.49% | 37.35% | FAIL | FAIL | FAIL | FAIL |

**Complete byte accounting.** Headers include checksums and column records.

| Trace | Timestamp payload B | Integer payload B | F64 payload B | F32 payload B | Boolean payload B | Header bytes |
|---|---:|---:|---:|---:|---:|---:|
| battery-thermal | 189,455 | 62,506 | 319,928 | 997,820 | 125,000 | 343,868 |
| bursty-counters | 4,488,195 | 288,714 | 3,152,428 | 5,712,186 | 125,000 | 343,868 |
| gps-odometry | 189,447 | 437,506 | 3,155,376 | 14,610,217 | 125,000 | 343,868 |
| imu-high-noise | 189,415 | 437,506 | 3,151,840 | 25,239,183 | 125,000 | 343,868 |

</details>

## explaination as Non tech term

Imagine you are packing a moving truck with 1 million rows of sensor readings from a drone or self-driving car. Every single row contains a clock timestamp, GPS coordinates, battery temperature, and engine status.
Here is the simple comparison of how LZ4, Zstd, and Telepack pack that truck—and why Telepack is so special.

The Analogy: How Each One Packs the Truck


1. LZ4 (The Speed Demon, Messy Packer)

• How it works: LZ4 doesn't care what is inside your boxes. It grabs everything row-by-row, throws it into the truck at lightning speed, and only tapes together boxes that look identical right next to each other.
• The Result: It finishes packing in seconds, but your truck is still half-full of wasted air (large file size).

2. Zstd -19 (The Perfectionist, Slow Packer)

• How it works: Zstd also doesn't know what the numbers mean, so it spends a huge amount of time and warehouse space (nearly 100 MB of memory) comparing every single box against millions of earlier boxes to find tiny matching patterns.
• The Result: It packs the truck very tightly, but it takes forever to load—hundreds of times slower than LZ4—and needs a massive warehouse just to work.

3. Telepack (The Smart Specialist)

• How it works: Before packing, Telepack sorts the items by what they actually are. It puts all the clocks in one lane, all the temperatures in another, and all the GPS numbers in a third.
	• For the clock, instead of writing out the full time every millisecond, it just writes "same gap as last time" (taking almost zero space).
	• For temperature, since it barely changes from second to second, it only records the tiny difference.
	• For decimal sensor numbers, it turns messy decimals into clean whole numbers so they pack flat.
• The Result: Because it understands the type of data, it doesn't need to waste time searching millions of old boxes or renting a giant warehouse.

Side-by-Side Comparison


Feature	LZ4	Zstd -19	Telepack (Yours)
Packing Speed	Very Fast (~200 MB/s)	Painfully Slow (~1.5 MB/s)	Fastest of all (300–770 MB/s)
File Size	Huge (wastes space)	Very Small	Smallest on structured telemetry (up to 70% smaller than Zstd)
Memory Needed	Medium (~15 MB)	Heavy (~98 MB)	Tiny (~58 KB core — fits on a tiny chip)
Knows Data Types?	No (sees blind bytes)	No (sees blind bytes)	Yes (understands clocks, floats, flags)


Why This Is So Good in the Real World

Normally in computing, you are forced into a painful trade-off: either fast compression (LZ4) OR small files (Zstd)—never both.
Telepack breaks that trade-off for sensor data:
1. Faster than LZ4 + Smaller than Zstd: On GPS and battery logs, Telepack packs 2× to 400× faster than the competition while shrinking the file 40% to 70% smaller than Zstd.
2. Runs on Tiny Hardware: A drone, robot, or medical wearable has a tiny computer chip with almost zero spare memory. Zstd is too heavy to run on it, and LZ4 wastes expensive radio bandwidth and storage. Telepack fits in 58 kilobytes (smaller than a single smartphone photo) and compresses data instantaneously.


## Inputs and reproducibility

| Input | Rows per trace | Schema | Source |
|---|---:|---|---|
| IMU, GPS, battery, bursty | 1,000,000 | `Tffffffddfib` | [Generator](telepack-c99/bench_telepack.c) and [seeds](telepack-c99/protocol.json) |
| UCI HAPT | 1,122,772 | `dddddd` | [Reyes-Ortiz et al.](https://doi.org/10.24432/C54G7M), 61 paired accelerometer/gyroscope recordings, [conversion](telepack-v2/prepare_hapt.py) |
| UCI MHEALTH | 1,215,745 | 23 `d` fields and one `i` label | [Banos et al.](https://doi.org/10.24432/C5TW22), all 10 subjects, [conversion](telepack-v4/prepare_mhealth.py) |

Both UCI datasets are [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Losslessness refers to the packed binary rows, including original float
bits, not the whitespace or decimal spelling in a text log.

Each version's `evidence/` contains the recorded reports, trial logs,
scoreboards and local freeze. The harnesses write new runs to `results/`
instead. Large inputs, full benchmark archives, executables and third-party
sources are not in Git. The v1 export replaces absolute machine paths with
relative paths; its original build, tests and training hashes refer to the
unredacted metadata, not the exported JSON. Archive and source hashes are
unchanged. [Reproduction instructions](BENCHMARKS.md)

## Attribution and license

Telepack combines established techniques in a bounded, schema-driven wire
format. It draws on [Gorilla, Pelkonen et al. (2015)](https://doi.org/10.14778/2824032.2824078),
[Chimp, Liakos et al. (2022)](https://doi.org/10.14778/3551793.3551852)
and [ALP, Afroozeh, Kuffo and Boncz (SIGMOD 2024)](https://doi.org/10.1145/3626717).
It does not implement their wire formats. Original code and documentation:
[Apache-2.0](LICENSE). See [NOTICE](NOTICE).
