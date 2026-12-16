// Vundu_VST3 sampler: plays a pack of sounds of any length, one per MIDI note.
// Short sounds are kept in memory; long ones play their first second from memory
// while a background thread streams the rest from disk.
// Copyright (c) 2026 MindFarter. MIT License.
#include "DistrhoPlugin.hpp"
#include "DistrhoPluginUtils.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

START_NAMESPACE_DISTRHO

static constexpr int kVoices = 32;
static constexpr float kReleaseSec = 0.03f;
static constexpr float kFullLoadSec = 4.0f;    // sounds up to this long live in memory
static constexpr float kPreloadSec = 1.0f;     // longer sounds: this much in memory, the rest streams
static constexpr uint32_t kFifo = 1u << 16;    // frames of stream buffer per voice (stereo)
static constexpr uint32_t kChunk = 4096;       // frames per disk read
static constexpr int kMaxWaits = 2000;         // x 0.1 ms: longest wait for the disk thread

enum Mode { kOneShot = 0, kHold = 1, kLoop = 2, kToggle = 3 };

// ---------------------------------------------------------------- WAV files
struct Sound {
    std::string path;
    uint32_t rate = 0, ch = 0, frames = 0, bits = 0;
    bool isFloat = false;
    long dataOffset = 0;
    int mode = kOneShot;
    uint8_t note = 0;
    uint32_t loopStart = 0, loopEnd = 0;   // frames, end exclusive
    uint32_t ramFrames = 0;
    std::vector<float> ram;                // first ramFrames frames, ch channels interleaved

    bool looping() const { return mode == kLoop || mode == kToggle; }
    uint32_t end() const { return looping() ? loopEnd : frames; }
    bool streamed() const { return ramFrames < end(); }
};

static uint32_t rd32(const uint8_t* p) { return p[0] | (p[1] << 8) | (p[2] << 16) | ((uint32_t)p[3] << 24); }
static uint16_t rd16(const uint8_t* p) { return p[0] | (p[1] << 8); }

static bool readWavHeader(FILE* f, Sound& s)
{
    uint8_t h[12];
    if (fread(h, 1, 12, f) != 12 || memcmp(h, "RIFF", 4) || memcmp(h + 8, "WAVE", 4)) return false;
    bool haveFmt = false;
    for (;;) {
        uint8_t c[8];
        if (fread(c, 1, 8, f) != 8) return false;
        const uint32_t size = rd32(c + 4);
        if (!memcmp(c, "fmt ", 4)) {
            uint8_t fmt[40] = {};
            if (size < 16 || fread(fmt, 1, size < 40 ? size : 40, f) < 16) return false;
            if (size > 40) fseek(f, size - 40, SEEK_CUR);
            uint16_t tag = rd16(fmt);
            if (tag == 0xFFFE && size >= 26) tag = rd16(fmt + 24);   // WAVE_FORMAT_EXTENSIBLE
            s.ch = rd16(fmt + 2); s.rate = rd32(fmt + 4); s.bits = rd16(fmt + 14);
            s.isFloat = tag == 3;
            if (!((tag == 1 && (s.bits == 16 || s.bits == 24 || s.bits == 32)) || (s.isFloat && s.bits == 32))) return false;
            if (s.ch < 1 || s.ch > 2 || s.rate == 0) return false;
            haveFmt = true;
        } else if (!memcmp(c, "data", 4)) {
            if (!haveFmt) return false;
            s.dataOffset = ftell(f);
            s.frames = size / (s.ch * s.bits / 8);
            return s.frames > 1;
        } else {
            fseek(f, size + (size & 1), SEEK_CUR);
        }
    }
}

// raw sample bytes -> floats
static void decode(const Sound& s, const uint8_t* in, float* out, size_t samples)
{
    for (size_t i = 0; i < samples; ++i) {
        if (s.isFloat) { float v; memcpy(&v, in + i * 4, 4); out[i] = v; }
        else if (s.bits == 16) out[i] = (int16_t)rd16(in + i * 2) / 32768.0f;
        else if (s.bits == 24) { const uint8_t* p = in + i * 3; out[i] = (int32_t)((p[0] << 8) | (p[1] << 16) | ((uint32_t)p[2] << 24)) / 2147483648.0f; }
        else out[i] = (int32_t)rd32(in + i * 4) / 2147483648.0f;
    }
}

