// SPDX-License-Identifier: MIT
#include "stream.h"

bool kws_push(struct kws_stream *s, const int16_t *input, unsigned count,
              kws_extract extract, kws_ready ready, void *ctx)
{
    if (!s || (!input && count) || !extract || !ready)
        return false;
    while (count) {
        unsigned n = KWS_FRAME - s->used;
        if (n > count) n = count;
        for (unsigned i = 0; i < n; ++i)
            s->pcm[s->used++] = *input++;
        count -= n;
        if (s->used != KWS_FRAME) continue;

        extract(s->pcm, s->features[s->next], ctx);
        s->next = (s->next + 1) % KWS_ROWS;
        if (s->rows < KWS_ROWS) ++s->rows;
        if (s->rows == KWS_ROWS) ready(s, ctx);
        for (unsigned i = 0; i < KWS_FRAME - KWS_HOP; ++i)
            s->pcm[i] = s->pcm[i + KWS_HOP];
        s->used = KWS_FRAME - KWS_HOP;
    }
    return true;
}

/* Only call from ready, where the ring is full and next points to the oldest row. */
void kws_copy_input(const struct kws_stream *s, int8_t output[KWS_ROWS][KWS_BINS])
{
    for (unsigned i = 0; i < KWS_ROWS; ++i)
        for (unsigned j = 0; j < KWS_BINS; ++j)
            output[i][j] = s->features[(s->next + i) % KWS_ROWS][j];
}
