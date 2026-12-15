# TPK2 version 2: bounded-memory typed telemetry frames

Status: experimental Phase 3 wire specification. Measured results are kept
separately. This is format and implementation engineering, not a new
timestamp or floating-point compression algorithm.

## Scope and limits

The allocation-free C99 core accepts 1..64 typed channels. Every row has the
same schema; missing values require an explicit validity channel. Floating
values are opaque IEEE-754 bit patterns, not numbers to be rounded.

The encoder owns 4,096 uint64 cells (32,768 bytes), a private slicing-by-four
CRC32 table, 2,048 bytes each for lane and candidate scratch, and bounded
bookkeeping in caller-supplied `tp_enc_t`. The decoder
has a separate caller-supplied `tp_dec_t`. Both must be less than 65,536 bytes,
enforced at compile time. No initialization or streaming function allocates.
Output/input frame buffers and row arguments are caller-owned I/O memory, not
included in `sizeof(tp_enc_t)`; their sizes are reported separately.

The configured row target is 1..256. Effective capacity is
`min(target_rows, floor(4096/channel_count))`. Thus 12 channels allow 256 rows,
while 64 channels allow only 64 rows. A 64-channel, 256-row array of uint64
values alone would require 128 KiB and violate the requested state limit.

Frames reset predictive history, but timestamp monotonicity and stream
sequence checks extend across frames. No model or parameter is learned from
held-out files. The core performs no floating-point arithmetic.

## Canonical raw representation

Raw input/output consists of tightly packed rows, with no C ABI padding.
Fields are little-endian in schema order. Comparing against padded structs
would artificially improve the apparent compression ratio.

| Type ID | Name | Raw bytes | Valid values |
|---|---|---:|---|
| 1 | U64_TS | 8 | Unsigned monotonic, nondecreasing timestamps |
| 2 | I64 | 8 | Any two's-complement 64-bit bit pattern |
| 3 | F64 | 8 | Any 64-bit IEEE pattern, including signaling/quiet NaN payloads |
| 4 | F32 | 4 | Any 32-bit IEEE pattern |
| 5 | BOOL_PACK | 1 | Exactly 0 or 1; multiple flags use separate channels |

An application needing a multi-bit status mask uses I64, not an out-of-range
BOOL_PACK value. The row API represents fields as uint64 bit patterns; the
high 32 bits of F32 must be zero. `memcpy` helpers take pointers to floating
objects so encoding does not pass a signaling NaN through arithmetic.

## Frame layout

All multibyte integers are unsigned little-endian. Every frame repeats the
schema, allowing bounded independent parsing without a separate dictionary.

| Offset | Bytes | Field |
|---:|---:|---|
| 0 | 4 | ASCII `TPK2` |
| 4 | 1 | Version = 2 |
| 5 | 1 | Flags: 0=data, 1=end-of-stream; all other bits forbidden |
| 6 | 1 | Channel count, 1..64 |
| 7 | 1 | Header bytes = 40 + channel count |
| 8 | 2 | Row count; positive for data, zero for end |
| 10 | 2 | Reserved, zero |
| 12 | 4 | Payload byte count |
| 16 | 8 | Zero-based frame index |
| 24 | 8 | Number of rows preceding this frame |
| 32 | 4 | IEEE CRC32 of all frame bytes except bytes 32..35 |
| 36 | 4 | Reserved, zero |
| 40 | channels | Type IDs |
| header bytes | payload bytes | Column records in schema order |

CRC32 uses reflected polynomial `0xedb88320`, initial state `0xffffffff`,
final XOR `0xffffffff`. The check vector `123456789` is `0xcbf43926`.
CRC covers the header, schema, column records and payload, not just data.
It is error detection, not authentication.

Each column record has a one-byte mode and a two-byte byte length followed
by exactly that many bytes. Mode 0 is raw little-endian field values; mode 1
is the original type-specific predictor below. TPK2 adds modes 2..5.
The decoder also accepts original `TPK1`/version 1 streams (modes 0..1 only);
the version must be constant throughout a stream, including its end marker.
The encoder emits only TPK2. The original TPK1 decoder cannot read TPK2.
No predictor is selected unless its byte count is strictly smaller than
the raw column. This per-column escape is specified and measured, not hidden.
It avoids expanding incompressible noisy float mantissas.

Maximum frame storage is `40 + 64 + 3*64 + 4096*8 = 33064` bytes.
Actual header and column widths normally make the bound smaller.

