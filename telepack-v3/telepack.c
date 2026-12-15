#include "telepack.h"
#include <string.h>
#if defined(__aarch64__) && defined(__ARM_FEATURE_CRC32) && !defined(TP_PORTABLE_CRC)
#include <arm_acle.h>
#define TP_ARM_CRC 1
#endif

enum { RAW, PREDICT, CONSTANT, RUNS, CLOCK, XOR_GROUP, CACHE_XOR };

#ifdef TP_STATS
tp_stats_t tp_stats;
#define STAT(x) (x)
#else
#define STAT(x) ((void)0)
#endif

typedef char tp_double_width[(sizeof(double) == 8) ? 1 : -1];
typedef char tp_float_width[(sizeof(float) == 4) ? 1 : -1];

static uint64_t load_le(const uint8_t *p, unsigned bytes) {
    uint64_t v = 0;
    unsigned i;
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    if (bytes == 8) { memcpy(&v, p, 8); return v; }
    if (bytes == 4) { uint32_t x; memcpy(&x, p, 4); return x; }
    if (bytes == 2) { uint16_t x; memcpy(&x, p, 2); return x; }
#endif
    for (i = 0; i < bytes; ++i) v |= (uint64_t)p[i] << (8 * i);
    return v;
}
static void store_le(uint8_t *p, uint64_t v, unsigned bytes) {
    unsigned i;
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    if (bytes == 8) { memcpy(p, &v, 8); return; }
    if (bytes == 4) { uint32_t x = (uint32_t)v; memcpy(p, &x, 4); return; }
    if (bytes == 2) { uint16_t x = (uint16_t)v; memcpy(p, &x, 2); return; }
#endif
    for (i = 0; i < bytes; ++i) { p[i] = (uint8_t)v; v >>= 8; }
}
static unsigned width(uint8_t type) {
    return type >= TP_U64_TS && type <= TP_F64 ? 8 :
           type == TP_F32 ? 4 : type == TP_BOOL_PACK ? 1 : 0;
}
static int schema_valid(const tp_schema_t *s) {
    unsigned i;
    if (!s || !s->count || s->count > TP_CHANNELS) return 0;
    for (i = 0; i < s->count; ++i) if (!width(s->type[i])) return 0;
    return 1;
}
static int value_valid(unsigned type, uint64_t value) {
    return (type != TP_F32 || value <= UINT32_MAX) &&
           (type != TP_BOOL_PACK || value <= 1);
}
int tp_row_size(const tp_schema_t *s, size_t *bytes) {
    unsigned i;
    if (!bytes) return TP_EINVAL;
    *bytes = 0;
    if (!schema_valid(s)) return TP_EINVAL;
    for (i = 0; i < s->count; ++i) *bytes += width(s->type[i]);
    return TP_OK;
}
int tp_row_unpack(const tp_schema_t *s, const uint8_t *in, size_t size, uint64_t *row) {
    size_t bytes;
    unsigned i, n;
    if (!in || !row || tp_row_size(s, &bytes) || size < bytes) return TP_EINVAL;
    for (i = 0; i < s->count; ++i) {
        n = width(s->type[i]); row[i] = load_le(in, n); in += n;
        if (!value_valid(s->type[i], row[i])) return TP_EINVAL;
    }
    return TP_OK;
}
int tp_row_pack(const tp_schema_t *s, const uint64_t *row, uint8_t *out, size_t size) {
    size_t bytes;
    unsigned i, n;
    if (!out || !row || tp_row_size(s, &bytes) || size < bytes) return TP_EINVAL;
    for (i = 0; i < s->count; ++i)
        if (!value_valid(s->type[i], row[i])) return TP_EINVAL;
    for (i = 0; i < s->count; ++i) {
        n = width(s->type[i]); store_le(out, row[i], n); out += n;
    }
    return TP_OK;
}

void tp_crc_init(tp_crc_t *s) {
    unsigned i, j;
    for (i = 0; i < 256; ++i) {
        uint32_t v = i;
        for (j = 0; j < 8; ++j) v = (v >> 1) ^ (UINT32_C(0xedb88320) & (0u - (v & 1u)));
        s->table[0][i] = v;
    }
    for (j = 1; j < 4; ++j)
        for (i = 0; i < 256; ++i) {
            uint32_t v = s->table[j - 1][i];
            s->table[j][i] = (v >> 8) ^ s->table[0][v & 255];
        }
}
static uint32_t crc_update(const tp_crc_t *s, uint32_t crc, const uint8_t *p, size_t n) {
#ifdef TP_ARM_CRC
    while (n >= 32) {
        crc = __crc32d(crc, load_le(p, 8));
        crc = __crc32d(crc, load_le(p + 8, 8));
        crc = __crc32d(crc, load_le(p + 16, 8));
        crc = __crc32d(crc, load_le(p + 24, 8));
        p += 32; n -= 32;
    }
    while (n >= 8) { crc = __crc32d(crc, load_le(p, 8)); p += 8; n -= 8; }
#endif
    while (n >= 4) {
        crc ^= (uint32_t)load_le(p, 4);
        crc = s->table[3][crc & 255] ^ s->table[2][(crc >> 8) & 255] ^
              s->table[1][(crc >> 16) & 255] ^ s->table[0][crc >> 24];
        p += 4; n -= 4;
    }
    while (n--) crc = (crc >> 8) ^ s->table[0][(crc ^ *p++) & 255];
    return crc;
}
uint32_t tp_crc32(const tp_crc_t *s, const void *p, size_t n) {
    return crc_update(s, UINT32_MAX, (const uint8_t *)p, n) ^ UINT32_MAX;
}
static uint32_t frame_crc(const tp_crc_t *s, const uint8_t *p, size_t n) {
    uint32_t crc = crc_update(s, UINT32_MAX, p, 32);
    return crc_update(s, crc, p + 36, n - 36) ^ UINT32_MAX;
}