static bool loadSound(Sound& s)
{
    FILE* f = fopen(s.path.c_str(), "rb");
    if (!f) return false;
    bool ok = readWavHeader(f, s);
    if (ok) {
        if (!s.looping() || s.loopEnd == 0 || s.loopEnd > s.frames) s.loopEnd = s.frames;
        if (s.loopStart >= s.loopEnd) s.loopStart = 0;
        const uint32_t full = (uint32_t)(kFullLoadSec * s.rate);
        s.ramFrames = s.end() <= full ? s.end() : (uint32_t)(kPreloadSec * s.rate);
        if (s.ramFrames > s.frames) s.ramFrames = s.frames;
        std::vector<uint8_t> raw((size_t)s.ramFrames * s.ch * s.bits / 8);
        s.ram.resize((size_t)s.ramFrames * s.ch);
        fseek(f, s.dataOffset, SEEK_SET);
        ok = fread(raw.data(), 1, raw.size(), f) == raw.size();
        if (ok) decode(s, raw.data(), s.ram.data(), s.ram.size());
    }
    fclose(f);
    return ok;
}

// ---------------------------------------------------------------- plugin
class VunduSampler : public Plugin
{
public:
    VunduSampler() : Plugin(2, 0, 0)
    {
        for (int i = 0; i < 128; ++i) fNoteToSound[i] = -1;
        for (int i = 0; i < kVoices; ++i) { fVoices[i] = Voice(); fStreams[i].buf.assign(kFifo * 2, 0.0f); }
        loadPack();
        fRun = true;
        fThread = std::thread([this] { streamLoop(); });
    }

    ~VunduSampler() override
    {
        fRun = false;
        if (fThread.joinable()) fThread.join();
    }

protected:
    const char* getLabel() const override { return DISTRHO_PLUGIN_LABEL; }
    const char* getDescription() const override { return "Sample pack made with Vundu_VST3"; }
    const char* getMaker() const override { return DISTRHO_PLUGIN_BRAND; }
    const char* getHomePage() const override { return "https://github.com/MindFarter/Vundu_VST3"; }
    const char* getLicense() const override { return "MIT"; }
    uint32_t getVersion() const override { return d_version(0, 0, 3); }

    void initParameter(uint32_t index, Parameter& p) override
    {
        p.hints = kParameterIsAutomatable;
        if (index == 0) {
            p.name = "Volume"; p.symbol = "volume"; p.unit = "dB";
            p.ranges.min = -60.0f; p.ranges.max = 6.0f; p.ranges.def = 0.0f;
        } else {
            p.hints |= kParameterIsBoolean | kParameterIsInteger;
            p.name = "Velocity"; p.symbol = "velocity";
            p.ranges.min = 0.0f; p.ranges.max = 1.0f; p.ranges.def = 1.0f;
        }
    }

    float getParameterValue(uint32_t index) const override { return index == 0 ? fVolumeDb : fUseVelocity; }
    void setParameterValue(uint32_t index, float v) override { if (index == 0) fVolumeDb = v; else fUseVelocity = v; }

    void activate() override { for (int i = 0; i < kVoices; ++i) stopVoice(i); }

    void run(const float**, float** outputs, uint32_t frames,
             const MidiEvent* ev, uint32_t evCount) override
    {
        float* outL = outputs[0];
        float* outR = outputs[1];
        std::memset(outL, 0, sizeof(float) * frames);
        std::memset(outR, 0, sizeof(float) * frames);

        uint32_t pos = 0, e = 0;
        while (pos < frames) {
            while (e < evCount && ev[e].frame <= pos) handleMidi(ev[e++]);
            const uint32_t end = (e < evCount && ev[e].frame < frames) ? ev[e].frame : frames;
            render(outL + pos, outR + pos, end - pos);
            pos = end;
        }
        while (e < evCount) handleMidi(ev[e++]);
    }

private:
    struct Voice {
        bool on = false, releasing = false, fromStream = false;
        uint8_t note = 0;
        int sound = -1;
        uint32_t idx = 0, gen = 0;
        double frac = 0.0;
        float gain = 1.0f, env = 1.0f, a[2] = {0, 0}, b[2] = {0, 0};
    };

    // one disk stream per voice: the audio thread asks (gen), the stream thread fills buf
    struct Stream {
        std::atomic<uint32_t> gen{0}, readyGen{0}, w{0}, r{0};
        std::atomic<int> sound{-1};
        std::atomic<uint32_t> startFrame{0};
        std::atomic<bool> eof{false};
        std::vector<float> buf;
    };

