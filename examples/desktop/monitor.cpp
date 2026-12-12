#include "monitor.hpp"

#include <ctime>
#include <string>
#include <utility>

namespace rynui::desktop {

ryn::String localTime() {
    const auto now = std::time(nullptr);
    std::tm local{};
#ifdef _WIN32
    localtime_s(&local, &now);
#else
    localtime_r(&now, &local);
#endif
    char buffer[16]{};
    std::strftime(buffer, sizeof(buffer), "%H:%M:%S", &local);
    return ryn::String::from_utf8(buffer).value();
}

void Monitor::record(ryn::String event, const Reading& value) {
    auto entries = log.get();
    if (entries.size() == logLimit) {
        entries.pop_back();
    }
    entries.insert(entries.begin(), LogEntry{ryn::String::from_utf8(std::to_string(++sequence_)).value(),
                                             value.time.empty() ? localTime() : value.time, std::move(event), value});
    log.set(std::move(entries));
}

std::uint64_t Monitor::begin() {
    if (!running.get()) {
        ++generation_;
        ryn::batch([&] {
            running.set(true);
            reading.set({});
            record(u8"开始采集", {});
        });
    }
    return generation_;
}

void Monitor::receive(std::uint64_t generation, Reading value) {
    if (!running.get() || generation != generation_) {
        return;
    }
    ryn::batch([&] {
        record(u8"系统采样", value);
        reading.set(std::move(value));
    });
}

void Monitor::stop() {
    if (!running.get()) {
        return;
    }
    sampler_.request_stop();
    ryn::batch([&] {
        running.set(false);
        record(u8"暂停采集", {});
    });
}

void Monitor::clear() {
    log.set({});
}

} // namespace rynui::desktop