typedef struct {
    uint8_t *out;
    const uint8_t *in;
    size_t size, position;
    uint64_t word;
    unsigned bits, failed;
} Bits;

static uint64_t mask(unsigned n) {
    return n == 64 ? UINT64_MAX : (UINT64_C(1) << n) - 1;
}
/* All callers supply values already clipped to n bits. */
static inline void put_bits(Bits *b, uint64_t value, unsigned n) {
    unsigned bits = b->bits + n;
    b->word |= value << b->bits;
    if (bits >= 64) {
        if (b->size - b->position < 8) { b->failed = 1; return; }
        store_le(b->out + b->position, b->word, 8);
        b->position += 8;
        b->word = b->bits ? value >> (64 - b->bits) : 0;
        bits -= 64;
    }
    b->bits = bits;
}
static size_t finish_bits(Bits *b) {
    unsigned bytes = (b->bits + 7) / 8;
    if (b->failed || b->size - b->position < bytes) return SIZE_MAX;
    store_le(b->out + b->position, b->word, bytes);
    return b->position + bytes;
}
static inline uint64_t get_bits(Bits *b, unsigned n) {
    uint64_t value = b->word;
    if (b->bits < n) {
        size_t bytes = b->size - b->position;
        unsigned take = n - b->bits;
        if (bytes > 8) bytes = 8;
        if (bytes * 8 < take) { b->failed = 1; return 0; }
        b->word = load_le(b->in + b->position, (unsigned)bytes);
        b->position += bytes;
        value |= b->word << b->bits;
        b->bits = (unsigned)bytes * 8;
        b->word = take == 64 ? 0 : b->word >> take;
        b->bits -= take;
    } else {
        b->word = n == 64 ? 0 : b->word >> n;
        b->bits -= n;
    }
    return value & mask(n);
}
static int read_finished(const Bits *b) {
    return !b->failed && b->position == b->size && b->bits < 8 && !b->word;
}
static unsigned bit_width(uint64_t v) {
#if defined(__GNUC__) || defined(__clang__)
    return v ? 64u - (unsigned)__builtin_clzll(v) : 0;
#else
    unsigned n = 0;
    while (v) { ++n; v >>= 1; }
    return n;
#endif
}
static unsigned trailing(uint64_t v) {
#if defined(__GNUC__) || defined(__clang__)
    return (unsigned)__builtin_ctzll(v);
#else
    unsigned n = 0;
    while (!(v & 1)) { ++n; v >>= 1; }
    return n;
#endif
}
static uint64_t zigzag(uint64_t v) { return (v << 1) ^ (UINT64_C(0) - (v >> 63)); }
static uint64_t unzigzag(uint64_t v) { return (v >> 1) ^ (UINT64_C(0) - (v & 1)); }

static void put_bucket(Bits *b, uint64_t z) {
    unsigned n, ones;
    if (!z) { put_bits(b, 0, 1); return; }
    if (z < 128) { n = 7; ones = 1; }
    else if (z < 512) { n = 9; ones = 2; }
    else if (z < 4096) { n = 12; ones = 3; }
    else if (z <= UINT32_MAX) { n = 32; ones = 4; }
    else { n = 64; ones = 5; }
    put_bits(b, mask(ones), ones + (ones < 5));
    put_bits(b, z, n);
}
static uint64_t get_bucket(Bits *b) {
    static const unsigned widths[5] = {7, 9, 12, 32, 64};
    static const uint64_t minimum[5] = {1, 128, 512, 4096, UINT64_C(4294967296)};
    unsigned ones = 0;
    uint64_t z;
    while (ones < 5 && get_bits(b, 1)) ++ones;
    if (!ones) return 0;
    z = get_bits(b, widths[ones - 1]);
    if (z < minimum[ones - 1]) b->failed = 1;
    return z;
}

static void put_fixed(Bits *restrict b, const uint64_t *restrict v, unsigned count, unsigned w) {
    unsigned i = 0;
    if (!w) return;
    if (w <= 16) {
        for (; i + 4 <= count; i += 4) {
            uint64_t a = v[i] | (v[i + 1] << w);
            uint64_t c = v[i + 2] | (v[i + 3] << w);
            put_bits(b, a | (c << (2 * w)), 4 * w);
        }
    } else if (w <= 32) {
        for (; i + 2 <= count; i += 2)
            put_bits(b, v[i] | (v[i + 1] << w), 2 * w);
    }
    for (; i < count; ++i) put_bits(b, v[i], w);
}
static void get_fixed(Bits *restrict b, uint64_t *restrict v, unsigned count, unsigned w) {
    uint64_t m = mask(w);
    unsigned i = 0;
    if (!w) { memset(v, 0, count * sizeof(*v)); return; }
    if (w <= 16) {
        for (; i + 4 <= count; i += 4) {
            uint64_t z = get_bits(b, 4 * w);
            v[i] = z & m; v[i + 1] = (z >> w) & m;
            v[i + 2] = (z >> (2 * w)) & m; v[i + 3] = z >> (3 * w);
        }
    } else if (w <= 32) {
        for (; i + 2 <= count; i += 2) {
            uint64_t z = get_bits(b, 2 * w);
            v[i] = z & m; v[i + 1] = z >> w;
        }
    }
    for (; i < count; ++i) v[i] = get_bits(b, w);
}

