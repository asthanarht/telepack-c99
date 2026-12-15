#include "telepack.h"
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { ++checks; if (!(x)) { \
    fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 0; } } while (0)
static unsigned long checks;
static tp_enc_t enc;
static tp_dec_t dec;
static uint8_t bytes[TP_MAX_FRAME + 16], copy[TP_MAX_FRAME + 16], scratch[TP_MAX_FRAME];
static uint64_t row[TP_CHANNELS], restored[TP_CHANNELS];
static const uint64_t special[] = {
    0, UINT64_C(0x8000000000000000), UINT64_C(0x7ff0000000000000),
    UINT64_C(0xfff0000000000000), UINT64_C(0x7ff8000012345678),
    UINT64_C(0x7ff0000012345678), 1, UINT64_MAX, UINT64_C(0x000fffffffffffff),
    UINT64_C(0x0010000000000000), UINT64_C(0x7fefffffffffffff)
};
static const uint32_t special32[] = {
    0, UINT32_C(0x80000000), UINT32_C(0x7f800000), UINT32_C(0xff800000),
    UINT32_C(0x7fc12345), UINT32_C(0x7fa12345), 1, UINT32_MAX,
    UINT32_C(0x007fffff), UINT32_C(0x00800000), UINT32_C(0x7f7fffff)
};
static void fixture(const tp_schema_t *schema, unsigned index, uint64_t *v) {
    unsigned c, at = (index / 37) % 11;
    for (c = 0; c < schema->count; ++c) {
        switch (schema->type[c]) {
        case TP_U64_TS: v[c] = (uint64_t)index * 1000 + (index / 39) * 123 + c; break;
        case TP_I64: v[c] = special[index % 11] + c; break;
        case TP_F64: v[c] = special[at] ^ (index % 37 == 36 ? 8u : 0u); break;
        case TP_F32: v[c] = special32[at] ^ (index % 37 == 36 ? 4u : 0u); break;
        default: v[c] = (index / 23) & 1; break;
        }
    }
}
static void repair_crc(uint8_t *p, size_t n) {
    uint32_t crc;
    unsigned i;
    memcpy(scratch, p, 32); memcpy(scratch + 32, p + 36, n - 36);
    crc = tp_crc32(&enc.crc, scratch, n - 4);
    for (i = 0; i < 4; ++i) p[32 + i] = (uint8_t)(crc >> (8 * i));
}
static int drain(const tp_schema_t *schema, unsigned *index) {
    int status;
    while ((status = tp_dec_next(&dec, restored)) == TP_OK) {
        fixture(schema, *index, row);
        CHECK(!memcmp(row, restored, schema->count * sizeof(*row)));
        ++*index;
    }
    CHECK(status == TP_AGAIN);
    return 1;
}
static int roundtrip(unsigned channels, unsigned target, unsigned count, unsigned type) {
    tp_schema_t schema;
    unsigned i, decoded = 0;
    size_t written, consumed, packed;
    memset(&schema, 0, sizeof(schema)); schema.count = (uint8_t)channels;
    for (i = 0; i < channels; ++i) schema.type[i] = (uint8_t)(type ? type : 1 + i % 5);
    CHECK(tp_enc_init(&enc, &schema, target) == TP_OK);
    CHECK(enc.capacity <= TP_ROWS && enc.capacity * channels <= TP_CELLS);
    CHECK(tp_dec_init(&dec) == TP_OK);
    CHECK(tp_row_size(&schema, &packed) == TP_OK);
    for (i = 0; i < count; ++i) {
        fixture(&schema, i, row);
        CHECK(tp_row_pack(&schema, row, scratch, sizeof(scratch)) == TP_OK);
        CHECK(tp_row_unpack(&schema, scratch, packed, restored) == TP_OK);
        CHECK(!memcmp(row, restored, channels * sizeof(*row)));
        CHECK(tp_enc_push(&enc, row) == TP_OK);
        if (enc.rows == enc.capacity || i + 1 == count) {
            CHECK(tp_enc_push(&enc, NULL) == TP_ESTATE);
            if (enc.rows == enc.capacity) CHECK(tp_enc_push(&enc, row) == TP_FULL);
            CHECK(tp_enc_flush(&enc, bytes, 1, &written) == TP_ECAP);
            CHECK(written == 0);
            memset(bytes, 0xa5, sizeof(bytes));
            CHECK(tp_enc_flush(&enc, bytes + 8, TP_MAX_FRAME, &written) == TP_OK);
            CHECK(written <= TP_MAX_FRAME && bytes[0] == 0xa5 && bytes[7] == 0xa5 &&
                  bytes[TP_MAX_FRAME + 8] == 0xa5 && bytes[TP_MAX_FRAME + 15] == 0xa5);
            CHECK(tp_dec_frame(&dec, bytes + 8, written, &consumed) == TP_OK && consumed == written);
            CHECK(tp_dec_frame(&dec, bytes + 8, written, &consumed) == TP_ESTATE);
            CHECK(drain(&schema, &decoded));
        }
    }
    CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &written) == TP_AGAIN);
    CHECK(tp_enc_end(&enc, bytes, 1, &written) == TP_ECAP);
    CHECK(tp_enc_end(&enc, bytes, sizeof(bytes), &written) == TP_OK);
    CHECK(tp_dec_frame(&dec, bytes, written, &consumed) == TP_DONE && consumed == written);
    CHECK(tp_dec_next(&dec, restored) == TP_DONE && decoded == count);
    CHECK(tp_dec_frame(&dec, bytes, written, &consumed) == TP_ESTATE);
    CHECK(tp_enc_end(&enc, bytes, sizeof(bytes), &written) == TP_ESTATE);
    CHECK(tp_enc_push(&enc, row) == TP_ESTATE);
    return 1;
}
static int boundaries(void) {
    tp_schema_t schema = {1, {TP_U64_TS}};
    static const uint64_t times[] = {0, 1, UINT64_MAX - 1, UINT64_MAX - 1, UINT64_MAX};
    static const uint64_t differences[] = {0, 1, 63, 64, 255, 256, 2047, 2048,
                                         UINT64_C(2147483647), UINT64_C(2147483648)};
    uint64_t t = 0, delta = 100;
    size_t n, used;
    unsigned i, j;
    CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
    for (i = 0; i < 5; ++i) { row[0] = times[i]; CHECK(tp_enc_push(&enc, row) == TP_OK); }
    CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK);
    CHECK(tp_dec_init(&dec) == TP_OK);
    CHECK(tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
    for (i = 0; i < 5; ++i) {
        CHECK(tp_dec_next(&dec, row) == TP_OK && row[0] == times[i]);
    }
    row[0] = 0; CHECK(tp_enc_push(&enc, row) == TP_EORDER && enc.rows == 0);
    CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
    row[0] = 0; CHECK(tp_enc_push(&enc, row) == TP_OK);
    for (i = 0; i < 10; ++i) {
        for (j = 0; j < 5; ++j) {
            delta += differences[i]; t += delta; row[0] = t;
            CHECK(tp_enc_push(&enc, row) == TP_OK);
        }
    }
    CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK);
    CHECK(bytes[41] == 1);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
    t = 0; delta = 100; CHECK(tp_dec_next(&dec, row) == TP_OK && row[0] == 0);
    for (i = 0; i < 10; ++i) for (j = 0; j < 5; ++j) {
        delta += differences[i]; t += delta;
        CHECK(tp_dec_next(&dec, row) == TP_OK && row[0] == t);
    }
    return 1;
}
static int malformed(void) {
    tp_schema_t schema = {1, {TP_BOOL_PACK}};
    size_t n, used, i;
    unsigned trial;
    uint64_t rng = 991;
    CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
    for (i = 0; i < 129; ++i) { row[0] = i & 1; CHECK(tp_enc_push(&enc, row) == TP_OK); }
    CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK && bytes[41] == 1);
    for (i = 0; i < n; ++i) {
        CHECK(tp_dec_init(&dec) == TP_OK);
        CHECK(tp_dec_frame(&dec, bytes, i, &used) == TP_AGAIN && used == 0);
        CHECK(dec.rows == 0 && dec.frames == 0 && !dec.failed);
    }
    for (trial = 0; trial < 5000; ++trial) {
        rng = rng * UINT64_C(6364136223846793005) + 1;
        memcpy(copy, bytes, n); copy[(rng >> 16) % n] ^= (uint8_t)(1u << (rng & 7));
        CHECK(tp_dec_init(&dec) == TP_OK);
        CHECK(tp_dec_frame(&dec, copy, n, &used) != TP_OK);
        CHECK(tp_dec_next(&dec, row) != TP_OK);
    }
    memcpy(copy, bytes, n); copy[n - 1] |= 128; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    memcpy(copy, bytes, n); copy[16] = 1; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EORDER);
    memcpy(copy, bytes, n); copy[40] = 255; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    memcpy(copy, bytes, n); copy[42] = 255; copy[43] = 255; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    return 1;
}
static int api_and_ieee(void) {
    tp_schema_t schema = {2, {TP_F32, TP_BOOL_PACK}};
    tp_crc_t crc;
    double d;
    float f;
    unsigned i;
    size_t bytes_count;
    tp_crc_init(&crc);
    CHECK(tp_crc32(&crc, "123456789", 9) == UINT32_C(0xcbf43926));
    for (i = 0; i < 11; ++i) {
        tp_f64_from_bits(&d, special[i]); CHECK(tp_f64_bits(&d) == special[i]);
        tp_f32_from_bits(&f, special32[i]); CHECK(tp_f32_bits(&f) == special32[i]);
    }
    CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
    row[0] = UINT64_C(1) << 32; row[1] = 0;
    CHECK(tp_enc_push(&enc, row) == TP_EINVAL && enc.rows == 0 && enc.total_rows == 0);
    row[0] = 0; row[1] = 2;
    CHECK(tp_enc_push(&enc, row) == TP_EINVAL && enc.rows == 0);
    memset(bytes, 0xa5, sizeof(bytes));
    CHECK(tp_row_pack(&schema, row, bytes, sizeof(bytes)) == TP_EINVAL && bytes[0] == 0xa5);
    CHECK(tp_enc_init(&enc, &schema, 0) == TP_EINVAL);
    CHECK(tp_enc_init(&enc, &schema, 257) == TP_EINVAL);
    schema.count = 0; CHECK(tp_row_size(&schema, &bytes_count) == TP_EINVAL);
    CHECK(tp_dec_init(NULL) == TP_EINVAL && tp_frame_size(NULL, 0, &bytes_count) == TP_AGAIN);
    return 1;
}
static int typed_modes(void) {
    tp_schema_t schema = {1, {TP_U64_TS}};
    unsigned type, i, pass;
    size_t n, used, got;
    for (type = TP_U64_TS; type <= TP_BOOL_PACK; ++type) {
        unsigned width = type == TP_BOOL_PACK ? 1 : type == TP_F32 ? 4 : 8;
        schema.type[0] = (uint8_t)type;
        for (pass = 0; pass < 2; ++pass) {
            unsigned expected = pass == 0 ? 2 : (type == TP_F32 || type == TP_F64) ? 5 : 3;
            CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
            for (i = 0; i < 256; ++i) {
                uint64_t value = pass && i >= 128;
                if (type == TP_I64) value *= UINT64_C(1) << 63;
                if (type == TP_F32) value = pass ? (uint64_t)(i & 1) << 31 : UINT32_C(0x7f812345);
                if (type == TP_F64) value = pass ? ((uint64_t)(i & 1) << 63) | i : special[5];
                CHECK(tp_row_pack(&schema, &value, scratch + i * width, width) == TP_OK);
            }
            CHECK(tp_enc_batch(&enc, scratch, 256 * width) == TP_OK);
            CHECK(tp_enc_batch(&enc, scratch, width) == TP_ESTATE);
            CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK && bytes[41] == expected);
            if (!pass) CHECK(n == 44 + width);
            CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
            CHECK(tp_dec_batch(&dec, copy, 256 * width - 1, &got) == TP_ECAP && !got);
            CHECK(tp_dec_batch(&dec, copy, sizeof(copy), &got) == TP_OK && got == 256 * width);
            CHECK(!memcmp(scratch, copy, got));
            if (expected == 3) {
                bytes[44 + width] = 255;
                repair_crc(bytes, n);
                CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_EFORMAT);
                CHECK(tp_dec_batch(&dec, copy, sizeof(copy), &got) == TP_ESTATE);
            } else if (expected == 5) {
                bytes[44 + width] = 255; bytes[45 + width] |= 15;
                repair_crc(bytes, n);
                CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_EFORMAT);
            }
        }
    }
    return 1;
}
static int clock_and_seek(void) {
    tp_schema_t schema = {2,{TP_U64_TS,TP_BOOL_PACK}};
    size_t n, used;
    unsigned i, f;
    uint64_t t = 0;
    CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
    for (f = 0; f <= TP_KEY_INTERVAL; ++f) {
        for (i = 0; i < 256; ++i) {
            t += f ? 1 + ((i * 31771u) & 65535) : 200;
            row[0] = t; row[1] = 1;
            CHECK(tp_row_pack(&schema, row, scratch + i * 9, 9) == TP_OK);
        }
        scratch[256 * 9 - 1] = 2;
        CHECK(tp_enc_batch(&enc, scratch, 256 * 9) == TP_EINVAL && !enc.rows);
        scratch[256 * 9 - 1] = 1;
        CHECK(tp_enc_batch(&enc, scratch, 256 * 9) == TP_OK);
        CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK && bytes[42] == 4);
    }
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_EORDER);
    CHECK(tp_dec_init_at(&dec, TP_KEY_INTERVAL, TP_KEY_INTERVAL * 256) == TP_OK &&
          tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
    CHECK(tp_dec_next(&dec, row) == TP_OK);
    CHECK(tp_dec_batch(&dec, copy, sizeof(copy), &used) == TP_OK && used == 255 * 9);
    CHECK(!memcmp(scratch + 9, copy, used));
    CHECK(tp_dec_init_at(&dec, 1, 257) == TP_EORDER);
    bytes[45 + 16] = 65; repair_crc(bytes, n);
    CHECK(tp_dec_init_at(&dec, TP_KEY_INTERVAL, TP_KEY_INTERVAL * 256) == TP_OK &&
          tp_dec_frame(&dec, bytes, n, &used) == TP_EFORMAT);
    return 1;
}

