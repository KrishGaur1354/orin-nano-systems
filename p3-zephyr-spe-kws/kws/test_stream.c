// SPDX-License-Identifier: MIT
#include "stream.h"
#include <assert.h>
#include <stdio.h>

struct counters { unsigned frames, windows; };

static void extract(const int16_t *pcm, int8_t *row, void *ctx)
{
    struct counters *c = ctx;
    for (unsigned i = 0; i < KWS_FRAME; ++i)
        assert(pcm[i] == (int16_t)((c->frames * KWS_HOP + i) % 30000));
    for (unsigned j = 0; j < KWS_BINS; ++j)
        row[j] = (int8_t)((c->frames + j) % 127);
    ++c->frames;
}

static void ready(const struct kws_stream *s, void *ctx)
{
    struct counters *c = ctx;
    int8_t tensor[KWS_ROWS][KWS_BINS];
    kws_copy_input(s, tensor);
    assert(c->frames == c->windows + KWS_ROWS);
    for (unsigned i = 0; i < KWS_ROWS; ++i)
        for (unsigned j = 0; j < KWS_BINS; ++j)
            assert(tensor[i][j] == (int8_t)((c->windows + i + j) % 127));
    ++c->windows;
}

int main(void)
{
    struct kws_stream s = {0};
    struct counters c = {0};
    int16_t block[997];
    assert(!kws_push(&s, NULL, 1, extract, ready, &c));
    assert(kws_push(&s, NULL, 0, extract, ready, &c));
    for (unsigned pos = 0; pos < 64000;) {
        unsigned n = (pos % 997) + 1;
        if (n > 64000 - pos) n = 64000 - pos;
        for (unsigned i = 0; i < n; ++i)
            block[i] = (int16_t)((pos + i) % 30000);
        assert(kws_push(&s, block, n, extract, ready, &c));
        pos += n;
        assert(c.windows == (pos < 16000 ? 0 : 1 + (pos - 16000) / 320));
    }
    assert(c.frames == 199 && c.windows == 151);
    printf("64000 PCM samples, %u frames, %u windows, %zu state bytes\n",
           c.frames, c.windows, sizeof s);
    return 0;
}