static size_t encode_column(unsigned type, const uint64_t *restrict v, unsigned rows,
                            uint8_t *restrict out, size_t capacity, uint64_t *restrict lanes) {
    Bits b = {out, NULL, capacity, 0, 0, 0, 0};
    unsigned i;
    if (type == TP_BOOL_PACK) {
        put_fixed(&b, v, rows, 1);
    } else if (type == TP_U64_TS) {
        uint64_t delta = 0;
        put_bits(&b, v[0], 64);
        if (rows > 1) { delta = v[1] - v[0]; put_bits(&b, delta, 64); }
        for (i = 2; i < rows; ++i) {
            uint64_t next = v[i] - v[i - 1];
            put_bucket(&b, zigzag(next - delta)); delta = next;
        }
    } else if (type == TP_I64) {
        put_bits(&b, v[0], 64);
        for (i = 1; i < rows; i += 32) {
            unsigned end = rows - i < 32 ? rows : i + 32, j, bits;
            uint64_t combined = 0;
            for (j = i; j < end; ++j) {
                lanes[j-i] = zigzag(v[j] - v[j - 1]);
                combined |= lanes[j-i];
            }
            bits = bit_width(combined);
            put_bits(&b, bits, 8);
            put_fixed(&b, lanes, end - i, bits);
        }
    } else {
        unsigned word = type == TP_F32 ? 32 : 64, field = word == 32 ? 5 : 6;
        unsigned old_lead = 0, old_tail = 0, defined = 0;
        put_bits(&b, v[0], word);
        for (i = 1; i < rows; ++i) {
            uint64_t x = v[i] ^ v[i - 1];
            unsigned lead, tail, useful, old_width;
            if (!x) { put_bits(&b, 0, 1); continue; }
            put_bits(&b, 1, 1);
            lead = word - bit_width(x); tail = trailing(x);
            useful = word - lead - tail; old_width = word - old_lead - old_tail;
            if (defined && lead >= old_lead && tail >= old_tail &&
                old_width <= useful + 2 * field) {
                put_bits(&b, 0, 1); put_bits(&b, x >> old_tail, old_width);
            } else {
                put_bits(&b, 1, 1); put_bits(&b, lead, field);
                put_bits(&b, useful - 1, field); put_bits(&b, x >> tail, useful);
                old_lead = lead; old_tail = tail; defined = 1;
            }
        }
    }
    return finish_bits(&b);
}

static int decode_column(unsigned type, uint64_t *restrict v, unsigned rows,
                         const uint8_t *restrict in, size_t size) {
    Bits b = {NULL, in, size, 0, 0, 0, 0};
    unsigned i;
    if (type == TP_BOOL_PACK) {
        get_fixed(&b, v, rows, 1);
    } else if (type == TP_U64_TS) {
        uint64_t delta = 0;
        v[0] = get_bits(&b, 64);
        if (rows > 1) { delta = get_bits(&b, 64); v[1] = v[0] + delta; }
        for (i = 2; i < rows; ++i) {
            delta += unzigzag(get_bucket(&b)); v[i] = v[i - 1] + delta;
        }
    } else if (type == TP_I64) {
        v[0] = get_bits(&b, 64);
        for (i = 1; i < rows; i += 32) {
            unsigned end = rows - i < 32 ? rows : i + 32, j;
            unsigned bits = (unsigned)get_bits(&b, 8);
            uint64_t combined = 0;
            if (bits > 64) return TP_EFORMAT;
            get_fixed(&b, v + i, end - i, bits);
            for (j = i; j < end; ++j) {
                uint64_t z = v[j];
                combined |= z; v[j] = v[j - 1] + unzigzag(z);
            }
            if (bit_width(combined) != bits) return TP_EFORMAT;
        }
    } else {
        unsigned word = type == TP_F32 ? 32 : 64, field = word == 32 ? 5 : 6;
        unsigned lead = 0, useful = 0, tail = 0;
        v[0] = get_bits(&b, word);
        for (i = 1; i < rows; ++i) {
            uint64_t x;
            unsigned fresh;
            if (!get_bits(&b, 1)) { v[i] = v[i - 1]; continue; }
            fresh = (unsigned)get_bits(&b, 1);
            if (fresh) {
                lead = (unsigned)get_bits(&b, field);
                useful = (unsigned)get_bits(&b, field) + 1;
                if (lead + useful > word) return TP_EFORMAT;
                tail = word - lead - useful;
            } else if (!useful) return TP_EFORMAT;
            x = get_bits(&b, useful);
            if (!x || (fresh && (!(x & 1) || bit_width(x) != useful))) return TP_EFORMAT;
            v[i] = v[i - 1] ^ (x << tail);
        }
    }
    return read_finished(&b) ? TP_OK : TP_EFORMAT;
}

/* One XOR window per group, with the sign changes in a separate control mask.
   The previous group's last value is the anchor for all lanes in this group. */
