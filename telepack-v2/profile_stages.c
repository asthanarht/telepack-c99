/* Offline probe. Compile with -I <codec-directory> and link that codec. */
#include <telepack.h>
#include <stdio.h>
#include <string.h>
#include <windows.h>

static tp_enc_t enc;
static tp_dec_t dec;
static uint8_t raw[TP_CELLS*8], packed[TP_MAX_FRAME], restored[TP_CELLS*8];
static tp_schema_t schema = {12, {1,4,4,4,4,4,4,3,3,4,2,5}};
static volatile uint32_t sink;

static long long ticks(void) {
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    return t.QuadPart;
}

int main(int argc, char **argv) {
    FILE *in;
    LARGE_INTEGER hz;
    long long ingest=0, emit=0, parse=0, scatter=0, crc=0, t;
    size_t n, length, bytes=0, used, frames=0;
#ifndef TP_BATCH
    size_t j;
    uint64_t row[TP_CHANNELS];
#endif
    if (argc != 2 || !(in=fopen(argv[1],"rb"))) return 1;
    if (!SetProcessAffinityMask(GetCurrentProcess(), 1) || !QueryPerformanceFrequency(&hz)) return 2;
    if (tp_enc_init(&enc,&schema,256) || tp_dec_init(&dec)) return 3;
    while ((n=fread(raw,1,256*61,in)) != 0) {
        if (n%61) return 4;
        t=ticks();
#ifdef TP_BATCH
        if (tp_enc_batch(&enc,raw,n)) return 5;
#else
        for (j=0;j<n;j+=61)
            if (tp_row_unpack(&schema,raw+j,61,row) || tp_enc_push(&enc,row)) return 5;
#endif
        ingest+=ticks()-t;
        t=ticks();
        if (tp_enc_flush(&enc,packed,sizeof(packed),&length)) return 6;
        emit+=ticks()-t;
        t=ticks();
        if (tp_dec_frame(&dec,packed,length,&used) || used!=length) return 7;
        parse+=ticks()-t;
        t=ticks();
#ifdef TP_BATCH
        if (tp_dec_batch(&dec,restored,sizeof(restored),&used) || used!=n) return 8;
#else
        for (j=0;j<n;j+=61)
            if (tp_dec_next(&dec,row) || tp_row_pack(&schema,row,restored+j,61)) return 8;
#endif
        scatter+=ticks()-t;
        if (memcmp(raw,restored,n)) return 9;
        t=ticks();
        sink^=tp_crc32(&enc.crc,packed,length);
        crc+=ticks()-t;
        bytes+=n; ++frames;
    }
    if (ferror(in) || fclose(in) || !frames) return 10;
    printf("{\"raw_bytes\":%zu,\"frames\":%zu,\"frequency\":%lld,"
           "\"ingest\":%lld,\"emit_incl_crc\":%lld,\"parse_incl_crc\":%lld,"
           "\"scatter\":%lld,\"crc_replay\":%lld}\n",
           bytes,frames,hz.QuadPart,ingest,emit,parse,scatter,crc);
    return 0;
}
