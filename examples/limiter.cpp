#include <vector>
#include <mutex>
#include <cmath>
#include <stdexcept>

class Limiter {
public:
    explicit Limiter(float threshold) : threshold_(threshold) {}

    void prepare(int maxBlockSize) {
        scratch_.resize(maxBlockSize);
    }

    void process(float* buffer, int numSamples) {
        std::lock_guard<std::mutex> lock(mutex_);
        for (int i = 0; i < numSamples; ++i) {
            float level = std::fabs(buffer[i]);
            envelope_ = level > envelope_ ? level : envelope_ * release_;
            if (envelope_ > threshold_)
                buffer[i] *= threshold_ / envelope_;
        }
        history_.push_back(envelope_);
    }

    float getGainReduction() const {
        return envelope_ > threshold_ ? threshold_ / envelope_ : 1.0f;
    }

    void setThreshold(float t) {
        if (t <= 0.0f) throw std::invalid_argument("threshold must be positive");
        threshold_ = t;
    }

private:
    float threshold_;
    float release_ = 0.999f;
    float envelope_ = 0.0f;
    std::vector<float> scratch_;
    std::vector<float> history_;
    std::mutex mutex_;
};
