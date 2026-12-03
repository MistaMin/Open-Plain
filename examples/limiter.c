#include <stdlib.h>
#include <math.h>

#define MAX_BLOCK 512

typedef struct {
    float threshold;
    float release;
    float envelope;
    float *history;
} Limiter;

static int g_instances = 0;

Limiter *limiter_create(float threshold) {
    Limiter *l = malloc(sizeof(Limiter));
    if (l == NULL) {
        return NULL;
    }
    l->threshold = threshold;
    l->release = 0.999f;
    l->envelope = 0.0f;
    l->history = calloc(MAX_BLOCK, sizeof(float));
    g_instances++;
    return l;
}

int limiter_process(Limiter *l, float *buffer, int num_samples) {
    if (num_samples > MAX_BLOCK) {
        return -1;
    }
    for (int i = 0; i < num_samples; i++) {
        float level = fabsf(buffer[i]);
        if (level > l->envelope) {
            l->envelope = level;
        } else {
            l->envelope *= l->release;
        }
        if (l->envelope > l->threshold) {
            buffer[i] *= l->threshold / l->envelope;
        }
    }
    return 0;
}

void limiter_destroy(Limiter *l) {
    free(l->history);
    free(l);
    g_instances--;
}
