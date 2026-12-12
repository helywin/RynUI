#include "monitor.hpp"

#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <string>
#include <utility>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#endif

namespace rynui::desktop {
namespace {

struct CpuTime final {
    std::uint64_t total;
    std::uint64_t idle;
};

void memory(Reading& value, std::uint64_t total, std::uint64_t available) {
    if (total > 0 && available <= total) {
        value.totalMemoryGiB = static_cast<double>(total) / (1024.0 * 1024.0 * 1024.0);
        value.memory = 100.0 * static_cast<double>(total - available) / static_cast<double>(total);
    }
}

#ifdef _WIN32
std::uint64_t ticks(FILETIME time) {
    return (static_cast<std::uint64_t>(time.dwHighDateTime) << 32) | time.dwLowDateTime;
}

std::optional<CpuTime> sample(Reading& value) {
    MEMORYSTATUSEX status{};
    status.dwLength = sizeof(status);
    if (GlobalMemoryStatusEx(&status)) {
        memory(value, status.ullTotalPhys, status.ullAvailPhys);
    }
    FILETIME idle{};
    FILETIME kernel{};
    FILETIME user{};
    if (!GetSystemTimes(&idle, &kernel, &user)) {
        return {};
    }
    return CpuTime{ticks(kernel) + ticks(user), ticks(idle)};
}
#elif defined(__linux__)
std::filesystem::path cpuSensor() {
    std::error_code error;
    std::filesystem::directory_iterator zone("/sys/class/thermal", error);
    for (; !error && zone != std::filesystem::directory_iterator{}; zone.increment(error)) {
        if (!zone->path().filename().string().starts_with("thermal_zone")) {
            continue;
        }
        std::string name;
        if (std::ifstream(zone->path() / "type") >> name &&
            (name == "x86_pkg_temp" || name == "cpu-thermal" || name == "cpu_thermal")) {
            return zone->path() / "temp";
        }
    }
    return {};
}

std::optional<CpuTime> sample(Reading& value) {
    std::ifstream info("/proc/meminfo");
    std::uint64_t total{};
    std::uint64_t available{};
    std::string name;
    std::string unit;
    std::uint64_t count{};
    while (info >> name >> count >> unit) {
        if (name == "MemTotal:") {
            total = count;
        } else if (name == "MemAvailable:") {
            available = count;
            memory(value, total * 1024, available * 1024);
            break;
        }
    }
    // Each sampling session has its own worker. Rediscover sensors only on restart.
    static thread_local const auto sensor = cpuSensor();
    double milli{};
    if (!sensor.empty() && std::ifstream(sensor) >> milli) {
        value.temperature = milli / 1000.0;
    }
    std::ifstream cpu("/proc/stat");
    std::uint64_t user{};
    std::uint64_t nice{};
    std::uint64_t system{};
    std::uint64_t idle{};
    std::uint64_t wait{};
    std::uint64_t irq{};
    std::uint64_t soft{};
    std::uint64_t steal{};
    if (cpu >> name >> user >> nice >> system >> idle >> wait >> irq >> soft >> steal && name == "cpu") {
        return CpuTime{user + nice + system + idle + wait + irq + soft + steal, idle + wait};
    }
    return {};
}
#else
std::optional<CpuTime> sample(Reading&) {
    return {};
}
#endif

} // namespace

void Monitor::start(const ryn::UiDispatcher& ui) {
    if (running.get()) {
        return;
    }
    sampler_ = std::jthread([stream = ui.latest(), weak = weak_from_this(), session = begin()](std::stop_token stop) {
        std::mutex mutex;
        std::condition_variable_any timer;
        std::optional<CpuTime> previous;
        std::uint64_t revision{};
        while (!stop.stop_requested()) {
            Reading value;
            value.time = localTime();
            const auto current = sample(value);
            if (previous && current && current->total > previous->total && current->idle >= previous->idle) {
                const auto total = current->total - previous->total;
                const auto idle = current->idle - previous->idle;
                if (idle <= total) {
                    value.cpu = 100.0 * static_cast<double>(total - idle) / static_cast<double>(total);
                }
            }
            previous = current;
            const auto result = stream.post(++revision, [weak, session, value = std::move(value)] {
                if (auto owner = weak.lock()) {
                    owner->receive(session, value);
                }
            });
            if (result == ryn::PostResult::Closed) {
                break;
            }
            std::unique_lock lock(mutex);
            timer.wait_for(lock, stop, std::chrono::seconds(1), [] { return false; });
        }
    });
}

} // namespace rynui::desktop