    void loadPack()
    {
        const char* bundle = getBundlePath();
        const char* res = bundle ? getResourcePath(bundle) : nullptr;
        if (!res) return;
        const std::string dir = std::string(res) + "/";
        FILE* f = fopen((dir + "pack.txt").c_str(), "r");
        if (!f) return;
        char line[1200];
        while (fgets(line, sizeof line, f) && fSounds.size() < 128) {
            unsigned note, mode, ls, le; int n = 0;
            if (line[0] == '#' || sscanf(line, "%u %u %u %u %n", &note, &mode, &ls, &le, &n) < 4 || note > 127 || mode > 3) continue;
            std::string file(line + n);
            while (!file.empty() && (file.back() == '\n' || file.back() == '\r')) file.pop_back();
            Sound s;
            s.path = dir + file; s.note = note; s.mode = mode; s.loopStart = ls; s.loopEnd = le;
            if (loadSound(s)) {
                fNoteToSound[note] = (int16_t)fSounds.size();
                fSounds.push_back(std::move(s));
            } else {
                d_stderr("Vundu_VST3: could not load %s", s.path.c_str());
            }
        }
        fclose(f);
    }

    // ---------------- audio thread
    void handleMidi(const MidiEvent& m)
    {
        if (m.size > 3) return;
        const uint8_t st = m.data[0] & 0xf0, note = m.data[1] & 127, vel = m.data[2] & 127;
        if (st == 0x90 && vel > 0) {
            const int s = fNoteToSound[note];
            if (s < 0) return;
            if (fSounds[s].mode == kToggle) {           // second press stops it
                bool stopped = false;
                for (Voice& v : fVoices)
                    if (v.on && !v.releasing && v.note == note) { v.releasing = true; stopped = true; }
                if (stopped) return;
            }
            startVoice(freeVoice(), s, note, fUseVelocity > 0.5f ? vel / 127.0f : 1.0f);
        } else if (st == 0x80 || (st == 0x90 && vel == 0)) {
            for (Voice& v : fVoices)
                if (v.on && v.note == note && (fSounds[v.sound].mode == kHold || fSounds[v.sound].mode == kLoop))
                    v.releasing = true;
        } else if (st == 0xb0 && (note == 120 || note == 123)) {
            for (Voice& v : fVoices) v.releasing = true;
        }
    }

    int freeVoice()
    {
        int oldest = 0;
        for (int i = 0; i < kVoices; ++i) {
            if (!fVoices[i].on) return i;
            if (fVoices[i].releasing && !fVoices[oldest].releasing) oldest = i;
        }
        return oldest;
    }

    void startVoice(int i, int s, uint8_t note, float gain)
    {
        Voice& v = fVoices[i];
        const Sound& S = fSounds[s];
        v = Voice();
        v.on = true; v.note = note; v.sound = s; v.gain = gain;
        Stream& st = fStreams[i];
        if (S.streamed()) {                      // ask for the part after the preload now
            st.sound.store(s, std::memory_order_relaxed);
            st.startFrame.store(S.ramFrames, std::memory_order_relaxed);
        } else {
            st.sound.store(-1, std::memory_order_relaxed);
        }
        v.gen = st.gen.fetch_add(1, std::memory_order_release) + 1;
        nextFrame(v, i, v.a);
        nextFrame(v, i, v.b);
    }

    void stopVoice(int i)
    {
        fVoices[i].on = false;
        fStreams[i].sound.store(-1, std::memory_order_relaxed);
        fStreams[i].gen.fetch_add(1, std::memory_order_release);
    }

    // next source frame (at the sound's own rate). false = the sound has ended.
    bool nextFrame(Voice& v, int i, float* out)
    {
        const Sound& S = fSounds[v.sound];
        if (!v.fromStream) {
            if (v.idx < S.ramFrames) {
                const float* p = &S.ram[(size_t)v.idx * S.ch];
                out[0] = p[0]; out[1] = p[S.ch > 1 ? 1 : 0];
                if (++v.idx >= S.end()) {
                    if (!S.looping()) return true;               // last frame; ends next call
                    if (!S.streamed()) v.idx = S.loopStart;      // loop held in memory
                }
                return true;
            }
            if (!S.streamed()) return false;
            v.fromStream = true;
        }
        Stream& st = fStreams[i];
        out[0] = out[1] = 0.0f;
        const uint32_t r = st.r.load(std::memory_order_relaxed);
        // Buffer empty: wait for the disk thread. When a DAW exports offline it runs faster
        // than real time, and waiting is what keeps the export complete. Capped so live play
        // can never hang; past the cap this frame is silent and playback keeps its place.
        for (int tries = 0; tries < kMaxWaits; ++tries) {
            if (st.readyGen.load(std::memory_order_acquire) == v.gen) {
                if (r != st.w.load(std::memory_order_acquire)) break;
                if (st.eof.load(std::memory_order_acquire) && r == st.w.load(std::memory_order_acquire)) return false;
            }
            std::this_thread::sleep_for(std::chrono::microseconds(100));
        }
        if (st.readyGen.load(std::memory_order_acquire) != v.gen || r == st.w.load(std::memory_order_acquire))
            return true;
        const float* p = &st.buf[(r & (kFifo - 1)) * 2];
        out[0] = p[0]; out[1] = p[1];
        st.r.store(r + 1, std::memory_order_release);
        return true;
    }