static int lane_widths(void) {
    tp_schema_t schema = {3, {TP_I64, TP_F64, TP_F32}};
    unsigned w, i;
    uint64_t x = 0, rng = 113;
    size_t n, used;
    for (w = 0; w <= 64; ++w) {
        CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
        for (i = 0; i < 229; ++i) {
            uint64_t z;
            rng = rng * UINT64_C(6364136223846793005) + 1;
            z = w ? (rng >> (64 - w)) : 0;
            if (i > 64) z &= 1;
            x += (z >> 1) ^ (UINT64_C(0) - (z & 1));
            row[0] = x;
            row[1] = (i < 64 ? rng : z) ^ ((uint64_t)(i & 1) << 63);
            row[2] = i < 64 ? (uint32_t)rng : (uint32_t)(z << 31);
            CHECK(tp_row_pack(&schema, row, scratch + i * 20, 20) == TP_OK);
        }
        CHECK(tp_enc_batch(&enc, scratch, 229 * 20) == TP_OK);
        CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK);
        CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
        CHECK(tp_dec_batch(&dec, copy, sizeof(copy), &used) == TP_OK && used == 229 * 20);
        CHECK(!memcmp(scratch, copy, used));
    }
    return 1;
}

/* Repeated full-entropy patterns, IEEE specials and hash collisions. */
static int cache_frame(unsigned type, unsigned rows, uint64_t seed, size_t *n) {
    tp_schema_t schema = {1, {TP_F64}};
    uint64_t pool[20], rng = seed;
    size_t rows_used;
    unsigned i, width = type == TP_F32 ? 4 : 8;
    schema.type[0] = (uint8_t)type;
    for (i = 0; i < 20; ++i) {
        rng = rng * UINT64_C(6364136223846793005) + 1442695040888963407u;
        pool[i] = i < 11 ? special[i] : rng ^ (rng >> 29);
        if (type == TP_F32) pool[i] = i < 11 ? special32[i] : (uint32_t)(pool[i] >> 17);
    }
    CHECK(tp_enc_init(&enc, &schema, 256) == TP_OK);
    for (i = 0; i < rows; ++i) {
        rng = rng * UINT64_C(6364136223846793005) + 1442695040888963407u;
        row[0] = pool[(i < 20 ? i : (unsigned)(rng >> 33)) % 20];
        if (i % 41 == 40) row[0] ^= (uint64_t)1 << (rng >> 59);
        if (type == TP_F32) row[0] &= UINT32_MAX;
        CHECK(tp_row_pack(&schema, row, scratch + i * width, width) == TP_OK);
    }
    CHECK(tp_enc_batch(&enc, scratch, rows * width) == TP_OK);
    CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), n) == TP_OK);
    CHECK(!memcmp(bytes, "TPK4", 4) && bytes[4] == 4 && bytes[10] == 1);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, *n, &rows_used) == TP_OK);
    CHECK(tp_dec_batch(&dec, copy, sizeof(copy), &rows_used) == TP_OK && rows_used == rows * width);
    CHECK(!memcmp(scratch, copy, rows_used));
    return 1;
}
static int decimals(unsigned type) {
    tp_schema_t schema = {1, {0}};
    uint64_t samples[256];
    unsigned i, width = type == TP_F32 ? 4 : 8;
    size_t n, used;
    schema.type[0] = (uint8_t)type;
    CHECK(tp_enc_init(&enc, &schema, TP_ROWS) == TP_OK);
    for (i = 0; i < 256; ++i) {
        double d = ((int)i - 109) / 10000.0;
        float f = (float)d;
        samples[i] = width == 4 ? tp_f32_bits(&f) : tp_f64_bits(&d);
        if (i < 10 || i == 255) {
            unsigned j = i == 255 ? 5 : i + 1;
            samples[i] = width == 4 ? special32[j] : special[j];
        }
        CHECK(tp_enc_push(&enc, &samples[i]) == TP_OK);
    }
    CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK && bytes[41] == 7);
    CHECK(bytes[44] == 4 && bytes[45] == 11 && bytes[46] == 0 && bytes[46 + 10 * (1 + width)] == 255);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
    for (i = 0; i < 256; ++i)
        CHECK(tp_dec_next(&dec, restored) == TP_OK && restored[0] == samples[i]);
    memcpy(copy, bytes, n); copy[44] = 10; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    memcpy(copy, bytes, n); copy[47 + width] = 0; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    memcpy(copy, bytes, n); copy[45] = 255; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    {
        unsigned k;
        double scale = 1.;
        for (k = 0; k <= 9; ++k, scale *= 10.) {
            CHECK(tp_enc_init(&enc, &schema, TP_ROWS) == TP_OK);
            for (i = 0; i < TP_ROWS; ++i) {
                double d = ((int)i - 91) / scale;
                float f = (float)d;
                samples[i] = width == 4 ? tp_f32_bits(&f) : tp_f64_bits(&d);
                CHECK(tp_enc_push(&enc, samples + i) == TP_OK);
            }
            CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK);
            CHECK(bytes[41] == 7 && bytes[44] == k && bytes[45] == 0);
            CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
            for (i = 0; i < TP_ROWS; ++i)
                CHECK(tp_dec_next(&dec, restored) == TP_OK && restored[0] == samples[i]);
        }
    }
    return 1;
}
static int collisions(unsigned type) {
    tp_schema_t schema = {1, {0}};
    uint64_t a = type == TP_F32 ? special32[4] : special[4];
    uint64_t b = type == TP_F32 ? special32[1] : special[1];
    const uint64_t multiplier = UINT64_C(0x9e3779b97f4a7c15);
    unsigned i, slot = (unsigned)((a * multiplier) >> 56);
    size_t n, used;
    schema.type[0] = (uint8_t)type;
    while ((b * multiplier) >> 56 != slot) ++b;
    CHECK(a != b && tp_enc_init(&enc, &schema, TP_ROWS) == TP_OK);
    for (i = 0; i < TP_ROWS; ++i) CHECK(tp_enc_push(&enc, i & 4 ? &a : &b) == TP_OK);
    CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK && bytes[41] == 8);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
    for (i = 0; i < TP_ROWS; ++i)
        CHECK(tp_dec_next(&dec, restored) == TP_OK && restored[0] == (i & 4 ? a : b));
    CHECK(dec.dict[slot] == a && enc.dict[slot] == a);
    return 1;
}
static int keyframes(unsigned type) {
    tp_schema_t schema = {1, {0}};
    uint64_t a = type == TP_F32 ? UINT32_C(0x7fc12345) : UINT64_C(0x7ff81234deadbeef);
    uint64_t b = type == TP_F32 ? UINT32_C(0x80000000) : UINT64_C(0x8000000000000000);
    size_t n, used, first = 0;
    unsigned f, i;
    schema.type[0] = (uint8_t)type;
    CHECK(tp_enc_init(&enc, &schema, TP_ROWS) == TP_OK && tp_dec_init(&dec) == TP_OK);
    for (f = 0; f <= TP_KEY_INTERVAL; ++f) {
        for (i = 0; i < 256; ++i) CHECK(tp_enc_push(&enc, i & 1 ? &a : &b) == TP_OK);
        CHECK(tp_enc_flush(&enc, bytes, 16, &used) == TP_ECAP);
        CHECK(tp_enc_flush(&enc, bytes, sizeof(bytes), &n) == TP_OK && bytes[41] == 8);
        if (f == 0) first = n;
        if (f % TP_KEY_INTERVAL == 0) {
            CHECK(bytes[10] == 1 && (bytes[44] & 1) && n == first);
            CHECK(tp_dec_init_at(&dec, f, 256 * f) == TP_OK);
        } else {
            CHECK(!bytes[10] && !(bytes[44] & 1) && n == 44 + 256 * 9 / 8 && n < first);
        }
        CHECK(tp_dec_frame(&dec, bytes, n, &used) == TP_OK);
        for (i = 0; i < 256; ++i)
            CHECK(tp_dec_next(&dec, restored) == TP_OK && restored[0] == (i & 1 ? a : b));
        if (f == 1) {
            static tp_dec_t seek;
            CHECK(tp_dec_init_at(&seek, 1, 256) == TP_OK && tp_dec_frame(&seek, bytes, n, &used) == TP_EORDER);
        }
    }
    memcpy(copy, bytes, n); copy[44] = 2; copy[45] &= 0xfe; repair_crc(copy, n);
    CHECK(tp_dec_init_at(&dec, f - 1, 256 * (f - 1)) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    return 1;
}
static int cache_mode(void) {
    static const unsigned sizes[] = {2, 3, 17, 33, 64, 170, 256};
    unsigned type, i, trial;
    size_t n, used;
    uint64_t rng = 7;
    for (type = TP_F64; type <= TP_F32; ++type) {
        if (!decimals(type) || !keyframes(type) || !collisions(type)) return 0;
        for (i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i)
            for (trial = 0; trial < 40; ++trial)
                if (!cache_frame(type, sizes[i], trial * 977u + i, &n)) return 0;
    }
    if (!cache_frame(TP_F64, 256, 5, &n)) return 0;
    CHECK(bytes[41] == 8);
    memcpy(copy, bytes, n); copy[10] = 0; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    copy[4] = 2; copy[3] = '2'; repair_crc(copy, n);
    CHECK(tp_dec_init(&dec) == TP_OK && tp_dec_frame(&dec, copy, n, &used) == TP_EFORMAT);
    for (trial = 0; trial < 20000; ++trial) {
        int status;
        rng = rng * UINT64_C(6364136223846793005) + 1;
        memcpy(copy, bytes, n);
        copy[44 + (rng >> 20) % (n - 44)] ^= (uint8_t)(1u << (rng & 7));
        if (trial & 1) copy[44 + (rng >> 40) % (n - 44)] = (uint8_t)(rng >> 8);
        repair_crc(copy, n);
        CHECK(tp_dec_init(&dec) == TP_OK);
        status = tp_dec_frame(&dec, copy, n, &used);
        CHECK(status == TP_OK || status == TP_EFORMAT);
        if (status == TP_OK) CHECK(tp_dec_batch(&dec, copy, sizeof(copy), &used) == TP_OK && used == 256 * 8);
    }
    return 1;
}

int main(void) {
    static const unsigned counts[] = {0, 1, 2, 31, 32, 33, 63, 64, 65, 255, 256, 257, 1025};
    static const unsigned targets[] = {1, 64, 128, 256};
    unsigned i, j, type;
    if (!api_and_ieee() || !boundaries() || !malformed() || !typed_modes() ||
        !clock_and_seek() || !lane_widths() || !cache_mode()) return 1;
    for (i = 0; i < sizeof(counts) / sizeof(counts[0]); ++i)
        for (j = 0; j < sizeof(targets) / sizeof(targets[0]); ++j) {
            if (!roundtrip(64, targets[j], counts[i], 0)) return 1;
            for (type = TP_U64_TS; type <= TP_BOOL_PACK; ++type)
                if (!roundtrip(1, targets[j], counts[i], type)) return 1;
        }
    printf("PASS checks=%lu encoder_bytes=%zu decoder_bytes=%zu\n", checks, sizeof(enc), sizeof(dec));
    return 0;
}
