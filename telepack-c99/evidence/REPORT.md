# telepack-c99: frozen Phase 2 measurements

Four held-out synthetic traces, each 1,000,000 rows / **61,000,000 raw bytes**.
Raw is the packed 61-byte representation, not padded ABI structs.
No real-robot trace or real-world generalization claim is made.

## Complete on-disk scoreboard

All archive bytes include format headers and checksums. MB/s uses decimal
uncompressed bytes divided by complete-process wall time, median of three.
RAM is maximum lifetime native-process working set, in KiB; encode and
decode are measured separately. Raw has no codec encode/decode timing.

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

## Falsification verdict

Positive size savings means telepack is smaller; negative means it is larger.

| Trace | Savings vs Zstd-19 | Savings vs LZ4 | >=30% smaller than Zstd? | Faster than both, both directions? | >=300 MB/s both? | >=500 MB/s both? |
|---|---:|---:|---|---|---|---|
| battery-thermal | 12.68% | 66.48% | FAIL | FAIL | PASS | FAIL |
| bursty-counters | -17.82% | 36.69% | FAIL | FAIL | PASS | FAIL |
| gps-odometry | 30.27% | 55.31% | PASS | FAIL | FAIL | FAIL |
| imu-high-noise | 11.49% | 37.35% | FAIL | FAIL | FAIL | FAIL |

Total raw: **244,000,000 B**. One archive per trace totals: telepack **64,497,194 B**, LZ4 **117,636,964 B**, Zstd-19 **74,674,839 B**. Aggregate savings vs Zstd: **13.63%**.

The size and speed objectives are judged separately. A smaller output
does not establish the requested high-throughput objective.

## Exact wire overhead and per-type accounting

Each million-row trace has 3,907 data frames and one end frame.
Repeated 52-byte schema headers consume 203,216 B; column record
headers consume 140,652 B; total structural overhead is **343,868 B**.
CRC fields are already included in those headers, not added again.

| Trace | Timestamp payload B | Integer payload B | F64 payload B | F32 payload B | Boolean payload B | Header bytes |
|---|---:|---:|---:|---:|---:|---:|
| battery-thermal | 189,455 | 62,506 | 319,928 | 997,820 | 125,000 | 343,868 |
| bursty-counters | 4,488,195 | 288,714 | 3,152,428 | 5,712,186 | 125,000 | 343,868 |
| gps-odometry | 189,447 | 437,506 | 3,155,376 | 14,610,217 | 125,000 | 343,868 |
| imu-high-noise | 189,415 | 437,506 | 3,151,840 | 25,239,183 | 125,000 | 343,868 |

The bursty trace is the size failure: telepack is **17.82% larger
than Zstd-19**. Its irregular timestamps alone occupy **4,488,195 B**.
Of 992,186 within-frame DoD residuals, **931,134 (93.85%)** select the 32-bit bucket.
That bucket costs 37 bits including its prefix; the specified bucket
set has no 16/17-bit option. This is a directly measured inefficiency
for irregular sampling, not evidence that the I64 counter channel
itself dominates. No new bucket was added after the freeze.

Constant floats still cost a control bit per sample, Boolean channels
always cost one bit per sample, and each frame resets XOR windows.
Random mantissas and changing exponents limit the XOR window gain.
Raw escapes prevent payload inflation but cannot remove information
from uncorrelated measurements. Zstd can instead exploit long runs
and cross-field byte repetition across much larger histories.
These are mechanisms and accounting observations, not a profiling-based
attribution of CPU time. No hot-loop bottleneck was experimentally isolated.

## Training, integrity, resources

Frozen batch target: **256**. Training archives:
- 64 rows: 2,817,461 B.
- 128 rows: 2,668,267 B.
- 256 rows: 2,598,303 B.

All 36 measured encode/decode trials passed full byte comparison and
SHA256 equality. Each trace/codec produced identical archive hashes
across its three repetitions. Restored temporary files were removed
only after verification; raw inputs and all 36 archives remain locally.
Test fixtures include IEEE signed zero, subnormals, infinities,
signaling/quiet NaN payloads, malformed windows/buckets, CRC errors,
truncation, frame reordering, missing end markers and output protection.
Native ARM64, x64, and ARM64 UBSan test binaries each passed
399,314 checks. The 610,000-byte cross-architecture fixture produced
identical 198,724-byte archives.

Encoder and decoder each occupy **37,472 B**, below 64 KiB, with
no allocation imports in the freestanding core object. Caller frame
storage can require another **33,064 B**. The sample CLI reserves
**197,416 B** of additional static I/O/row storage. These are not
substitutes for the measured process peaks in the scoreboard.

## Measurement limits

Host: Windows ARM64; Snapdragon X1E80100. All timed executables are
native ARM64, single-thread, pinned after spawn to logical CPU **0**.
LZ4 v1.11.1 default level 1; Zstd v1.5.7 level 19; native Zig/Clang
builds with -O3. Exact commands, versions and hashes are retained.
No CPU-frequency lock, cold-cache control, exclusive machine access,
or statistical significance claim is made. Three runs quantify local
variability, not the population of robotics workloads.
The prospective protocol and SHA256 freeze are local records, not an
independently registered study. Generator code/regimes were specified
before training and held-out generation; none were tuned on held-out
results. No post-freeze codec/model optimization was performed.

This meets the prototype/integrity/memory implementation goals.
Any failed performance target remains failed; no baseline wrapper
or hidden alternative codec was introduced to improve the scoreboard.
