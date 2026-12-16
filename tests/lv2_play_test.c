// Self-check: load a built LV2 plugin, send MIDI notes, print the level of each second.
// Build: cc -I../plugin/dpf/distrho/src lv2_play_test.c -ldl -lm -o lv2_play_test
// Run:   ./lv2_play_test <x_dsp.so> <bundle dir/> <plugin URI> <seconds> on:36@0 off:36@2.5 ...
// Prints one RMS value per second. Runs a little slower than real time so the
// plugin's disk-streaming thread can keep up, as it would in a DAW.
#include <dlfcn.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "lv2/lv2.h"
#include "lv2/atom.h"
#include "lv2/urid.h"
#include "lv2/midi.h"
#include "lv2/options.h"
#include "lv2/buf-size.h"
#include "lv2/parameters.h"

static const char* uris[64]; static int nuris;
static LV2_URID map(LV2_URID_Map_Handle h, const char* uri) {
    (void)h;
    for (int i = 0; i < nuris; ++i) if (!strcmp(uris[i], uri)) return i + 1;
    uris[nuris] = strdup(uri); return ++nuris;
}

enum { RATE = 44100, BLOCK = 512 };

int main(int argc, char** argv) {
    if (argc < 5) { fprintf(stderr, "usage: so bundle uri seconds [on:N@t off:N@t ...]\n"); return 2; }
    void* lib = dlopen(argv[1], RTLD_NOW);
    if (!lib) { fprintf(stderr, "%s\n", dlerror()); return 1; }
    LV2_Descriptor_Function df = (LV2_Descriptor_Function)dlsym(lib, "lv2_descriptor");
    const LV2_Descriptor* d = df ? df(0) : NULL;
    if (!d || strcmp(d->URI, argv[3])) { fprintf(stderr, "URI mismatch\n"); return 1; }

    LV2_URID_Map um = { NULL, map };
    LV2_Feature fmap = { LV2_URID__map, &um };
    int32_t block = BLOCK; float rate = RATE;
    LV2_Options_Option opts[] = {
        { LV2_OPTIONS_INSTANCE, 0, map(NULL, LV2_BUF_SIZE__maxBlockLength), sizeof(int32_t), map(NULL, LV2_ATOM__Int), &block },
        { LV2_OPTIONS_INSTANCE, 0, map(NULL, LV2_BUF_SIZE__nominalBlockLength), sizeof(int32_t), map(NULL, LV2_ATOM__Int), &block },
        { LV2_OPTIONS_INSTANCE, 0, map(NULL, LV2_PARAMETERS__sampleRate), sizeof(float), map(NULL, LV2_ATOM__Float), &rate },
        { LV2_OPTIONS_INSTANCE, 0, 0, 0, 0, NULL } };
    LV2_Feature fopt = { LV2_OPTIONS__options, opts };
    const LV2_Feature* feats[] = { &fmap, &fopt, NULL };
    LV2_Handle h = d->instantiate(d, RATE, argv[2], feats);
    if (!h) { fprintf(stderr, "instantiate failed\n"); return 1; }

    static float L[BLOCK], R[BLOCK];
    float vol = 0.0f, vel = 1.0f;
    struct { LV2_Atom_Sequence seq; struct { LV2_Atom_Event ev; uint8_t msg[8]; } e[16]; } buf;
    d->connect_port(h, 0, L); d->connect_port(h, 1, R);
    d->connect_port(h, 2, &buf); d->connect_port(h, 3, &vol); d->connect_port(h, 4, &vel);
    if (d->activate) d->activate(h);

    const double secs = atof(argv[4]);
    const long total = (long)(secs * RATE);
    double e = 0; long inSec = 0; int sec = 0;
    const long step = getenv("STEP") ? (long)(atof(getenv("STEP")) * RATE) : RATE;   // print interval
    for (long pos = 0; pos < total; pos += BLOCK) {
        memset(&buf, 0, sizeof buf);
        buf.seq.atom.type = map(NULL, LV2_ATOM__Sequence);
        buf.seq.atom.size = sizeof(LV2_Atom_Sequence_Body);
        int n = 0;
        for (int a = 5; a < argc && n < 16; ++a) {
            int note; double t; char kind[4];
            if (sscanf(argv[a], "%3[^:]:%d@%lf", kind, &note, &t) != 3) continue;
            long at = (long)(t * RATE);
            if (at < pos || at >= pos + BLOCK) continue;
            buf.e[n].ev.time.frames = at - pos;
            buf.e[n].ev.body.type = map(NULL, LV2_MIDI__MidiEvent);
            buf.e[n].ev.body.size = 3;
            buf.e[n].msg[0] = strcmp(kind, "on") ? 0x80 : 0x90;
            buf.e[n].msg[1] = (uint8_t)note; buf.e[n].msg[2] = 100;
            buf.seq.atom.size += sizeof(buf.e[n]);
            ++n;
        }
        d->run(h, BLOCK);
        for (int i = 0; i < BLOCK; ++i) e += L[i] * L[i] + R[i] * R[i];
        inSec += BLOCK;
        if (inSec >= step) { printf("%.2f %.4f\n", (double)(pos + BLOCK) / RATE, sqrt(e / (2.0 * inSec))); e = 0; inSec = 0; ++sec; }
        usleep(BLOCK * 1000000L / RATE / 8);   // 8x faster than real time
    }
    d->cleanup(h);
    return 0;
}
