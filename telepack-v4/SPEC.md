# TPK4 version 4: bounded-memory typed telemetry frames

Status: experimental `telepack-v4` wire specification. TPK4 adds two float
modes (7 and 8), bounded dictionary state and periodic keyframes. Results are kept
separately. This is format and implementation engineering, not a new
timestamp or floating-point compression algorithm.

## Scope and limits

The allocation-free C99 core accepts 1..64 typed channels. Every row has the
same schema; missing values require an explicit validity channel. Floating
values retain their exact IEEE-754 bit patterns, including exception payloads.

The encoder owns 4,096 uint64 cells (32,768 bytes), a private slicing-by-four
CRC32 table, 2,048 bytes each for lane and candidate scratch, a 16,384-byte
dictionary (also present in the decoder), and bounded
bookkeeping in caller-supplied `tp_enc_t`. The decoder
has a separate caller-supplied `tp_dec_t`. Both must be less than 65,536 bytes,
enforced at compile time. No initialization or streaming function allocates.
Output/input frame buffers and row arguments are caller-owned I/O memory, not
included in `sizeof(tp_enc_t)`; their sizes are reported separately.

The configured row target is 1..256. Effective capacity is
`min(target_rows, floor(4096/channel_count))`. Thus 12 channels allow 256 rows,
while 64 channels allow only 64 rows. A 64-channel, 256-row array of uint64
values alone would require 128 KiB and violate the requested state limit.

Keyframes reset the float dictionary; timestamps and stream counters continue.
All modes except decimal use integer bit operations on floats. Decimal requires
strict IEEE binary32 and binary64 operations, round-to-nearest ties-to-even,
no traps and no fast math. The implementation rejects unsupported evaluation
widths at build time and directed rounding at encode or decimal decode (TP_EFP).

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
schema, allowing bounded parsing without an external dictionary.

| Offset | Bytes | Field |
|---:|---:|---|
| 0 | 4 | ASCII `TPK4` (`TPK1`/`TPK2`/`TPK3` accepted by the decoder) |
| 4 | 1 | Version = 4 (1/2/3 for legacy streams); must match the magic digit |
| 5 | 1 | Flags: 0=data, 1=end-of-stream; all other bits forbidden |
| 6 | 1 | Channel count, 1..64 |
| 7 | 1 | Header bytes = 40 + channel count |
| 8 | 2 | Row count; positive for data, zero for end |
| 10 | 2 | TPK4 keyframe = 1 at data indices divisible by 16, 0 otherwise including EOS. TPK3: fixed revision 0 or 1. TPK1/2: 0 |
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
is the original type-specific predictor below. TPK2 adds modes 2..5 and
TPK3 adds mode 6. The decoder accepts `TPK1` (modes 0..1), `TPK2` (modes
0..5) and `TPK3` (modes 0..6); the version must be constant throughout a
stream, including its end marker. The encoder emits only TPK4 (modes 0..5,
7 and 8). Mode 6 is decoded only in TPK3: the unpublished revision 0
advances its ring on misses only; revision 1 advances on every sample.
The decoder rejects changes to the TPK3 revision midstream.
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

### Legacy mode 6: TPK3 revision 1, F32 / F64

`W` is 64 (F64) or 32 (F32); `F` is 6 (F64) or 5 (F32). The column keeps a
ring of 16 W-bit patterns that holds the last 16 samples, including repeats, of
this column within this frame. It is created at the start of each column
record and discarded at its end, so no state crosses frames or channels and
`tp_dec_init_at` seeking is unaffected. Its physical size is 16 x 8 = 128
bytes of stack in the coder, not part of `tp_enc_t` or `tp_dec_t`.

Initialization: write the first value verbatim in W bits; it occupies ring
slot 0; `prev_lead_code = 0`. For each later zero-based sample `i`, read
the two-bit tag and any referenced slot **before** updating the ring.
Valid slots are `0..min(i,16)-1`. After every sample, hit or miss, both
encoder and decoder perform `ring[i mod 16] = value`. Thus a value seen
16 samples ago is eligible, but one last seen 17 samples ago is not.
Equal bit patterns may occupy multiple slots. For example after A through
P, A, Q, the next A hits slot 0, and B has expired.

Leading-zero counts are rounded down to Chimp's eight levels
`{0, 8, 12, 16, 18, 20, 22, 24}` and sent as a 3-bit code.

| Tag | Fields after tag | Meaning |
|---:|---|---|
| 0 | slot (4 bits) | `value = ring[slot]`; requires `slot < min(i,16)` |
| 1 | slot (4), lead code (3), center length `c` (F bits), `c` center bits | `value = ring[slot] XOR (center << t)` with `t = W - lead - c >= 1`; center's low bit must be 1, `c >= 1`, and the code must equal the rounded leading-zero count of the XOR |
| 2 | `W - lead(prev_lead_code)` bits | `value = previous XOR bits`; bits must be nonzero; reuses the last transmitted lead code |
| 3 | lead code (3), `W - lead` bits | `value = previous XOR bits`; bits nonzero and the code canonical; sets `prev_lead_code` |

Tag 1 also sets `prev_lead_code`; tags 0 and 2 leave it unchanged. Final
padding must be zero, as for every bit-packed mode. The decoder does not
require the encoder's choice to be minimal, only well formed.

Legacy v3 reference encoder choice: on a hit, use tag 0
with the lowest matching slot. Otherwise compute the exact cost of tag 2 (if
the residual fits the previous lead window), tag 3, and tag 1 for every slot;
prefer tag 2 over tag 3 on equal cost, and use tag 1 only if strictly
cheaper, with the lowest slot on ties. Gorilla (previous-value windows),
Chimp (rounded leading zeros, trailing-zero case) and Chimp128 (XOR against
the best of recent values, chosen by trailing zeros) are the sources of
these ideas; the exact-match tag and sample-indexed ring are this
implementation's packaging, not a claimed new algorithm.

