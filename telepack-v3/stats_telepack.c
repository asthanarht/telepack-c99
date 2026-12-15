/* Diagnostic decoder: build with -DTP_STATS; prints column-mode and mode-6 tag counts. */
#include "telepack.h"
#include <stdio.h>
#include <string.h>

static tp_dec_t dec;
static uint8_t frame[TP_MAX_FRAME];

int main(int argc, char **argv) {
    static const char *modes[7] = {"raw", "predict", "constant", "runs", "clock", "xor_group", "cache_xor"};
    static const char *tags[4] = {"hit", "slot_trailing", "reuse_lead", "new_lead"};
    FILE *in;
    size_t have = 0, need, used;
    unsigned i;
    int status;
    if (argc != 2 || !(in = fopen(argv[1], "rb"))) { fprintf(stderr, "usage: stats-telepack in.tpk\n"); return 2; }
    tp_dec_init(&dec);
    for (;;) {
        status = tp_frame_size(frame, have, &need);
        if (status == TP_AGAIN) {
            size_t got = fread(frame + have, 1, need - have, in);
            if (!got) { fprintf(stderr, "truncated\n"); return 1; }
            have += got; continue;
        }
        if (status) { fprintf(stderr, "%s\n", tp_error(status)); return 1; }
        status = tp_dec_frame(&dec, frame, have, &used);
        if (status == TP_DONE) break;
        if (status) { fprintf(stderr, "%s\n", tp_error(status)); return 1; }
        dec.position = dec.rows; have = 0;
    }
    if (fgetc(in) != EOF) { fprintf(stderr, "trailing bytes\n"); return 1; }
    fclose(in);
    printf("{\"frames\":%llu,\"rows\":%llu,\"columns\":{", (unsigned long long)dec.frames,
           (unsigned long long)dec.total_rows);
    for (i = 0; i < 7; ++i)
        printf("%s\"%s\":{\"count\":%llu,\"bytes\":%llu}", i ? "," : "", modes[i],
               (unsigned long long)tp_stats.columns[i], (unsigned long long)tp_stats.column_bytes[i]);
    printf("},\"cache_xor_tags\":{");
    for (i = 0; i < 4; ++i)
        printf("%s\"%s\":{\"count\":%llu,\"bits\":%llu}", i ? "," : "", tags[i],
               (unsigned long long)tp_stats.tags[i], (unsigned long long)tp_stats.tag_bits[i]);
    printf("}}\n");
    return 0;
}