An end frame has no columns or payload, row count zero, the next frame index,
and the total number of rows. Even an empty stream has an end frame carrying
its schema. A decoder rejects missing end frames, duplicate/reordered/skipped
frames, changed schema, trailing bytes after the end frame, and overflowing
row/index counters. CRC alone cannot detect removal of a complete suffix;
the mandatory end frame and counters provide that structural check.

## Bit order and canonical endings

Predictive payloads are packed least-significant bit first: the first bit
occupies bit 0 of the first byte. A multi-bit value emits its low bit first.
All padding bits in the last byte must be zero; no unused complete bytes are
allowed. Width-zero operations consume no bits. Width-64 operations never
shift a C integer by 64.

### Mode 2: block constant, all types

Exactly one raw field, repeated for every row. No count is stored twice.
Including the three-byte record header this costs 4 bytes for BOOL_PACK,
7 for F32 and 11 for the other types. Equality is of bit patterns.

### Mode 3: repeated values, U64_TS / I64 / BOOL_PACK

Write the first raw field, followed by one unsigned byte `run_length - 1`
for each run of 1..256 rows. Between runs write the change from the last
value: unsigned delta for U64_TS, modular ZigZag delta for I64, and no bytes
for BOOL_PACK (toggle). Deltas use shortest unsigned LEB128, low seven bits
first, high bit set on all but the last byte. The final byte must be nonzero;
ten bytes maximum and byte ten can only be 1. Counts must sum to exactly the
frame row count. There is no final delta, cross-frame run or sentinel.

### Mode 4: interval frame of reference, U64_TS

For at least two rows write literal timestamp (64 bits), minimum adjacent
unsigned interval (64 bits), then a width byte in 0..64. Pack one residual
per subsequent row at that width: `interval - minimum`. The width equals
the bit length of the OR of the residuals, at least one of which must be
zero. A perfectly regular clock consumes 17 bytes. Both overflowing interval
addition and timestamp regression are forbidden. This avoids pricing common
mid-sized irregular intervals as 32-bit changes of intervals.

### Mode 5: grouped anchored XOR, F32 / F64

Write the first raw field; split the remaining rows into groups of at most
32. All lanes in a group XOR against the field immediately before that group.
Separate the sign XOR from the other 31/63 bits. Let `m` be the OR of the
non-sign XORs; if nonzero, `tail=ctz(m)` and `bits=bit_length(m)-tail`,
otherwise both are zero. Write a 13-bit descriptor: 6 low bits `tail`,
6 bits `bits`, 1 bit `sign_mask_present`. If present, write a nonzero
one-bit-per-lane sign XOR mask in row order. Write each non-sign XOR shifted
right by `tail` in `bits` bits; no group padding. Decode checks the exact
window, sign mask and final padding. Reinsert sign changes before XOR with
the anchor. This operates on the entire IEEE object representation.

### Encoder policy and packing

One row uses raw. Other equal columns use mode 2. Count adjacent changes:
below one in eight rows, consider mode 3 for non-floats and mode 1 for floats;
otherwise consider mode 5 for floats. Non-floats also consider mode 1, and
timestamps mode 4. Start with raw and replace only on strict savings, in
order 3, 4, 1 for non-floats. A winning 17-byte mode 4 needs no mode 1 trial.
No per-dataset rules. Control tags are prepacked. For fixed widths the
writer combines four lanes up to 16 bits or two up to 32 bits, spilling
complete 64-bit words at consecutive 8-byte offsets within each bitstream.
The reader mirrors it. Payload addresses need not be naturally aligned:
no aliasing casts, no padding to host boundaries, no tail overreads. C99
`restrict` is used for disjoint buffers. ARM64 builds with CRC support use
IEEE CRC32 instructions (not CRC32C); `TP_PORTABLE_CRC` forces software.

### Mode 1, U64_TS: delta-of-delta

Store the first timestamp as 64 bits, then the first delta as 64 bits if a
second row exists. For later values, compute unsigned modulo-2^64 differences:

```text
delta = timestamp - previous_timestamp
residual_bits = delta - previous_delta
z = (residual_bits << 1) XOR (0 - (residual_bits >> 63))
unzigzag(z) = (z >> 1) XOR (0 - (z AND 1))
```

All operations are uint64; no signed-overflow assumption is used. Even when
the mathematical delta-of-delta is outside int64, inverse modular addition
recovers the exact original timestamp. Monotonicity is checked separately.

| Control bits in emission order | Following value bits | ZigZag range |
|---|---:|---|
| `0` | 0 | 0 |
| `10` | 7 | 1..127 |
| `110` | 9 | 128..511 |
| `1110` | 12 | 512..4095 |
| `11110` | 32 | 4096..2^32-1 |
| `11111` | 64 | 2^32..2^64-1 |

