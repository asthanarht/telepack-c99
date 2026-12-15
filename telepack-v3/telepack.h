#ifndef TELEPACK_H
#define TELEPACK_H
#include <stddef.h>
#include <stdint.h>

#define TP_CHANNELS 64u
#define TP_CELLS 4096u
#define TP_ROWS 256u
#define TP_MAX_FRAME 33064u

enum { TP_OK = 0, TP_FULL = 1, TP_DONE = 2, TP_AGAIN = 3,
       TP_EINVAL = -1, TP_ECAP = -2, TP_ECRC = -3, TP_EFORMAT = -4,
       TP_EORDER = -5, TP_ESTATE = -6 };
enum { TP_U64_TS = 1, TP_I64 = 2, TP_F64 = 3, TP_F32 = 4, TP_BOOL_PACK = 5 };

typedef struct { uint8_t count, type[TP_CHANNELS]; } tp_schema_t;
typedef struct { uint32_t table[4][256]; } tp_crc_t;
typedef struct {
    uint64_t cells[TP_CELLS], last_ts[TP_CHANNELS];
    uint64_t lanes[TP_ROWS];
    uint8_t candidate[TP_ROWS * 8];
    tp_crc_t crc;
    tp_schema_t schema;
    uint64_t total_rows, frames;
    uint16_t rows, capacity;
    uint8_t initialized, ended;
} tp_enc_t;
typedef struct {
    uint64_t cells[TP_CELLS], last_ts[TP_CHANNELS];
    tp_crc_t crc;
    tp_schema_t schema;
    uint64_t total_rows, frames;
    uint16_t rows, position;
    uint8_t initialized, ended, failed, version;
} tp_dec_t;

#ifdef TP_STATS
/* Diagnostic build only: decoder-side counters for columns and mode-6 tags. */
typedef struct { uint64_t columns[7], column_bytes[7], tags[4], tag_bits[4]; } tp_stats_t;
extern tp_stats_t tp_stats;
#endif

typedef char tp_encoder_under_64k[(sizeof(tp_enc_t) < 65536) ? 1 : -1];
typedef char tp_decoder_under_64k[(sizeof(tp_dec_t) < 65536) ? 1 : -1];

int tp_enc_init(tp_enc_t *state, const tp_schema_t *schema, unsigned target_rows);
int tp_enc_push(tp_enc_t *state, const uint64_t *row);
int tp_enc_batch(tp_enc_t *state, const uint8_t *packed_rows, size_t size);
int tp_enc_flush(tp_enc_t *state, uint8_t *output, size_t capacity, size_t *written);
int tp_enc_end(tp_enc_t *state, uint8_t *output, size_t capacity, size_t *written);
int tp_dec_init(tp_dec_t *state);
int tp_dec_init_at(tp_dec_t *state, uint64_t frame_index, uint64_t preceding_rows);
int tp_frame_size(const uint8_t *input, size_t available, size_t *needed);
int tp_dec_frame(tp_dec_t *state, const uint8_t *input, size_t available, size_t *consumed);
int tp_dec_next(tp_dec_t *state, uint64_t *row);
int tp_dec_batch(tp_dec_t *state, uint8_t *output, size_t capacity, size_t *written);
int tp_row_size(const tp_schema_t *schema, size_t *bytes);
int tp_row_unpack(const tp_schema_t *schema, const uint8_t *input, size_t size, uint64_t *row);
int tp_row_pack(const tp_schema_t *schema, const uint64_t *row, uint8_t *output, size_t size);
void tp_crc_init(tp_crc_t *state);
uint32_t tp_crc32(const tp_crc_t *state, const void *input, size_t size);
uint64_t tp_f64_bits(const double *value);
uint32_t tp_f32_bits(const float *value);
void tp_f64_from_bits(double *value, uint64_t bits);
void tp_f32_from_bits(float *value, uint32_t bits);
const char *tp_error(int status);
#endif