### Mode 7: lossless decimals with exceptions (F32 / F64)

The payload starts with byte `k` (0..9), byte `e` (0..floor(rows/8)), then
`e` exceptions in strictly increasing row order. Each is an absolute zero-based
row index byte and one raw little-endian 4- or 8-byte field. The remainder is
the exact mode-1 I64 payload below for `rows` numbers: 64-bit literal then
ZigZag deltas in groups of 32. An exception's integer repeats the previous
integer, initially zero. The decoder validates the placeholder and substitutes
the recorded raw pattern. Total cost including column header: 3 + 2 +
e*(1 + field_bytes) + encoded integer bytes. No external table.

The reference encoder probes `m=min(8,rows)` samples at indices
`floor(j*rows/m)`, j=0..m-1. In ascending k, try `scale=10^k`. Reject a
sample if nonfinite, if the absolute input or scaled product is at least
2^52, or if reconstruction differs by even one bit. Multiply in binary64
and round the product to the nearest integer (half away from zero).
Reconstruct by binary64 division of that signed integer by scale, followed
by a binary32 cast only for F32. Compare the integer object representations.
Signed negative zero, nonfinite payloads, subnormals and out-of-range values
are never approximated. The decoder rejects integer magnitude above 2^52.

Prefer the first exact sample fit, otherwise the first with one exception.
For F32 at k>=6, skip an exact candidate if the sampled ZigZag widths exceed
the nonzero sampled XOR magnitude span by more than two bits (use the saved
one-exception candidate if present). Validate **every** value before emitting
the block. Too many exceptions or insufficient space disqualify the candidate.
This is an ALP-inspired transform, not the ALP wire format.

### Mode 8: direct-mapped XOR with keyframes (F32 / F64)

Each float channel `c` uses `2^b` consecutive 64-bit entries starting at
`c << b`, with b = 8, 7, 6, 5 for total channel counts 1..8, 9..16,
17..32, 33..64. The shared allocation never exceeds 2,048 slots. Clear
the dictionary before every keyframe. Slot 0 starts as +0; other slots
are empty. Use zero-extended W-bit patterns. The slot is the upper b bits
of `value * 0x9e3779b97f4a7c15` modulo 2^64. Every float mode, even raw,
inserts **original** samples in order. Collisions overwrite; a hit requires
full bit equality. No chaining or scan. Decoder rejects a slot whose stored
value does not map back to it, including empty nonzero slots.

Start each column's previous pattern at +0. For each row, tag 0 is followed
by the b-bit slot. Tag 1 is followed by a 3-bit rounded lead code from
mode 6, one XOR sign bit and `W-1-lead` low magnitude bits. Compute the
code on the W-1 magnitude bits of the XOR with the previous sample, not
on the full word. Decoder checks the rounded code, recombines the XOR,
and applies it to the previous pattern. Both tags update previous and
dictionary. A missed lookup cannot cause a false match. End padding is zero.

### Encoder policy and packing

One row uses raw. Other equal columns use mode 2. Count adjacent changes:
below one in eight rows, consider mode 3 for non-floats. For floats,
try mode 7 first, then mode 1 for sparse changes or mode 5 for dense
changes if the best size is still above half of raw. Try mode 8 if the
best size still exceeds three quarters of raw. Keep only strictly smaller
candidates. These heuristics bound work but do not guarantee a global
minimum. Non-floats also consider mode 1, and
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

This is a Gorilla-style previous-value window coder. Mode 6 above adds the
Chimp-style codes and a 16-value history.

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
complete data frame and then clears the buffered row count.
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
or XOR window crosses frames, but the TPK4 dictionary does. Start TPK4 at
`floor(target_frame/16)*16` with the keyframe's offset and preceding-row
count. Drain through the target (at most 16 frames including the target).
A direct start at a non-key data frame returns TP_EORDER. Legacy streams
still support a one-frame seek. No index is embedded.

Each state belongs to one stream/thread. There is no shared mutable state.
Library functions return explicit status codes; the CLI prints errors and
removes newly created partial output on ordinary failures. Power loss may
leave partial output. Caller buffers must not alias state or each other.

## Prior art

- Azim Afroozeh, Leonardo X. Kuffo and Peter Boncz, *ALP: Adaptive Lossless floating-Point
  Compression*, SIGMOD 2024, <https://doi.org/10.1145/3626717>.
  Mode 7 borrows decimal scaling with bit-exact verification and exceptions.
- Tuomas Pelkonen et al., *Gorilla: A Fast, Scalable, In-Memory Time Series
  Database*, PVLDB 8(12), 2015, DOI
  <https://doi.org/10.14778/2824032.2824078>. Delta-of-delta timestamps and
  previous-value XOR windows are established techniques.
- Panagiotis Liakos, Katia Papakonstantinopoulou and Yannis Kotidis,
  *Chimp: Efficient Lossless Floating Point Compression for Time Series
  Databases*, PVLDB 15(11), 2022, DOI
  <https://doi.org/10.14778/3551793.3551852>.
  Paper: <https://www.vldb.org/pvldb/vol15/p3058-liakos.pdf>. Chimp's
  rounded leading-zero codes and Chimp128's choice of reference among
  recent values are the direct basis of mode 6.

The engineering contribution is a bounded, typed, multi-channel C99 API and
specified wire format integrating these known ideas with integer groups,
explicit raw escapes, CRC32 and reproducible measurements.