static size_t pack_xor(const uint64_t *restrict v, unsigned rows, unsigned word,
                       uint8_t *restrict out, size_t cap, uint64_t *restrict lanes,
                       size_t *restrict first_group_bits) {
    Bits b = {out, NULL, cap, 0, 0, 0, 0};
    unsigned i, j, sign = word - 1;
    uint64_t magnitude = mask(sign);
    put_bits(&b, v[0], word);
    for (i = 1; i < rows; i += 32) {
        unsigned k = rows - i < 32 ? rows - i : 32;
        uint64_t anchor = v[i - 1], combined = 0, changes = 0;
        unsigned tail, bits;
        for (j = 0; j < k; ++j) {
            lanes[j] = v[i + j] ^ anchor;
            combined |= lanes[j];
        }
        if (combined >> sign) {
            for (j = 0; j < k; ++j) changes |= (lanes[j] >> sign) << j;
        }
        combined &= magnitude;
        tail = combined ? trailing(combined) : 0;
        bits = bit_width(combined) - tail;
        if (i == 1) *first_group_bits = word + 13 + (changes ? k : 0) + (size_t)k * bits;
        put_bits(&b, tail | (bits << 6) | ((uint64_t)(changes != 0) << 12), 13);
        if (changes) put_bits(&b, changes, k);
        for (j = 0; j < k; ++j) lanes[j] = (lanes[j] & magnitude) >> tail;
        put_fixed(&b, lanes, k, bits);
        if (b.failed) return SIZE_MAX;
    }
    return finish_bits(&b);
}
static int unpack_xor(uint64_t *restrict v, unsigned rows, unsigned word,
                      const uint8_t *restrict in, size_t size) {
    Bits b = {NULL, in, size, 0, 0, 0, 0};
    unsigned i, j, sign = word - 1;
    v[0] = get_bits(&b, word);
    for (i = 1; i < rows; i += 32) {
        unsigned k = rows - i < 32 ? rows - i : 32;
        unsigned tag = (unsigned)get_bits(&b, 13);
        unsigned tail = tag & 63, bits = (tag >> 6) & 63;
        uint64_t anchor = v[i - 1], changes = 0, combined = 0;
        if (tail + bits > sign || (!bits && tail)) return TP_EFORMAT;
        if (tag >> 12) {
            changes = get_bits(&b, k);
            if (!changes) return TP_EFORMAT;
        }
        get_fixed(&b, v + i, k, bits);
        for (j = 0; j < k; ++j) {
            uint64_t z = v[i + j];
            combined |= z;
            v[i + j] = anchor ^ (z << tail) ^ (((changes >> j) & 1) << sign);
        }
        if (bits && (!(combined & 1) || bit_width(combined) != bits)) return TP_EFORMAT;
    }
    return read_finished(&b) ? TP_OK : TP_EFORMAT;
}

/* Mode 6: per-value XOR against the previous 16 samples, including repeats.
   The ring is frame-local stack state, so frames remain independently decodable.
   Tags: 0 hit, 1 XOR against a ring slot with exact trailing zeros,
   2 XOR against the previous value reusing the last lead bucket, 3 new lead bucket. */
static const uint8_t lead_bits[8] = {0, 8, 12, 16, 18, 20, 22, 24};
static const uint8_t lead_round[65] = {
    0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6,
    7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7,
    7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7
};
static const uint8_t lead_floor[65] = {
    0, 0, 0, 0, 0, 0, 0, 0, 8, 8, 8, 8, 12, 12, 12, 12, 16, 16, 18, 18, 20, 20, 22, 22,
    24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24,
    24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24, 24
};
static size_t pack_cache(const uint64_t *restrict v, unsigned rows, unsigned word,
                         uint8_t *restrict out, size_t cap, size_t probe_bits) {
    Bits b = {out, NULL, cap, 0, 0, 0, 0};
    uint64_t ring[16];
    unsigned i, s, prev = 0;
    const unsigned field = word == 64 ? 6 : 5, probe = rows - 1 < 32 ? rows - 1 : 32;
    /* Padding with slot 0 permits a full scan even during warm-up. A tie
       always selects the lowest slot, so padding cannot be referenced. */
    for (s = 0; s < 16; ++s) ring[s] = v[0];
    put_bits(&b, v[0], word);
    for (i = 1; i < rows; ++i) {
        const uint64_t value = v[i];
        unsigned hits = 0;
        for (s = 0; s < 16; ++s) hits |= (unsigned)(ring[s] == value) << s;
        if (hits) {
            put_bits(&b, (uint64_t)trailing(hits) << 2, 6);
        } else {
            /* Exhaustive, branch-free slot costs; ties keep the lowest slot. */
            const uint64_t x = value ^ v[i - 1];
            unsigned cost[16], least = 255, found = 0, slot, tail, code, slot_code;
            unsigned reuse, fresh, use_reuse, use_slot, header_bits, payload_bits;
            uint64_t y, header, payload;
            for (s = 0; s < 16; ++s) {
                uint64_t z = value ^ ring[s];
                unsigned t = trailing(z), none = 0u - (unsigned)(t == 0);
                unsigned kept = word - lead_floor[word - bit_width(z)] - t;
                cost[s] = (kept & ~none) | (255u & none);
            }
            for (s = 0; s < 16; ++s) least = cost[s] < least ? cost[s] : least;
            for (s = 0; s < 16; ++s) found |= (unsigned)(cost[s] == least) << s;
            slot = trailing(found); y = value ^ ring[slot]; tail = trailing(y);
            slot_code = lead_round[word - bit_width(y)];
            code = lead_round[word - bit_width(x)];
            fresh = 5 + word - lead_bits[code];
            reuse = word - bit_width(x) >= lead_bits[prev] ? 2 + word - lead_bits[prev] : 255;
            use_reuse = reuse <= fresh;
            use_slot = 9 + field + least < (use_reuse ? reuse : fresh);
            header = use_slot ? 1 | (slot << 2) | (slot_code << 6) | ((uint64_t)least << 9) :
                     use_reuse ? 2 : 3 | (code << 2);
            header_bits = use_slot ? 9 + field : use_reuse ? 2 : 5;
            payload = use_slot ? y >> tail : x;
            payload_bits = use_slot ? least : use_reuse ? word - lead_bits[prev] : word - lead_bits[code];
            put_bits(&b, header, header_bits); put_bits(&b, payload, payload_bits);
            prev = use_slot ? slot_code : use_reuse ? prev : code;
        }
        ring[i & 15] = value;
        if (b.failed || (i == probe && (b.position * 8 + b.bits) >= probe_bits)) return SIZE_MAX;
    }
    return finish_bits(&b);
}
static int unpack_cache(uint64_t *restrict v, unsigned rows, unsigned word,
                        const uint8_t *restrict in, size_t size) {
    Bits b = {NULL, in, size, 0, 0, 0, 0};
    uint64_t ring[16];
    unsigned i, prev = 0, field = word == 64 ? 6 : 5;
    v[0] = ring[0] = get_bits(&b, word);
    for (i = 1; i < rows; ++i) {
        unsigned tag = (unsigned)get_bits(&b, 2);
        uint64_t x, value;
        if (!tag) {
            unsigned slot = (unsigned)get_bits(&b, 4);
            if (slot >= i) return TP_EFORMAT;
            value = ring[slot];
            STAT((++tp_stats.tags[0], tp_stats.tag_bits[0] += 6));
        } else if (tag == 1) {
            uint64_t z = get_bits(&b, 7 + field);
            unsigned slot = (unsigned)(z & 15), code = (unsigned)(z >> 4) & 7;
            unsigned center = (unsigned)(z >> 7), lead = lead_bits[code];
            if (slot >= i || !center || lead + center >= word) return TP_EFORMAT;
            x = get_bits(&b, center);
            if (!(x & 1)) return TP_EFORMAT;
            x <<= word - lead - center;
            if (lead_round[word - bit_width(x)] != code) return TP_EFORMAT;
            value = ring[slot] ^ x; prev = code;
            STAT((++tp_stats.tags[1], tp_stats.tag_bits[1] += 9 + field + center));
        } else if (tag == 2) {
            x = get_bits(&b, word - lead_bits[prev]);
            if (!x) return TP_EFORMAT;
            value = v[i - 1] ^ x;
            STAT((++tp_stats.tags[2], tp_stats.tag_bits[2] += 2 + word - lead_bits[prev]));
        } else {
            unsigned code = (unsigned)get_bits(&b, 3);
            x = get_bits(&b, word - lead_bits[code]);
            if (!x || lead_round[word - bit_width(x)] != code) return TP_EFORMAT;
            value = v[i - 1] ^ x; prev = code;
            STAT((++tp_stats.tags[3], tp_stats.tag_bits[3] += 5 + word - lead_bits[code]));
        }
        v[i] = ring[i & 15] = value;
    }
    return read_finished(&b) ? TP_OK : TP_EFORMAT;
}

