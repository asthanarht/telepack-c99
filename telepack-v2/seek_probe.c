/* Post-freeze diagnostic. Compile once per codec against its own public header. */
#include <telepack.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

#define LIMIT 8192
typedef struct {
    long offset;
    unsigned rows;
    size_t bytes, raw_start;
} Entry;
static Entry entries[LIMIT];
static unsigned sequence[LIMIT];
static double elapsed[LIMIT];
static tp_dec_t decoder;
static uint8_t frame[TP_MAX_FRAME], expected[8*TP_CHANNELS], packed[8*TP_CHANNELS];
static uint64_t row[TP_CHANNELS];

static int compare(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}
static uint32_t random32(uint32_t *state) {
    *state = *state * UINT32_C(1664525) + UINT32_C(1013904223);
    return *state;
}
int main(int argc, char **argv) {
    FILE *archive, *raw;
    unsigned count = 0, i;
    size_t rows = 0, bytes, stride, used;
    LARGE_INTEGER start, end, frequency;
    uint32_t seed = 518091;
    if (argc != 3 || !(archive = fopen(argv[1], "rb")) || !(raw = fopen(argv[2], "rb"))) return 1;
    if (!SetProcessAffinityMask(GetCurrentProcess(), 1) || !QueryPerformanceFrequency(&frequency)) return 2;
    for (;;) {
        long offset = ftell(archive);
        unsigned n;
        if (offset < 0 || fread(frame, 1, 40, archive) != 40 ||
            tp_frame_size(frame, 40, &bytes) != TP_AGAIN) return 3;
        if (frame[5]) break;
        if (count == LIMIT || fseek(archive, (long)(bytes - 40), SEEK_CUR)) return 4;
        n = frame[8] + 256u * frame[9];
        entries[count] = (Entry){offset, n, bytes, rows};
        sequence[count] = count;
        ++count; rows += n;
    }
    if (!count) return 5;
    for (i = count; i > 1; --i) {
        unsigned j = random32(&seed) % i, swap = sequence[i-1];
        sequence[i-1] = sequence[j]; sequence[j] = swap;
    }
    for (i = 0; i < count; ++i) {
        unsigned index = sequence[i], j;
        Entry e = entries[index];
        unsigned selected = (random32(&seed) >> 8) % e.rows;
        QueryPerformanceCounter(&start);
        if (fseek(archive, e.offset, SEEK_SET) || fread(frame, 1, e.bytes, archive) != e.bytes) return 6;
#ifdef TP_BATCH
        if (tp_dec_init_at(&decoder, index, e.raw_start)) return 7;
#else
        /* v1 had no seek API; the external index seeds its two public counters. */
        if (tp_dec_init(&decoder)) return 7;
        decoder.frames = index; decoder.total_rows = e.raw_start;
#endif
        if (tp_dec_frame(&decoder, frame, e.bytes, &used) || used != e.bytes) return 8;
        for (j = 0; j <= selected; ++j) if (tp_dec_next(&decoder, row)) return 9;
        if (tp_row_size(&decoder.schema, &stride) ||
            tp_row_pack(&decoder.schema, row, packed, sizeof(packed))) return 10;
        QueryPerformanceCounter(&end);
        elapsed[i] = (end.QuadPart - start.QuadPart) * 1e6 / frequency.QuadPart;
        if (fseek(raw, (long)((e.raw_start + selected) * stride), SEEK_SET) ||
            fread(expected, 1, stride, raw) != stride || memcmp(packed, expected, stride)) return 11;
    }
    if (fclose(raw) || fclose(archive)) return 12;
    qsort(elapsed, count, sizeof(*elapsed), compare);
    printf("{\"queries\":%u,\"rows\":%zu,\"median_us\":%.3f,\"p95_us\":%.3f}\n",
           count, rows, elapsed[count / 2], elapsed[(count * 95 + 99) / 100 - 1]);
    return 0;
}
