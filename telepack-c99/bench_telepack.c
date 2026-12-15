#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include "telepack.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <io.h>
#define OPEN _open
#define CLOSE _close
#define FDOPEN _fdopen
#define NEW_FLAGS (_O_WRONLY | _O_CREAT | _O_EXCL | _O_BINARY)
#define NEW_MODE (_S_IREAD | _S_IWRITE)
#else
#include <unistd.h>
#define OPEN open
#define CLOSE close
#define FDOPEN fdopen
#define NEW_FLAGS (O_WRONLY | O_CREAT | O_EXCL)
#define NEW_MODE (S_IRUSR | S_IWUSR)
#endif

static union { tp_enc_t enc; tp_dec_t dec; } state;
static uint8_t frame[TP_MAX_FRAME], raw[TP_CELLS * 8];
static char input_io[65536], output_io[65536];
static uint64_t row[TP_CHANNELS];

static int problem(const char *text) { fprintf(stderr, "telepack: %s\n", text); return 0; }
static int codec_ok(int status) { return status == TP_OK ? 1 : problem(tp_error(status)); }
static int write_all(FILE *f, const void *p, size_t n) {
    return fwrite(p, 1, n, f) == n ? 1 : problem("output write failed");
}
static int parse_number(const char *text, uint64_t *value) {
    char *end;
    unsigned long long parsed;
    if (!text[0] || text[0] == '-') return 0;
    errno = 0; parsed = strtoull(text, &end, 10);
    if (errno || *end) return 0;
    *value = (uint64_t)parsed;
    return 1;
}
static int parse_schema(const char *text, tp_schema_t *schema) {
    size_t i, n = strlen(text);
    memset(schema, 0, sizeof(*schema));
    if (!n || n > TP_CHANNELS) return 0;
    schema->count = (uint8_t)n;
    for (i = 0; i < n; ++i) {
        switch (text[i]) {
        case 'T': schema->type[i] = TP_U64_TS; break;
        case 'i': schema->type[i] = TP_I64; break;
        case 'd': schema->type[i] = TP_F64; break;
        case 'f': schema->type[i] = TP_F32; break;
        case 'b': schema->type[i] = TP_BOOL_PACK; break;
        default: return 0;
        }
    }
    return 1;
}
static int encode(FILE *input, FILE *output, const tp_schema_t *schema, unsigned target) {
    size_t row_bytes, request, got, offset, written;
    if (!codec_ok(tp_enc_init(&state.enc, schema, target)) ||
        !codec_ok(tp_row_size(schema, &row_bytes))) return 0;
    request = state.enc.capacity * row_bytes;
    while ((got = fread(raw, 1, request, input)) != 0) {
        if (got % row_bytes) return problem("input ends inside a packed row");
        for (offset = 0; offset < got; offset += row_bytes) {
            if (!codec_ok(tp_row_unpack(schema, raw + offset, row_bytes, row)) ||
                !codec_ok(tp_enc_push(&state.enc, row))) return 0;
        }
        if (!codec_ok(tp_enc_flush(&state.enc, frame, sizeof(frame), &written)) ||
            !write_all(output, frame, written)) return 0;
    }
    if (ferror(input)) return problem("input read failed");
    if (!codec_ok(tp_enc_end(&state.enc, frame, sizeof(frame), &written)) ||
        !write_all(output, frame, written)) return 0;
    fprintf(stderr, "telepack: rows=%llu frames=%llu row_capacity=%u\n",
            (unsigned long long)state.enc.total_rows,
            (unsigned long long)state.enc.frames, (unsigned)state.enc.capacity);
    return 1;
}
static int decode(FILE *input, FILE *output) {
    size_t got, needed, consumed, row_bytes, offset;
    int status;
    tp_dec_init(&state.dec);
    for (;;) {
        got = fread(frame, 1, 40, input);
        if (got != 40) return problem("truncated stream or missing end frame");
        status = tp_frame_size(frame, 40, &needed);
        if (status != TP_OK && status != TP_AGAIN) return problem(tp_error(status));
        if (fread(frame + 40, 1, needed - 40, input) != needed - 40)
            return problem("truncated frame");
        status = tp_dec_frame(&state.dec, frame, needed, &consumed);
        if (status == TP_DONE) {
            if (fgetc(input) != EOF || ferror(input)) return problem("bytes after end frame or read error");
            fprintf(stderr, "telepack: rows=%llu frames=%llu\n",
                    (unsigned long long)state.dec.total_rows,
                    (unsigned long long)state.dec.frames);
            return 1;
        }
        if (!codec_ok(status) || consumed != needed) return 0;
        if (!codec_ok(tp_row_size(&state.dec.schema, &row_bytes))) return 0;
        offset = 0;
        while ((status = tp_dec_next(&state.dec, row)) == TP_OK) {
            if (!codec_ok(tp_row_pack(&state.dec.schema, row, raw + offset, sizeof(raw) - offset))) return 0;
            offset += row_bytes;
        }
        if (status != TP_AGAIN) return problem(tp_error(status));
        if (!write_all(output, raw, offset)) return 0;
    }
}

