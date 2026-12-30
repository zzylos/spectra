// Streaming, peak-preserving STFT for Spectra. FFTW plans are private to each
// analysis. After finish(), the data are immutable and safe to render concurrently.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <vector>

// Fedora's desktop includes the FFTW runtime, without requiring a -devel package.
#if __has_include(<fftw3.h>)
#include <fftw3.h>
#else
extern "C" {
using fftwf_complex = float[2];
using fftwf_plan = struct fftwf_plan_s *;
fftwf_plan fftwf_plan_dft_r2c_1d(int, float *, fftwf_complex *, unsigned);
void fftwf_execute(const fftwf_plan);
void fftwf_destroy_plan(fftwf_plan);
}
constexpr unsigned FFTW_ESTIMATE = 1U << 6;
#endif

namespace {
constexpr int fftSize = 8192;
constexpr int bins = fftSize / 2 + 1;
constexpr int maxColumns = 16384;
constexpr int paletteSize = 1024;
constexpr double pi = 3.14159265358979323846;
using Sample = std::int64_t;
using Column = std::vector<std::uint16_t>;
std::mutex plannerLock;

// Reduce over the source bins covered by one output pixel. At magnification,
// interpolate between adjacent bin centres. Low levels remain in dB throughout.
struct Span {
    int first, last;
    float fraction;

    Span(double left, double right, int count) {
        const int limit = count - 1;
        if (right - left >= 1.0) {
            first = std::clamp(int(std::ceil(left)), 0, limit);
            last = std::clamp(int(std::ceil(right)) - 1, first, limit);
            fraction = 0.0f;
        } else {
            const double at = std::clamp((right + left) * 0.5, 0.0, double(limit));
            first = int(at);
            fraction = float(at - first);
            last = fraction > 0 ? std::min(first + 1, limit) : first;
        }
    }

    template<typename T>
    float reduce(const T *values) const {
        if (fraction > 0)
            return values[first] * (1 - fraction) + values[last] * fraction;
        return *std::max_element(values + first, values + last + 1);
    }
};

class Spectrum {
    const int channels, selected, length;
    const float ampScale;
    std::vector<float> hann, buffer, input, peaks;
    std::unique_ptr<fftwf_complex[]> output;
    fftwf_plan plan;

    // The duration hint affects only horizontal resolution. Never truncate or
    // pad to match container metadata. Work in decoded sample frames.
    Sample frames = 0, bufferStart, stride;
    int subIndex = 0, subCount;
    std::vector<Column> columns;

    void setHops() {
        // At least 75% overlap, even for an hours-long recording. Every time
        // bucket keeps the maximum power independently at each frequency.
        subCount = int(1 + (stride - 1) / (length / 4));
    }

    Sample bucketStart() const { return Sample(columns.size()) * stride; }

    Sample centre() const {
        return bucketStart() + ((2LL * subIndex + 1) * stride) / (2LL * subCount);
    }

    void transform(Sample mid) {
        const float *start = buffer.data() + (mid - length / 2 - bufferStart) * channels;
        const int first = selected == -1 ? 0 : selected;
        const int end = selected == -1 ? channels : selected + 1;
        for (int ch = first; ch < end; ++ch) {
            for (int i = 0; i < length; ++i) {
                const float v = start[i * channels + ch];
                input[i] = std::isfinite(v) ? v * hann[i] : 0.0f;
            }
            fftwf_execute(plan);
            for (int k = 0; k < bins; ++k) {
                const auto &z = output[k];
                peaks[k] = std::max(peaks[k], z[0] * z[0] + z[1] * z[1]);
            }
        }
    }

    void commitColumn() {
        auto &col = columns.emplace_back(bins);
        // Periodic Hann coherent gain = 1/2. A full-scale bin-centred sine
        // reads 0 dBFS. DC and Nyquist have no paired negative frequency.
        peaks[0] *= 0.25f;
        peaks[bins - 1] *= 0.25f;
        for (int k = 0; k < bins; ++k) {
            const float power = peaks[k] * ampScale * ampScale;
            const float level = 10.0f * std::log10(std::max(1e-20f, power));
            col[k] = std::uint16_t(std::clamp((level + 200.0f) * 128.0f + 0.5f, 0.0f, 65535.0f));
        }
        std::fill(peaks.begin(), peaks.end(), 0.0f);
        subIndex = 0;

        // Bound memory if the file is longer than reported, or has no duration.
        if (columns.size() == maxColumns) {
            for (int i = 0; i < maxColumns / 2; ++i) {
                const auto &a = columns[2 * i], &b = columns[2 * i + 1];
                for (int k = 0; k < bins; ++k)
                    columns[i][k] = std::max(a[k], b[k]);
            }
            columns.resize(maxColumns / 2);
            stride *= 2;
            setHops();
        }
    }

    void advance() {
        transform(centre());
        if (++subIndex == subCount)
            commitColumn();
    }

    Span timeSpan(int x, int width) const {
        const double step = double(frames) / double(stride) / width;
        Span span(x * step - 0.5, (x + 1) * step - 0.5, int(columns.size()));
        if (x == width - 1 && step >= 1.0)
            span.last = int(columns.size()) - 1;
        return span;
    }

    static Span freqSpan(int y, int height, double logMin) {
        auto coord = [=](int row) {
            const double ratio = double(height - row) / height;
            return (bins - 1) * (logMin > 0 ? std::pow(logMin, 1.0 - ratio) : ratio);
        };
        Span span(coord(y + 1), coord(y), bins);
        if (y == 0 && coord(y) - coord(y + 1) >= 1.0)
            span.last = bins - 1;
        return span;
    }

