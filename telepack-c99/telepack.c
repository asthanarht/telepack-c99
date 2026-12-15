#include "telepack.h"
#include <string.h>

typedef char tp_double_width[(sizeof(double) == 8) ? 1 : -1];
typedef char tp_float_width[(sizeof(float) == 4) ? 1 : -1];

static uint64_t load_le(const uint8_t *p, unsigned bytes) {
    uint64_t v = 0;
    unsigned i;
    for (i = 0; i < bytes; ++i) v |= (uint64_t)p[i] << (8 * i);
    return v;
}
static void store_le(uint8_t *p, uint64_t v, unsigned bytes) {
    unsigned i;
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
static void put_bits(Bits *b, uint64_t value, unsigned n) {
    while (n && !b->failed) {
        unsigned take = n < 64 - b->bits ? n : 64 - b->bits;
        b->word |= (value & mask(take)) << b->bits;
        value = take == 64 ? 0 : value >> take;
        b->bits += take; n -= take;
        if (b->bits == 64) {
            if (b->size - b->position < 8) { b->failed = 1; return; }
            store_le(b->out + b->position, b->word, 8);
            b->position += 8; b->bits = 0; b->word = 0;
        }
    }
}
static size_t finish_bits(Bits *b) {
    unsigned bytes = (b->bits + 7) / 8;
    if (b->failed || b->size - b->position < bytes) return SIZE_MAX;
    store_le(b->out + b->position, b->word, bytes);
    return b->position + bytes;
}
static uint64_t get_bits(Bits *b, unsigned n) {
    uint64_t value = 0;
    unsigned done = 0;
    while (n && !b->failed) {
        unsigned take;
        if (!b->bits) {
            size_t bytes = b->size - b->position;
            if (!bytes) { b->failed = 1; return 0; }
            if (bytes > 8) bytes = 8;
            b->word = load_le(b->in + b->position, (unsigned)bytes);
            b->position += bytes; b->bits = (unsigned)bytes * 8;
        }
        take = n < b->bits ? n : b->bits;
        value |= (b->word & mask(take)) << done;
        b->word = take == 64 ? 0 : b->word >> take;
        b->bits -= take; done += take; n -= take;
    }
    return value;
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
    unsigned n, ones, i;
    if (!z) { put_bits(b, 0, 1); return; }
    if (z < 128) { n = 7; ones = 1; }
    else if (z < 512) { n = 9; ones = 2; }
    else if (z < 4096) { n = 12; ones = 3; }
    else if (z <= UINT32_MAX) { n = 32; ones = 4; }
    else { n = 64; ones = 5; }
    for (i = 0; i < ones; ++i) put_bits(b, 1, 1);
    if (ones < 5) put_bits(b, 0, 1);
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

static size_t encode_column(unsigned type, const uint64_t *v, unsigned rows,
                            uint8_t *out, size_t capacity) {
    Bits b = {out, NULL, capacity, 0, 0, 0, 0};
    unsigned i;
    if (type == TP_BOOL_PACK) {
        for (i = 0; i < rows; ++i) put_bits(&b, v[i], 1);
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
            for (j = i; j < end; ++j) combined |= zigzag(v[j] - v[j - 1]);
            bits = bit_width(combined);
            put_bits(&b, bits, 8);
            for (j = i; j < end; ++j) put_bits(&b, zigzag(v[j] - v[j - 1]), bits);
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

static int decode_column(unsigned type, uint64_t *v, unsigned rows,
                         const uint8_t *in, size_t size) {
    Bits b = {NULL, in, size, 0, 0, 0, 0};
    unsigned i;
    if (type == TP_BOOL_PACK) {
        for (i = 0; i < rows; ++i) v[i] = get_bits(&b, 1);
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
            for (j = i; j < end; ++j) {
                uint64_t z = get_bits(&b, bits);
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
static void header(tp_enc_t *s, uint8_t *out, unsigned end, size_t payload) {
    size_t bytes = 40 + s->schema.count;
    memset(out, 0, bytes);
    memcpy(out, "TPK1", 4); out[4] = 1; out[5] = (uint8_t)end;
    out[6] = s->schema.count; out[7] = (uint8_t)bytes;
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
        size_t bytes = encode_column(s->schema.type[c], column, s->rows, out + position + 3, raw);
        unsigned mode = bytes < raw;
        if (!mode) {
            bytes = raw;
            for (i = 0; i < s->rows; ++i) store_le(out + position + 3 + (size_t)i * n, column[i], n);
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

int tp_dec_init(tp_dec_t *s) {
    if (!s) return TP_EINVAL;
    memset(s, 0, sizeof(*s)); tp_crc_init(&s->crc); s->initialized = 1;
    return TP_OK;
}
int tp_frame_size(const uint8_t *in, size_t available, size_t *needed) {
    uint64_t payload;
    unsigned rows, channels;
    if (!needed || (!in && available)) return TP_EINVAL;
    *needed = 40;
    if (available < 40) return TP_AGAIN;
    channels = in[6]; rows = (unsigned)load_le(in + 8, 2);
    payload = load_le(in + 12, 4);
    if (memcmp(in, "TPK1", 4) || in[4] != 1 || in[5] > 1 ||
        !channels || channels > TP_CHANNELS || in[7] != 40 + channels ||
        load_le(in + 10, 2) || load_le(in + 36, 4) ||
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
        if (mode > 1 || length > bytes - position) return invalid(s, TP_EFORMAT);
        if (mode) status = decode_column(type, column, rows, in + position, length);
        else {
            if (length != (size_t)n * rows) return invalid(s, TP_EFORMAT);
            for (i = 0; i < rows; ++i) column[i] = load_le(in + position + (size_t)i * n, n);
            status = TP_OK;
        }
        if (status) return invalid(s, status);
        for (i = 0; i < rows; ++i) {
            if (!value_valid(type, column[i])) return invalid(s, TP_EFORMAT);
            if (type == TP_U64_TS && ((i && column[i] < column[i - 1]) ||
                (!i && s->total_rows && column[0] < s->last_ts[c]))) return invalid(s, TP_EORDER);
        }
        if (type == TP_U64_TS) s->last_ts[c] = column[rows - 1];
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
