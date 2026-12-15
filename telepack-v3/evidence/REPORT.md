# Telepack v3 | Last 16 samples + individual XOR (TPK3 revision 1)

## Headline

- **UCI HAPT (real, development data):** v3 **31,894,930 B** vs v2 47,045,304 B (**+32.20%**), but still **144.8% larger than Zstd-19** (13,028,043 B) and 7.2% larger than LZ4 (29,748,842 B). The float fix works; it does not close the gap.
- **Synthetic traces:** v3 bytes vs v2: Noisy IMU +3.481%, GPS/odometry +0.000%, Battery/thermal +0.000%, Bursty counters +0.000%. Mode 6 replaces mode 5/raw only on strict savings.
- **Speed cost:** HAPT encode 110.6 MB/s vs v2 356.2 (0.31x). A mode-6 miss evaluates all 16 XOR references after the exact-match scan.
- **Revision:** the unpublished distinct-value FIFO was incorrect. Revision 1 advances on every sample, including hits. Its header rejects revision 0, whose slot references can mean different values. No draft timings reused.

Positive savings = fewer bytes than the comparator; negative = larger.

## Complete on-disk bytes and single-core end-to-end throughput

Median of 3 fresh-process runs per direction, pinned to CPU 0, including process start, file I/O, row/column conversion, CRC and shutdown. Peak = max lifetime working set of the native child (KiB). `busy` = median machine-wide CPU busy % during the measurement (shared host).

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

## V3 verdict per trace

| Trace | vs v2 | vs LZ4 | vs Zstd-19 | Enc vs v2 | Dec vs v2 | Faster than LZ4 & Zstd both ways? |
|---|---:|---:|---:|---:|---:|---|
| Noisy IMU (synthetic) | +3.48% | +41.31% | +17.09% | 0.25x | 0.59x | No |
| GPS/odometry (synthetic) | +0.00% | +59.99% | +37.58% | 0.68x | 1.00x | Yes |
| Battery/thermal (synthetic) | +0.00% | +87.82% | +68.26% | 0.96x | 0.72x | Yes |
| Bursty counters (synthetic) | +0.00% | +60.13% | +25.80% | 0.88x | 0.95x | Yes |
| UCI HAPT IMU (real, dev) | +32.20% | -7.21% | -144.82% | 0.31x | 0.79x | No |

## Where mode 6 is chosen and what it emits

Float column blocks by chosen mode (v3 archives), and decoder-side tag counts from the `TP_STATS` build. Bits/value is the mean mode-6 cost per value after each block's literal first value, excluding the 3-byte record header and byte padding.

| Trace | Mode-5 blocks | Mode-6 blocks | Hit | Slot+trailing | Reuse lead | New lead | Mode-6 bits/value |
|---|---:|---:|---:|---:|---:|---:|---:|
| Noisy IMU (synthetic) | 11,698 | 23,351 | 0.0% | 67.2% | 16.1% | 16.6% | 30.63 |
| GPS/odometry (synthetic) | 31,256 | 0 | 0.0% | 0.0% | 0.0% | 0.0% | 0.00 |
| Battery/thermal (synthetic) | 0 | 0 | 0.0% | 0.0% | 0.0% | 0.0% | 0.00 |
| Bursty counters (synthetic) | 13,766 | 0 | 0.0% | 0.0% | 0.0% | 0.0% | 0.00 |
| UCI HAPT IMU (real, dev) | 626 | 25,690 | 20.0% | 46.3% | 16.3% | 17.4% | 37.02 |

## Probe ablation (post-run, size only)

The encoder abandons mode 6 after 32 values if it is not ahead of mode 5's first group. `TP_NO_PROBE` always finishes mode 6. Cost = v3 bytes minus no-probe bytes.

| Trace | v3 bytes | No-probe bytes | Probe cost |
|---|---:|---:|---:|
| Noisy IMU (synthetic) | 27,622,519 | 27,616,697 | +5,822 B |
| GPS/odometry (synthetic) | 16,883,445 | 16,883,445 | +0 B |
| Battery/thermal (synthetic) | 740,866 | 740,866 | +0 B |
| Bursty counters (synthetic) | 8,886,700 | 8,886,700 | +0 B |
| UCI HAPT IMU (real, dev) | 31,894,930 | 31,790,521 | +104,409 B |

## Integrity

All 60 trials passed full byte comparison and SHA-256 against the packed binary input. Every repeat of a codec/input produced a byte-identical archive. Every TPK frame was CRC-checked independently in Python and its bytes fully accounted. The v3 decoder restored every v2 archive. v2, LZ4 and Zstd archive hashes reproduce Phase 3 exactly on all 15 shared trace/codec pairs. Native, x64 and UBSan checks passed, including tag-level hit and eviction checks. x64 and portable-CRC builds emitted byte-identical archives on IEEE specials, training and HAPT. Encoder state 41,568 B, decoder 37,472 B (unchanged from v2; the 128-B ring is per-column stack), zero heap allocations in the core.

## Independent repeat count

For every mode-6 column on every trace, the number of hits from scanning the original preceding 16 samples equals the decoder's tag-0 count. On HAPT this is 1,310,838 hits out of 6,550,686 mode-6 residuals. Across all 6,736,632 HAPT values, 6,677,303 repeat a bit pattern earlier on that axis; only 2,482,945 repeat within the current frame. These counts measure opportunity, not matches selected by Zstd.

## Limits

- HAPT informed the design; all five traces have been seen. This is a regression comparison, not a blind test.
- Local freeze on a shared Windows ARM64 machine, not independent preregistration. No clock lock or cache flush.
- One real IMU dataset cannot establish general behaviour for all sensors.

## Data attribution

- UCI HAPT: Reyes-Ortiz, Anguita, Oneto & Parra (2015), DOI 10.24432/C54G7M, CC BY 4.0. All 61 raw acc/gyro pairs as six binary64 fields.