static uint64_t random_word(uint64_t *state_value) {
    uint64_t x = *state_value;
    x ^= x >> 12; x ^= x << 25; x ^= x >> 27;
    *state_value = x;
    return x * UINT64_C(2685821657736338717);
}
static int generate(FILE *output, unsigned profile, uint64_t rows, uint64_t seed) {
    static const uint32_t edges32[] = {
        0, UINT32_C(0x80000000), UINT32_C(0x7f800000), UINT32_C(0xff800000),
        UINT32_C(0x7fc12345), UINT32_C(0x7fa54321), 1, UINT32_C(0x7f7fffff), UINT32_C(0x00800000)
    };
    static const uint64_t edges64[] = {
        0, UINT64_C(0x8000000000000000), UINT64_C(0x7ff0000000000000),
        UINT64_C(0xfff0000000000000), UINT64_C(0x7ff8123456789abc),
        UINT64_C(0x7ff0123456789abc), 1, UINT64_C(0x7fefffffffffffff),
        UINT64_C(0x0010000000000000)
    };
    tp_schema_t schema;
    int64_t sensor[6] = {0, 0, 655360, 0, 0, 0};
    int64_t x = INT64_C(4000000000000), y = -INT64_C(2000000000000);
    uint64_t i, timestamp = UINT64_C(1700000000000000), ticks = 0, rng = seed;
    size_t used = 0;
    unsigned c;
    if (!parse_schema("Tffffffddfib", &schema) || !seed) return problem("invalid generator seed");
    for (i = 0; i < rows; ++i) {
        uint64_t r = random_word(&rng);
        uint64_t delta = profile == 4 ? 1 + (r & 65535) : 1000 + ((i % 997 == 0) ? (r & 31) : 0);
        float temperature;
        double position;
        if (UINT64_MAX - timestamp < delta) return problem("generator timestamp overflow");
        timestamp += delta; row[0] = timestamp;
        for (c = 0; c < 6; ++c) {
            int64_t noise;
            float value;
            r = random_word(&rng);
            noise = (int64_t)(r & 1048575) - 524288;
            if (profile == 1) sensor[c] = noise;
            else if (profile == 2) sensor[c] = sensor[c] * 63 / 64 + noise / 128;
            else if (profile == 3) {
                if (i % 512 == 0) sensor[c] += (int64_t)(r & 7) - 3;
            } else if (profile == 4) {
                sensor[c] = (i / 8192) % 4 == 0 ? noise / 16 : 0;
            } else sensor[c] = sensor[c] * 31 / 32 + noise / 64;
            value = (float)sensor[c] / 65536.0f;
            row[c + 1] = tp_f32_bits(&value);
            if (profile == 1 && (i & 3) == 0)
                row[c + 1] = UINT32_C(0x3f800000) | (uint32_t)(r & UINT32_C(0x807fffff));
            if (i % 4093 == 0) row[c + 1] = edges32[(i / 4093 + c) % 9];
        }
        r = random_word(&rng);
        x += profile == 3 ? (int64_t)(i % 1024 == 0) : 13 + (int64_t)(r & 15);
        y += profile == 3 ? 0 : (int64_t)((r >> 8) & 31) - 15;
        if (profile == 2 && i % 10007 == 0) { x += 131072; y -= 65536; }
        position = (double)x / 1048576.0; row[7] = tp_f64_bits(&position);
        position = (double)y / 1048576.0; row[8] = tp_f64_bits(&position);
        temperature = (float)(1638400 + (int64_t)(i / (profile == 3 ? 4096 : 256)) +
                              (profile == 1 ? (int64_t)(r & 63) : 0)) / 65536.0f;
        row[9] = tp_f32_bits(&temperature);
        if (i % 4093 == 0) {
            row[7] = edges64[(i / 4093) % 9]; row[8] = edges64[(i / 4093 + 4) % 9];
            row[9] = edges32[(i / 4093 + 7) % 9];
        }
        if (profile == 4) ticks += (i % 1021 == 0) ? (r & UINT64_C(0x7fffffff)) : (i % 73 == 0);
        else ticks += profile == 3 ? (i % 4096 == 0) : 2 + (r & 1);
        row[10] = ticks; row[11] = (i / (profile == 4 ? 997 : 4096)) & 1;
        if (!codec_ok(tp_row_pack(&schema, row, raw + used, sizeof(raw) - used))) return 0;
        used += 61;
        if (sizeof(raw) - used < 61) {
            if (!write_all(output, raw, used)) return 0;
            used = 0;
        }
    }
    if (!write_all(output, raw, used)) return 0;
    fprintf(stderr, "generator: profile=%u rows=%llu seed=%llu row_bytes=61\n",
            profile, (unsigned long long)rows, (unsigned long long)seed);
    return 1;
}

