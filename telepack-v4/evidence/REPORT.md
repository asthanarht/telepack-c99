# Telepack v4: six-trace regression results

**4/6 traces reached 400 MB/s encode.** The v3 baseline is the corrected last-16-sample implementation (TPK3 revision 1), not the earlier distinct-value FIFO.

All inputs have been seen. MHEALTH was evaluated in the earlier draft and motivated this design. Neither UCI result estimates performance on an unseen sensor population.

The end-to-end encode target was missed on Noisy IMU (348.7 MB/s) and UCI HAPT (288.3 MB/s).

## Archive changes and encode speed

Negative changes mean **smaller** than the named comparator. Rates use uncompressed decimal MB/s.

| Trace | v4 bytes | vs v3 | vs LZ4 | vs Zstd | Encode | Decode | Encode vs v3 | 400+ encode |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Noisy IMU | 28,651,304 | +3.72% | -39.12% | -14.00% | 348.7 | 541.2 | 2.97x | No |
| GPS/odometry | 16,878,657 | -0.03% | -60.00% | -37.60% | 441.3 | 444.0 | 1.22x | Yes |
| Battery/thermal | 709,209 | -4.27% | -88.34% | -69.62% | 771.5 | 643.0 | 0.91x | Yes |
| Bursty counters | 8,863,953 | -0.26% | -60.23% | -25.99% | 628.2 | 550.2 | 1.31x | Yes |
| UCI HAPT | 30,187,083 | -5.35% | +1.47% | +131.71% | 288.3 | 356.0 | 2.46x | No |
| UCI MHEALTH | 73,974,976 | -53.60% | -51.08% | +4.73% | 515.0 | 448.0 | 3.42x | Yes |

## Complete archives and end-to-end timings

Median of three sequential, shuffled, fresh native Windows ARM64 processes per direction, pinned to logical CPU 0 after launch. Timing includes startup, I/O, row conversion, checksums and exit; verification is excluded. Raw/packed is the compression factor. Peaks are maximum process working sets, not embedded state. Shared host; no frequency lock or cache flush. Min/max rates and hashes are in scoreboard.csv.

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

## What was actually encoded

Decimal counts include exceptions. Hash hits count only values encoded in mode 8. Prior-frame hits use a slot last populated before this frame, not potential matches in an unbounded dictionary.

| Trace | Keyframes | Decimal values | Exceptions | Hash hits | Prior-frame hits | Hash misses |
|---|---:|---:|---:|---:|---:|---:|
| Noisy IMU | 245 | 282,624 | 3,373 | 0 | 0 | 0 |
| GPS/odometry | 245 | 55,552 | 217 | 0 | 0 | 0 |
| Battery/thermal | 245 | 355,072 | 1,387 | 0 | 0 | 0 |
| Bursty counters | 245 | 304,128 | 1,188 | 0 | 0 | 0 |
| UCI HAPT | 275 | 0 | 0 | 3,115,689 | 852,729 | 3,104,935 |
| UCI MHEALTH | 447 | 27,042,095 | 471,576 | 134,428 | 19,484 | 718,122 |

The two UCI workloads exercise different mechanisms. MHEALTH used decimal blocks for 27,042,095 sensor fields; 471,576 of those were literal exceptions. HAPT used decimal blocks for 0 fields. Its hash mode obtained 852,729 hits on prior-frame samples but still had to emit 3,104,935 XOR misses. The table is bounded; a collision evicts the earlier bit pattern. The counts are observed coding choices, not isolated causal estimates of savings.

## Integrity and limits

- 72 trials passed byte comparison and SHA-256. Full on-disk sizes include all metadata, key markers, exception payloads, CRC and EOS. All repeat hashes agreed. The separate Python audit checked every hash tag and exception against the source bit patterns, and all TPK lengths and frame CRCs.
- v4 decoded v1/v2 samples, every measured v3 archive and 15 additional retained legacy archives. ARM64 hardware CRC, software CRC and x64 output agreed on all six traces.
- State: encoder 57,952 B, decoder 53,864 B, both including the 16,384-byte table. Separate caller frame capacity 33,064 B. No heap calls in the core. Decoder seeks start on a keyframe and require at most 16 frames including the target.
- Quantized binary values need not be short decimals. Values that fail exact reconstruction are stored as raw exceptions or in a nondecimal mode. One hash slot cannot keep colliding values, and all slots reset at keyframes.
- UCI HAPT: Reyes-Ortiz et al., DOI 10.24432/C54G7M, all 61 six-axis recordings. UCI MHEALTH: Banos et al., DOI 10.24432/C5TW22, all 10 subjects, 23 binary64 values and one int64 label. Both CC BY 4.0. Identity refers to the packed binary input, not spelling or whitespace in the original decimal logs.
- ALP-inspired decimal mode: Afroozeh, Kuffo and Boncz, SIGMOD 2024, DOI 10.1145/3626717. Not ALP wire compatible.
- Freeze SHA-256: `87340a25a69b8ba375b1723bfb9fd9d26525dd1f05991142d0047bbd45150e9c`.