The shortest bucket is mandatory. The table shows bits in emission order.

### Mode 1, F64 / F32: previous-value XOR and reusable bit windows

Store the first value's 64/32 bits verbatim. Each next value uses
`x = current_bits XOR previous_bits`:

- `0`: x is zero; repeat the previous pattern.
- `10`: reuse the most recently defined nonzero-XOR window. Emit its
  meaningful bits; this is permitted only after a window has been defined.
- `11`: define a new window. Emit leading-zero count and meaningful width
  minus one in 6+6 bits (F64) or 5+5 bits (F32), then the meaningful bits.
  Trailing zeros are `word_bits - leading - meaningful`.

The encoder uses reuse only when the residual fits that window and reuse is
no more expensive than defining a new one. It otherwise uses the exact
leading/trailing zero counts. Decode requires a nonzero residual and a valid
window. No bit pattern is a special missing-data marker; -0, infinities and
NaNs are transported exactly.

This is a Gorilla-style previous-value window coder. It does not implement
Chimp128's history search or claim Chimp's published performance.

### Mode 1, I64: modular delta, ZigZag, groups of 32

The first 64-bit pattern is literal. For each group of at most 32 subsequent
values, compute modular differences and the same ZigZag mapping as above.
Write one 8-bit width in 0..64, followed by every group residual in that
width. The width is the bit length of the group's OR-reduced residuals.
Thus an all-zero group consumes only the width byte. No signed subtraction
or conversion of out-of-range uint64 to int64 is required.

### Mode 1, BOOL_PACK

One bit per row, low bit first, with zero final padding. Raw mode remains
available for a one-row tie.

## API contract

`tp_enc_init` validates and copies the schema and selects bounded capacity.
On invalid initialization arguments it leaves any previous state unchanged;
the caller must check its return status before using that state.
`tp_enc_push` accepts one row or returns TP_FULL without consuming it.
Invalid rows do not partially update the encoder. `tp_enc_flush` emits a
complete independent data frame and then clears the buffered row count.
The supplied output capacity must accommodate the raw worst-case frame;
insufficient capacity returns an error without consuming rows.
`tp_enc_end` requires an empty row buffer and emits the mandatory end frame.

`tp_enc_batch` accepts a nonempty integral number of packed rows up to the
effective capacity, into an empty frame. It validates before committing the
row count or timestamp state. On failure unused staging cells may change.
`tp_dec_batch` emits all unread rows of the current validated frame or
returns TP_ECAP without consuming them. Neither API owns the I/O buffers.

`tp_dec_frame` accepts one complete frame, validates its CRC and structure,
and returns its consumed length. It returns TP_AGAIN for incomplete input
without changing stream state. A malformed complete frame poisons the
decoder until reinitialization. No row from it becomes available.
`tp_dec_next` retrieves validated rows until TP_AGAIN; after an end frame it
returns TP_DONE. The CLI additionally checks EOF immediately after end.

For a known frame offset and externally recorded counters, `tp_dec_init_at`
initializes a decoder with the expected index and preceding row count.
Decode that frame normally. This checks the target's CRC and counters but
cannot check an omitted prefix's schema, timestamp or continuity. No run
or XOR window crosses frames. Seek work is bounded by one frame, not one
sample; the stream does not embed an index or guarantee constant row access.

Each state belongs to one stream/thread. There is no shared mutable state.
Library functions return explicit status codes; the CLI prints errors and
removes newly created partial output on ordinary failures. Power loss may
leave partial output. Caller buffers must not alias state or each other.

## Prior art

- Tuomas Pelkonen et al., *Gorilla: A Fast, Scalable, In-Memory Time Series
  Database*, PVLDB 8(12), 2015, DOI
  <https://doi.org/10.14778/2824032.2824078>. Delta-of-delta timestamps and
  previous-value XOR windows are established techniques.
- Panagiotis Liakos, Katia Papakonstantinopoulou and Yannis Kotidis,
  *Chimp: Efficient Lossless Floating Point Compression for Time Series
  Databases*, PVLDB 15(11), 2022, DOI
  <https://doi.org/10.14778/3551793.3551852>.
  Paper: <https://www.vldb.org/pvldb/vol15/p3058-liakos.pdf>.

The engineering contribution is a bounded, typed, multi-channel C99 API and
specified wire format integrating these known ideas with integer groups,
explicit raw escapes, CRC32 and reproducible measurements.
