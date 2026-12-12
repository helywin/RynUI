#pragma once

#include <ryn/reactive.hpp>
#include <ryn/string.hpp>
#include <ryn/ui_dispatcher.hpp>

#include <cstdint>
#include <memory>
#include <optional>
#include <thread>
#include <vector>

namespace rynui::desktop {

struct Reading final {
    std::optional<double> cpu;
    std::optional<double> memory;
    std::optional<double> temperature;
    std::optional<double> totalMemoryGiB;
    ryn::String time;
    friend bool operator==(const Reading&, const Reading&) = default;
};

struct LogEntry final {
    ryn::String key;
    ryn::String time;
    ryn::String event;
    Reading snapshot;
    friend bool operator==(const LogEntry&, const LogEntry&) = default;
};

class Monitor final : public std::enable_shared_from_this<Monitor> {
public:
    static constexpr std::size_t logLimit = 60;
    ryn::Signal<bool> running{false};
    ryn::Signal<Reading> reading{Reading{}};
    ryn::Signal<std::vector<LogEntry>> log{std::vector<LogEntry>{}};

    void start(const ryn::UiDispatcher& ui);
    void stop();
    void clear();

    // The same reducer accepts a live source or deterministic input in a headless test.
    std::uint64_t begin();
    void receive(std::uint64_t generation, Reading value);

private:
    void record(ryn::String event, const Reading& value);
    std::uint64_t generation_{};
    std::uint64_t sequence_{};
    std::jthread sampler_;
};

ryn::String localTime();

} // namespace rynui::desktop