static size_t pack_runs(unsigned type, const uint64_t *restrict v, unsigned rows,
                        uint8_t *restrict out, size_t cap) {
    unsigned i = 0, n = width((uint8_t)type);
    size_t pos = n;
    store_le(out, v[0], n);
    while (i < rows) {
        unsigned start = i++;
        uint64_t z;
        while (i < rows && v[i] == v[start]) ++i;
        if (pos >= cap) return SIZE_MAX;
        out[pos++] = (uint8_t)(i - start - 1);
        if (i == rows || type == TP_BOOL_PACK) continue;
        z = v[i] - v[start];
        if (type == TP_I64) z = zigzag(z);
        do {
            if (pos >= cap) return SIZE_MAX;
            out[pos++] = (uint8_t)((z & 127) | (z > 127 ? 128 : 0));
            z >>= 7;
        } while (z);
    }
    return pos;
}
static int unpack_runs(unsigned type, uint64_t *restrict v, unsigned rows,
                       const uint8_t *restrict in, size_t size) {
    unsigned i = 0, n = width((uint8_t)type);
    size_t pos = n;
    uint64_t value;
    if ((type != TP_U64_TS && type != TP_I64 && type != TP_BOOL_PACK) || size <= n)
        return TP_EFORMAT;
    value = load_le(in, n);
    if (!value_valid(type, value)) return TP_EFORMAT;
    while (i < rows) {
        unsigned end, shift = 0, byte;
        uint64_t z = 0;
        if (pos == size) return TP_EFORMAT;
        end = i + in[pos++] + 1;
        if (end > rows) return TP_EFORMAT;
        while (i < end) v[i++] = value;
        if (i == rows) break;
        if (type == TP_BOOL_PACK) { value ^= 1; continue; }
        do {
            if (pos == size) return TP_EFORMAT;
            byte = in[pos++];
            if (shift == 63 && byte > 1) return TP_EFORMAT;
            z |= (uint64_t)(byte & 127) << shift;
            shift += 7;
        } while (byte & 128);
        if (!byte) return TP_EFORMAT;
        value += type == TP_I64 ? unzigzag(z) : z;
    }
    return pos == size ? TP_OK : TP_EFORMAT;
}

/* Range of unsigned intervals, not DoD. A regular clock needs no lanes. */
static size_t pack_clock(const uint64_t *restrict v, unsigned rows,
                         uint8_t *restrict out, size_t cap, uint64_t *restrict lanes) {
    Bits b = {out, NULL, cap, 0, 0, 0, 0};
    uint64_t low = UINT64_MAX, high = 0;
    unsigned i, bits;
    for (i = 1; i < rows; ++i) {
        uint64_t d = v[i] - v[i-1];
        if (low > d) low = d;
        if (high < d) high = d;
        lanes[i-1] = d;
    }
    bits = bit_width(high - low);
    if (17 + ((rows - 1) * bits + 7) / 8 >= cap) return SIZE_MAX;
    put_bits(&b, v[0], 64); put_bits(&b, low, 64); put_bits(&b, bits, 8);
    if (bits) {
        for (i = 0; i < rows - 1; ++i) lanes[i] -= low;
        put_fixed(&b, lanes, rows - 1, bits);
    }
    return finish_bits(&b);
}
static int unpack_clock(uint64_t *restrict v, unsigned rows, const uint8_t *restrict in, size_t size) {
    Bits b = {NULL, in, size, 0, 0, 0, 0};
    uint64_t low, combined = 0, minimum = UINT64_MAX;
    unsigned bits, i;
    if (rows < 2 || size < 17) return TP_EFORMAT;
    v[0] = get_bits(&b, 64); low = get_bits(&b, 64); bits = (unsigned)get_bits(&b, 8);
    if (bits > 64) return TP_EFORMAT;
    get_fixed(&b, v + 1, rows - 1, bits);
    for (i = 1; i < rows; ++i) {
        uint64_t z = v[i];
        if (z > UINT64_MAX - low) return TP_EFORMAT;
        if (minimum > z) minimum = z;
        combined |= z;
        v[i] = v[i-1] + (low + z);
    }
    return !minimum && bit_width(combined) == bits && read_finished(&b) ? TP_OK : TP_EFORMAT;
}