int main(int argc, char **argv) {
    tp_schema_t schema;
    FILE *input = NULL, *output = NULL;
    const char *destination = NULL;
    uint64_t target = 256, rows = 0, seed = 0, profile = 0;
    int mode, descriptor, ok = 0, created = 0;
    if (argc == 2 && !strcmp(argv[1], "info")) {
        printf("{\"encoder_bytes\":%zu,\"decoder_bytes\":%zu,\"max_frame_bytes\":%u,"
               "\"cli_static_io_bytes\":%zu,\"core_heap_allocations\":0}\n",
               sizeof(tp_enc_t), sizeof(tp_dec_t), TP_MAX_FRAME,
               sizeof(frame) + sizeof(raw) + sizeof(input_io) + sizeof(output_io) + sizeof(row));
        return 0;
    }
    if ((argc == 5 || argc == 6) && !strcmp(argv[1], "encode")) {
        mode = 0; destination = argv[4];
        if (!parse_schema(argv[2], &schema) ||
            (argc == 6 && !parse_number(argv[5], &target)) || !target || target > TP_ROWS)
            return problem("invalid schema or row target"), 2;
        input = fopen(argv[3], "rb");
    } else if (argc == 4 && !strcmp(argv[1], "decode")) {
        mode = 1; destination = argv[3]; input = fopen(argv[2], "rb");
    } else if (argc == 6 && !strcmp(argv[1], "generate")) {
        mode = 2; destination = argv[5];
        if (!parse_number(argv[2], &profile) || profile > 4 ||
            !parse_number(argv[3], &rows) || !parse_number(argv[4], &seed) || !seed)
            return problem("invalid generator arguments"), 2;
    } else {
        fprintf(stderr, "usage:\n  telepack info\n  telepack encode SCHEMA INPUT NEW_OUTPUT [ROWS]\n"
                "  telepack decode INPUT NEW_OUTPUT\n  telepack generate PROFILE ROWS SEED NEW_RAW\n"
                "schema: T=timestamp i=int64 d=float64 f=float32 b=boolean\n");
        return 2;
    }
    if (mode != 2 && !input) { perror("input"); return 2; }
    if (input && setvbuf(input, input_io, _IOFBF, sizeof(input_io))) {
        problem("input buffering failed"); goto done;
    }
    descriptor = OPEN(destination, NEW_FLAGS, NEW_MODE);
    if (descriptor < 0) { perror("new output"); goto done; }
    created = 1; output = FDOPEN(descriptor, "wb");
    if (!output) { CLOSE(descriptor); perror("output stream"); goto done; }
    if (setvbuf(output, output_io, _IOFBF, sizeof(output_io))) {
        problem("output buffering failed"); goto done;
    }
    ok = mode == 0 ? encode(input, output, &schema, (unsigned)target) :
         mode == 1 ? decode(input, output) : generate(output, (unsigned)profile, rows, seed);
done:
    if (input && fclose(input)) { perror("input close"); ok = 0; }
    if (output && fclose(output)) { perror("output close"); ok = 0; }
    if (!ok && created && remove(destination)) perror("remove partial output");
    return ok ? 0 : 1;
}
