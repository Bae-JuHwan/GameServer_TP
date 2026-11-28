#pragma once
#include <chrono>
#include <fstream>
#include <mutex>

// Enabled only by the explicit local-only --load-test server argument.
inline bool& LoadTestMode() { static bool enabled = false; return enabled; }
inline bool& LoadTestSynchronousSend() { static bool enabled = false; return enabled; }
inline std::ofstream& MoveMetrics() { static std::ofstream stream; return stream; }
inline std::mutex& MetricsMutex() { static std::mutex mutex; return mutex; }
using MetricsClock = std::chrono::steady_clock;
inline double Milliseconds(MetricsClock::duration duration)
{
    return std::chrono::duration<double, std::milli>(duration).count();
}

struct MoveMeasurement {
    MetricsClock::time_point start = MetricsClock::now();
    int playerId;
    double waitMs = 0, lockedMs = 0, broadcastMs = 0, visibilityMs = 0;
    bool accepted = false;
    explicit MoveMeasurement(int id) : playerId(id) {}
    ~MoveMeasurement()
    {
        if (!LoadTestMode()) return;
        const double total = Milliseconds(MetricsClock::now() - start);
        const auto epoch = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::system_clock::now().time_since_epoch()).count();
        std::lock_guard<std::mutex> lock(MetricsMutex());
        MoveMetrics() << epoch << ',' << playerId << ',' << total << ','
            << waitMs << ',' << lockedMs << ',' << accepted << ','
            << broadcastMs << ',' << visibilityMs << std::endl;
    }
};

// Declare after acquiring clientsMutex, so timing ends before it is released.
struct MoveLockMeasurement {
    MoveMeasurement& measurement;
    MetricsClock::time_point acquired = MetricsClock::now();
    MoveLockMeasurement(MoveMeasurement& m, MetricsClock::time_point waiting) : measurement(m)
    { measurement.waitMs = Milliseconds(acquired - waiting); }
    ~MoveLockMeasurement() { measurement.lockedMs = Milliseconds(MetricsClock::now() - acquired); }
};