static size_t best_column(tp_enc_t *s, unsigned type, const uint64_t *v,
                          uint8_t *out, size_t raw, unsigned *mode) {
    unsigned rows = s->rows, i, n = width((uint8_t)type), changes = 0;
    size_t size = raw, alt;
    *mode = RAW;
    if (rows < 2) return raw;
    for (i = 1; i < rows; ++i) changes += v[i] != v[i-1];
    if (!changes) { *mode = CONSTANT; store_le(out, v[0], n); return n; }
    if (type == TP_F32 || type == TP_F64) {
        if (changes * 8 >= rows) {
            size_t probe = SIZE_MAX;
            alt = pack_xor(v, rows, n * 8, out, raw, s->lanes, &probe);
            if (alt < raw) { size = alt; *mode = XOR_GROUP; }
#ifdef TP_NO_PROBE
            probe = SIZE_MAX;
#endif
            alt = pack_cache(v, rows, n * 8, s->candidate, size, probe);
            if (alt < size) { memcpy(out, s->candidate, alt); size = alt; *mode = CACHE_XOR; }
            return size;
        }
    } else {
        if (changes * 8 < rows) {
            alt = pack_runs(type, v, rows, out, raw);
            if (alt < raw) { size = alt; *mode = RUNS; }
        }
        if (type == TP_U64_TS) {
            alt = pack_clock(v, rows, s->candidate, size, s->lanes);
            if (alt < size) {
                memcpy(out, s->candidate, alt); size = alt; *mode = CLOCK;
                if (size == 17) return size;
            }
        }
    }
    alt = encode_column(type, v, rows, s->candidate, size, s->lanes);
    if (alt < size) { memcpy(out, s->candidate, alt); size = alt; *mode = PREDICT; }
    return size;
}

int tp_enc_init(tp_enc_t *s, const tp_schema_t *schema, unsigned target) {
    if (!s || !schema_valid(schema) || !target || target > TP_ROWS) return TP_EINVAL;
    memset(s, 0, sizeof(*s)); s->schema = *schema;
    s->capacity = (uint16_t)(target < TP_CELLS / schema->count ? target : TP_CELLS / schema->count);
    tp_crc_init(&s->crc); s->initialized = 1;
    return TP_OK;
}
int tp_enc_push(tp_enc_t *s, const uint64_t *row) {
    unsigned c;
    if (!s || !row || !s->initialized || s->ended) return TP_ESTATE;
    if (s->rows == s->capacity) return TP_FULL;
    if (s->total_rows == UINT64_MAX) return TP_EORDER;
    for (c = 0; c < s->schema.count; ++c) {
        unsigned type = s->schema.type[c];
        if (!value_valid(type, row[c])) return TP_EINVAL;
        if (type == TP_U64_TS && s->total_rows && row[c] < s->last_ts[c]) return TP_EORDER;
    }
    for (c = 0; c < s->schema.count; ++c) {
        s->cells[c * s->capacity + s->rows] = row[c];
        if (s->schema.type[c] == TP_U64_TS) s->last_ts[c] = row[c];
    }
    ++s->rows; ++s->total_rows;
    return TP_OK;
}
int tp_enc_batch(tp_enc_t *restrict s, const uint8_t *restrict input, size_t size) {
    size_t stride, count, offset = 0;
    unsigned c, i;
    if (!s || !s->initialized || s->ended || s->rows) return TP_ESTATE;
    if (!input || !size || tp_row_size(&s->schema, &stride) || size % stride) return TP_EINVAL;
    count = size / stride;
    if (count > s->capacity) return TP_FULL;
    if (count > UINT64_MAX - s->total_rows) return TP_EORDER;
    for (c = 0; c < s->schema.count; ++c) {
        unsigned type = s->schema.type[c], n = width((uint8_t)type);
        const uint8_t *p = input + offset;
        uint64_t *v = s->cells + c * s->capacity;
        if (n == 8) {
            for (i = 0; i < count; ++i) v[i] = load_le(p + i * stride, 8);
            if (type == TP_U64_TS) {
                if (s->total_rows && v[0] < s->last_ts[c]) return TP_EORDER;
                for (i = 1; i < count; ++i) if (v[i] < v[i-1]) return TP_EORDER;
            }
        } else if (n == 4) {
            for (i = 0; i < count; ++i) v[i] = load_le(p + i * stride, 4);
        } else {
            unsigned flags = 0;
            for (i = 0; i < count; ++i) { v[i] = p[i * stride]; flags |= (unsigned)v[i]; }
            if (flags > 1) return TP_EINVAL;
        }
        offset += n;
    }
    for (c = 0; c < s->schema.count; ++c)
        if (s->schema.type[c] == TP_U64_TS) s->last_ts[c] = s->cells[c * s->capacity + count - 1];
    s->rows = (uint16_t)count; s->total_rows += count;
    return TP_OK;
}
static void header(tp_enc_t *s, uint8_t *out, unsigned end, size_t payload) {
    size_t bytes = 40 + s->schema.count;
    memset(out, 0, bytes);
    memcpy(out, "TPK3", 4); out[4] = 3; out[5] = (uint8_t)end;
    out[6] = s->schema.count; out[7] = (uint8_t)bytes;
    out[10] = 1; /* Sample-window revision; reject incompatible experimental FIFO streams. */
    store_le(out + 8, end ? 0 : s->rows, 2);
    store_le(out + 12, payload, 4); store_le(out + 16, s->frames, 8);
    store_le(out + 24, s->total_rows - (end ? 0 : s->rows), 8);
    memcpy(out + 40, s->schema.type, s->schema.count);
    store_le(out + 32, frame_crc(&s->crc, out, bytes + payload), 4);
}
int tp_enc_flush(tp_enc_t *s, uint8_t *out, size_t capacity, size_t *written) {
    size_t row_bytes, bound, position;
    unsigned c;
    if (!written) return TP_EINVAL;
    *written = 0;
    if (!s || !out || !s->initialized || s->ended) return TP_ESTATE;
    if (!s->rows) return TP_AGAIN;
    if (s->frames == UINT64_MAX) return TP_EORDER;
    if (tp_row_size(&s->schema, &row_bytes)) return TP_ESTATE;
    position = 40 + s->schema.count;
    bound = position + 3 * s->schema.count + row_bytes * s->rows;
    if (capacity < bound) return TP_ECAP;
    for (c = 0; c < s->schema.count; ++c) {
        const uint64_t *column = s->cells + c * s->capacity;
        unsigned n = width(s->schema.type[c]), i;
        size_t raw = (size_t)n * s->rows;
        unsigned mode;
        uint8_t *dst = out + position + 3;
        size_t bytes = best_column(s, s->schema.type[c], column, dst, raw, &mode);
        if (mode == RAW) {
            if (n == 8) for (i = 0; i < s->rows; ++i) store_le(dst + i * 8, column[i], 8);
            else if (n == 4) for (i = 0; i < s->rows; ++i) store_le(dst + i * 4, column[i], 4);
            else for (i = 0; i < s->rows; ++i) dst[i] = (uint8_t)column[i];
        }
        out[position] = (uint8_t)mode; store_le(out + position + 1, bytes, 2);
        position += 3 + bytes;
    }
    header(s, out, 0, position - 40 - s->schema.count);
    s->rows = 0; ++s->frames; *written = position;
    return TP_OK;
}
int tp_enc_end(tp_enc_t *s, uint8_t *out, size_t capacity, size_t *written) {
    if (!written) return TP_EINVAL;
    *written = 0;
    if (!s || !out || !s->initialized || s->ended || s->rows) return TP_ESTATE;
    if (capacity < 40u + s->schema.count) return TP_ECAP;
    header(s, out, 1, 0); s->ended = 1; *written = 40 + s->schema.count;
    return TP_OK;
}