    void slice(int x, int width, float *dst) const {
        const auto s = timeSpan(x, width);
        const auto &a = columns[s.first];
        if (s.fraction > 0) {
            const auto &b = columns[s.last];
            for (int i = 0; i < bins; ++i)
                dst[i] = (1 - s.fraction) * a[i] + s.fraction * b[i];
        } else {
            std::copy(a.begin(), a.end(), dst);
            for (int j = s.first + 1; j <= s.last; ++j) {
                const auto &b = columns[j];
                for (int i = 0; i < bins; ++i)
                    dst[i] = std::max(dst[i], float(b[i]));
            }
        }
    }

public:
    Spectrum(int nc, int ch, int win, Sample estimate)
        : channels(nc), selected(ch), length(win), ampScale(4.0f / win),
          hann(win), buffer(win / 2 * nc, 0), input(fftSize, 0), peaks(bins, 0),
          output(new fftwf_complex[bins]), bufferStart(-win / 2),
          stride(std::max<Sample>(1, estimate > 0 ? estimate / 8192 : win / 64)) {
        setHops();
        columns.reserve(maxColumns);
        for (int i = 0; i < win; ++i)
            hann[i] = float(0.5 - 0.5 * std::cos(2 * pi * i / win));
        std::lock_guard guard(plannerLock);
        plan = fftwf_plan_dft_r2c_1d(fftSize, input.data(), output.get(), FFTW_ESTIMATE);
        if (!plan)
            throw std::runtime_error("FFTW could not initialize");
    }

    Spectrum(const Spectrum &) = delete;
    Spectrum &operator=(const Spectrum &) = delete;

    ~Spectrum() {
        std::lock_guard guard(plannerLock);
        fftwf_destroy_plan(plan);
    }

    void add(const float *samples, int count) {
        buffer.insert(buffer.end(), samples, samples + count * channels);
        frames += count;
        while (centre() + length / 2 <= frames)
            advance();
        // A short final bucket may need an earlier centre than planned.
        const Sample keepFrom = (subIndex ? centre() : bucketStart()) - length / 2;
        buffer.erase(buffer.begin(), buffer.begin() + (keepFrom - bufferStart) * channels);
        bufferStart = keepFrom;
    }

    int finish() {
        // Include both edges, including files shorter than a single window.
        if (frames == 0)
            return 0;
        buffer.resize(buffer.size() + length / 2 * channels, 0);
        while (centre() < frames)
            advance();
        if (subIndex)
            commitColumn();
        else if (bucketStart() < frames) {
            transform(bucketStart() + (frames - bucketStart()) / 2);
            commitColumn();
        }
        buffer.clear();
        return int(columns.size());
    }

    float value(int x, int y, int w, int h, double low) const {
        float column[bins];
        slice(x, w, column);
        return freqSpan(y, h, low).reduce(column) / 128.0f - 200.0f;
    }

    void render(int w, int h, double low, int floorDb, const std::uint32_t *lut,
                std::uint32_t *dest) const {
        std::vector<Span> rows;
        rows.reserve(h);
        for (int y = 0; y < h; ++y)
            rows.emplace_back(freqSpan(y, h, low));
        const float scale = (paletteSize - 1) / float(-floorDb);
        // A small tile keeps writes to the row-major QImage cache-friendly.
        constexpr int tile = 32;
        std::vector<std::uint32_t> pixels(h * tile);
        float column[bins];
        for (int x0 = 0; x0 < w; x0 += tile) {
            const int n = std::min(tile, w - x0);
            for (int x = 0; x < n; ++x) {
                slice(x0 + x, w, column);
                for (int y = 0; y < h; ++y) {
                    const float db = rows[y].reduce(column) / 128.0f - 200.0f;
                    const int v = std::clamp(int((db - floorDb) * scale + 0.5f), 0, paletteSize - 1);
                    pixels[y * tile + x] = lut[v];
                }
            }
            for (int y = 0; y < h; ++y)
                std::copy_n(pixels.data() + y * tile, n, dest + y * w + x0);
        }
    }
};
} // namespace

// Minimal C ABI for ctypes. No C++ exception may escape into the Python runtime.
extern "C" {
Spectrum *spectrum_create(int nc, int ch, int win, std::int64_t estimate) {
    if (nc < 1 || nc > 64 || ch < -1 || ch >= nc || win < 32 || win > fftSize ||
        estimate < 0 || estimate > (1LL << 46))
        return nullptr;
    try { return new Spectrum(nc, ch, win, estimate); } catch (...) { return nullptr; }
}
void spectrum_free(Spectrum *s) { delete s; }
int spectrum_feed(Spectrum *s, const float *data, int count) {
    try { s->add(data, count); return 1; } catch (...) { return 0; }
}
int spectrum_finish(Spectrum *s) {
    try { return s->finish(); } catch (...) { return -1; }
}
float spectrum_value(const Spectrum *s, int x, int y, int w, int h, double low) {
    return s->value(x, y, w, h, low);
}
int spectrum_render(const Spectrum *s, int w, int h, double low, int floorDb,
                    const std::uint32_t *colors, std::uint32_t *dest) {
    try { s->render(w, h, low, floorDb, colors, dest); return 1; } catch (...) { return 0; }
}
}
