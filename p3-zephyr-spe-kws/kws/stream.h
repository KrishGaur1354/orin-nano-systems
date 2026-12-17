/* SPDX-License-Identifier: MIT */
#ifndef KWS_STREAM_H
#define KWS_STREAM_H

#include <stdint.h>
#include <stdbool.h>

/* Matches the log-mel front end in train_kws.py. Caller owns all storage. */
enum { KWS_FRAME = 640, KWS_HOP = 320, KWS_BINS = 40, KWS_ROWS = 49 };

struct kws_stream {
    int16_t pcm[KWS_FRAME];
    int8_t features[KWS_ROWS][KWS_BINS];
    unsigned used, rows, next;
};

typedef void (*kws_extract)(const int16_t *pcm, int8_t *row, void *ctx);
typedef void (*kws_ready)(const struct kws_stream *stream, void *ctx);

/* Start with a zeroed stream. Call synchronously in a worker, outside the ISR.
 * extract writes one quantized feature row, ready consumes a full window.
 * Reset after dropped audio so separate utterances cannot be spliced. */
bool kws_push(struct kws_stream *s, const int16_t *input, unsigned count,
              kws_extract extract, kws_ready ready, void *ctx);
void kws_copy_input(const struct kws_stream *s, int8_t output[KWS_ROWS][KWS_BINS]);

#endif