    void render(float* L, float* R, uint32_t n)
    {
        if (!n) return;
        const float master = std::pow(10.0f, fVolumeDb / 20.0f);
        const float relStep = 1.0f / (kReleaseSec * (float)getSampleRate());
        for (int vi = 0; vi < kVoices; ++vi) {
            Voice& v = fVoices[vi];
            if (!v.on) continue;
            const double step = fSounds[v.sound].rate / getSampleRate();
            for (uint32_t i = 0; i < n; ++i) {
                const float g = v.gain * v.env * master;
                const float t = (float)v.frac;   // linear interpolation between frames
                L[i] += g * (v.a[0] + t * (v.b[0] - v.a[0]));
                R[i] += g * (v.a[1] + t * (v.b[1] - v.a[1]));
                v.frac += step;
                bool alive = true;
                while (v.frac >= 1.0 && alive) {
                    v.frac -= 1.0;
                    v.a[0] = v.b[0]; v.a[1] = v.b[1];
                    alive = nextFrame(v, vi, v.b);
                }
                if (v.releasing) v.env -= relStep;
                if (!alive || v.env <= 0.0f) { stopVoice(vi); break; }
            }
        }
    }

    // ---------------- stream thread
    void streamLoop()
    {
        struct Local { uint32_t gen = 0; int sound = -1; uint32_t pos = 0; FILE* f = nullptr; };
        Local loc[kVoices];
        std::vector<uint8_t> raw;
        std::vector<float> tmp;
        while (fRun) {
            bool busy = false;
            for (int i = 0; i < kVoices; ++i) {
                Stream& st = fStreams[i];
                Local& l = loc[i];
                const uint32_t g = st.gen.load(std::memory_order_acquire);
                if (g != l.gen) {                       // new request (or stop)
                    if (l.f) { fclose(l.f); l.f = nullptr; }
                    l.gen = g;
                    l.sound = st.sound.load(std::memory_order_relaxed);
                    st.eof.store(false, std::memory_order_relaxed);
                    if (l.sound >= 0) {
                        l.f = fopen(fSounds[l.sound].path.c_str(), "rb");
                        l.pos = st.startFrame.load(std::memory_order_relaxed);
                    }
                    st.w.store(st.r.load(std::memory_order_acquire), std::memory_order_release);
                    st.readyGen.store(g, std::memory_order_release);
                }
                if (!l.f || st.eof.load(std::memory_order_relaxed)) continue;
                const Sound& S = fSounds[l.sound];
                uint32_t w = st.w.load(std::memory_order_relaxed);
                uint32_t space = kFifo - (w - st.r.load(std::memory_order_acquire));
                for (int pass = 0; pass < 4 && space >= kChunk; ++pass) {
                    if (l.pos >= S.end()) {
                        if (S.looping()) l.pos = S.loopStart;
                        else { st.eof.store(true, std::memory_order_release); break; }
                    }
                    const uint32_t n = std::min(kChunk, S.end() - l.pos);
                    const size_t bytesPerFrame = S.ch * S.bits / 8;
                    raw.resize(n * bytesPerFrame);
                    tmp.resize((size_t)n * S.ch);
                    fseek(l.f, S.dataOffset + (long)l.pos * (long)bytesPerFrame, SEEK_SET);
                    const size_t got = fread(raw.data(), bytesPerFrame, n, l.f);
                    if (got == 0) { st.eof.store(true, std::memory_order_release); break; }
                    decode(S, raw.data(), tmp.data(), got * S.ch);
                    for (size_t k = 0; k < got; ++k) {
                        float* p = &st.buf[((w + k) & (kFifo - 1)) * 2];
                        p[0] = tmp[k * S.ch];
                        p[1] = tmp[k * S.ch + (S.ch > 1 ? 1 : 0)];
                    }
                    w += got; l.pos += got; space -= got;
                    st.w.store(w, std::memory_order_release);
                    busy = true;
                }
            }
            if (!busy) std::this_thread::sleep_for(std::chrono::milliseconds(2));
        }
        for (Local& l : loc) if (l.f) fclose(l.f);
    }

    std::vector<Sound> fSounds;
    int16_t fNoteToSound[128];
    Voice fVoices[kVoices];
    Stream fStreams[kVoices];
    std::thread fThread;
    std::atomic<bool> fRun{false};
    float fVolumeDb = 0.0f;
    float fUseVelocity = 1.0f;

    DISTRHO_DECLARE_NON_COPYABLE_WITH_LEAK_DETECTOR(VunduSampler)
};

Plugin* createPlugin() { return new VunduSampler(); }

END_NAMESPACE_DISTRHO