int tp_dec_init_at(tp_dec_t *s, uint64_t frame_index, uint64_t preceding_rows) {
    if (!s) return TP_EINVAL;
    if (frame_index > preceding_rows || (!frame_index && preceding_rows) ||
        (frame_index <= UINT64_MAX / TP_ROWS && preceding_rows > frame_index * TP_ROWS))
        return TP_EORDER;
    memset(s, 0, sizeof(*s)); tp_crc_init(&s->crc); s->initialized = 1;
    s->frames = frame_index; s->total_rows = preceding_rows;
    return TP_OK;
}
int tp_dec_init(tp_dec_t *s) { return tp_dec_init_at(s, 0, 0); }
int tp_frame_size(const uint8_t *in, size_t available, size_t *needed) {
    uint64_t payload;
    unsigned rows, channels;
    if (!needed || (!in && available)) return TP_EINVAL;
    *needed = 40;
    if (available < 40) return TP_AGAIN;
    channels = in[6]; rows = (unsigned)load_le(in + 8, 2);
    payload = load_le(in + 12, 4);
    if (memcmp(in, "TPK", 3) || !in[4] || in[4] > 3 || in[3] != '0' + in[4] || in[5] > 1 ||
        !channels || channels > TP_CHANNELS || in[7] != 40 + channels ||
        load_le(in + 10, 2) != (in[4] == 3) || load_le(in + 36, 4) ||
        rows > TP_ROWS || rows > TP_CELLS / channels ||
        (in[5] ? (rows || payload) : (!rows || payload < 3u * channels)) ||
        payload > TP_MAX_FRAME - 40u - channels) return TP_EFORMAT;
    *needed = 40 + channels + (size_t)payload;
    return available < *needed ? TP_AGAIN : TP_OK;
}
static int invalid(tp_dec_t *s, int error) { s->failed = 1; return error; }
int tp_dec_frame(tp_dec_t *s, const uint8_t *in, size_t available, size_t *consumed) {
    size_t bytes, position;
    unsigned rows, c, channels;
    int status;
    if (!consumed) return TP_EINVAL;
    *consumed = 0;
    if (!s || !s->initialized || s->failed || s->ended || s->position < s->rows)
        return TP_ESTATE;
    status = tp_frame_size(in, available, &bytes);
    if (status == TP_AGAIN) return status;
    if (status) return invalid(s, status);
    if (load_le(in + 32, 4) != frame_crc(&s->crc, in, bytes)) return invalid(s, TP_ECRC);
    if (load_le(in + 16, 8) != s->frames || load_le(in + 24, 8) != s->total_rows)
        return invalid(s, TP_EORDER);
    if (s->version && s->version != in[4]) return invalid(s, TP_EFORMAT);
    s->version = in[4];
    channels = in[6]; rows = (unsigned)load_le(in + 8, 2);
    if (s->schema.count && (s->schema.count != channels ||
        memcmp(s->schema.type, in + 40, channels))) return invalid(s, TP_EFORMAT);
    for (c = 0; c < channels; ++c) if (!width(in[40 + c])) return invalid(s, TP_EFORMAT);
    s->schema.count = (uint8_t)channels; memcpy(s->schema.type, in + 40, channels);
    if (in[5]) { s->ended = 1; *consumed = bytes; return TP_DONE; }
    if (s->frames == UINT64_MAX || s->total_rows > UINT64_MAX - rows)
        return invalid(s, TP_EORDER);
    position = 40 + channels;
    for (c = 0; c < channels; ++c) {
        unsigned type = s->schema.type[c], mode, i, n = width((uint8_t)type);
        uint64_t *column = s->cells + c * rows;
        size_t length;
        if (bytes - position < 3) return invalid(s, TP_EFORMAT);
        mode = in[position]; length = (size_t)load_le(in + position + 1, 2); position += 3;
        if (mode > (s->version == 1 ? PREDICT : s->version == 2 ? XOR_GROUP : CACHE_XOR) ||
            length > bytes - position)
            return invalid(s, TP_EFORMAT);
        status = TP_OK;
        if (mode == RAW) {
            if (length != (size_t)n * rows) return invalid(s, TP_EFORMAT);
            if (n == 8) for (i = 0; i < rows; ++i) column[i] = load_le(in + position + i * 8, 8);
            else if (n == 4) for (i = 0; i < rows; ++i) column[i] = load_le(in + position + i * 4, 4);
            else for (i = 0; i < rows; ++i) column[i] = in[position + i];
        } else if (mode == PREDICT) status = decode_column(type, column, rows, in + position, length);
        else if (mode == CONSTANT) {
            uint64_t value;
            if (length != n) return invalid(s, TP_EFORMAT);
            value = load_le(in + position, n);
            for (i = 0; i < rows; ++i) column[i] = value;
        } else if (mode == RUNS) status = unpack_runs(type, column, rows, in + position, length);
        else if (mode == CLOCK && type == TP_U64_TS)
            status = unpack_clock(column, rows, in + position, length);
        else if (mode == XOR_GROUP && (type == TP_F32 || type == TP_F64))
            status = unpack_xor(column, rows, n * 8, in + position, length);
        else if (mode == CACHE_XOR && (type == TP_F32 || type == TP_F64))
            status = unpack_cache(column, rows, n * 8, in + position, length);
        else return invalid(s, TP_EFORMAT);
        STAT((++tp_stats.columns[mode], tp_stats.column_bytes[mode] += 3 + length));
        if (status) return invalid(s, status);
        if (type == TP_BOOL_PACK) {
            for (i = 0; i < rows; ++i) if (column[i] > 1) return invalid(s, TP_EFORMAT);
        } else if (type == TP_U64_TS) {
            if (s->total_rows && column[0] < s->last_ts[c]) return invalid(s, TP_EORDER);
            for (i = 1; i < rows; ++i)
                if (column[i] < column[i-1]) return invalid(s, TP_EORDER);
            s->last_ts[c] = column[rows - 1];
        }
        position += length;
    }
    if (position != bytes) return invalid(s, TP_EFORMAT);
    s->rows = (uint16_t)rows; s->position = 0; s->total_rows += rows; ++s->frames;
    *consumed = bytes;
    return TP_OK;
}
int tp_dec_next(tp_dec_t *s, uint64_t *row) {
    unsigned c;
    if (!s || !row || !s->initialized || s->failed) return TP_ESTATE;
    if (s->position == s->rows) return s->ended ? TP_DONE : TP_AGAIN;
    for (c = 0; c < s->schema.count; ++c) row[c] = s->cells[c * s->rows + s->position];
    ++s->position;
    return TP_OK;
}
int tp_dec_batch(tp_dec_t *restrict s, uint8_t *restrict out, size_t capacity, size_t *written) {
    unsigned i, c, count;
    size_t stride, offset = 0;
    if (!written || !out) return TP_EINVAL;
    *written = 0;
    if (!s || !s->initialized || s->failed) return TP_ESTATE;
    if (s->position == s->rows) return s->ended ? TP_DONE : TP_AGAIN;
    if (tp_row_size(&s->schema, &stride)) return TP_ESTATE;
    count = s->rows - s->position;
    if (capacity < stride * count) return TP_ECAP;
    for (c = 0; c < s->schema.count; ++c) {
        const uint64_t *v = s->cells + c * s->rows + s->position;
        unsigned n = width(s->schema.type[c]);
        uint8_t *p = out + offset;
        if (n == 8) for (i = 0; i < count; ++i) store_le(p + i * stride, v[i], 8);
        else if (n == 4) for (i = 0; i < count; ++i) store_le(p + i * stride, v[i], 4);
        else for (i = 0; i < count; ++i) p[i * stride] = (uint8_t)v[i];
        offset += n;
    }
    s->position = s->rows; *written = count * stride;
    return TP_OK;
}
uint64_t tp_f64_bits(const double *v) { uint64_t b; memcpy(&b, v, 8); return b; }
uint32_t tp_f32_bits(const float *v) { uint32_t b; memcpy(&b, v, 4); return b; }
void tp_f64_from_bits(double *v, uint64_t b) { memcpy(v, &b, 8); }
void tp_f32_from_bits(float *v, uint32_t b) { memcpy(v, &b, 4); }
const char *tp_error(int status) {
    switch (status) {
    case TP_OK: return "ok"; case TP_FULL: return "frame full";
    case TP_DONE: return "stream ended"; case TP_AGAIN: return "more input needed";
    case TP_EINVAL: return "invalid argument or field value"; case TP_ECAP: return "output capacity";
    case TP_ECRC: return "CRC32 mismatch"; case TP_EFORMAT: return "malformed frame";
    case TP_EORDER: return "timestamp or stream sequence violation";
    default: return "invalid stream state";
    }
}
