#include "runtime/ui_dispatcher.hpp"

#include <ryn/reactive.hpp>
#include <ryn/ui_dispatcher.hpp>

#include <atomic>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

namespace {

using ryn::PostResult;

void require(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

void test_capacity_order_and_revisions() {
    int wakes{};
    ryn::detail::UiMailbox inbox(3, [&] { ++wakes; });
    auto ui = inbox.dispatcher();
    auto first = ui.latest();
    auto second = ui.latest();
    std::vector<int> order;
    require(first.post(0, [&] { order.push_back(0); }) == PostResult::Queued, "initial revision");
    require(ui.post([&] { order.push_back(1); }) == PostResult::Queued, "event 1");
    require(ui.post([&] { order.push_back(2); }) == PostResult::Queued, "event 2");
    require(second.post(7, [] {}) == PostResult::Full, "queue overflow");
    require(first.post(3, [&] { order.push_back(3); }) == PostResult::Coalesced, "replacement while full");
    require(first.post(2, [] {}) == PostResult::Stale, "stale revision accepted");
    bool overflow{};
    try {
        ui.ownerPost()([] {});
    } catch (const std::overflow_error&) {
        overflow = true;
    }
    require(overflow && wakes == 1 && order.empty(), "capacity, wake or inline delivery");
    require(inbox.drain(2) == 2 && wakes == 2 && order == std::vector<int>{1, 2}, "budget or FIFO");
    require(second.post(7, [&] { order.push_back(4); }) == PostResult::Queued, "retry after full");
    require(inbox.drain(3) == 2 && order == std::vector<int>{1, 2, 3, 4}, "independent streams");
    require(first.post(3, [] {}) == PostResult::Stale, "duplicate accepted after drain");
    const auto stats = ui.stats();
    require(stats.pending == 0 && stats.queued == 4 && stats.executed == 4 && stats.coalesced == 1 &&
                stats.stale == 2 && stats.full == 2,
            "queue telemetry");
}

void test_cancellation_and_batch() {
    ryn::detail::UiMailbox inbox(8, [] {});
    auto ui = inbox.dispatcher();
    ryn::Scope target;
    ryn::Scope nested;
    auto child = ui.scoped(target).scoped(nested);
    ryn::Scope owner;
    ryn::Signal<int> value{0};
    std::vector<int> seen;
    const auto observer = ryn::effect(owner, [&] { seen.push_back(value.get()); });
    ui.ownerPost()([&] {
        target.dispose();
        value.set(1);
        ui.ownerPost()([&] { value.set(3); });
    });
    child.ownerPost()([&] { value.set(-1); });
    ui.ownerPost()([&] { value.set(2); });
    require(inbox.drain(8) == 2 && seen == std::vector<int>{0, 2}, "retired target or recursive drain");
    require(child.post([] {}) == PostResult::Closed && ui.stats().cancelled == 2, "scope cancellation");
    require(inbox.drain(8) == 1 && value.get() == 3 && observer.active(), "deferred nested post");
    ui.ownerPost()([&] { inbox.close(); });
    ui.ownerPost()([&] { value.set(4); });
    require(inbox.drain(8) == 1 && value.get() == 3 && ui.stats().cancelled == 3, "close in batch");
}

void test_worker_and_retirement() {
    ryn::Signal<int> value{2};
    ryn::Memo<int> twice([&] { return value.get() * 2; });
    ryn::Scope owner;
    ryn::UiDispatcher ui;
    std::atomic_int wakes{};
    {
        ryn::detail::UiMailbox inbox(8, [&] { ++wakes; });
        ui = inbox.dispatcher();
        int rejected{};
        auto expect_failure = [&](auto callback) {
            try {
                callback();
            } catch (const std::logic_error&) {
                ++rejected;
            }
        };
        std::thread worker([&] {
            expect_failure([&] { static_cast<void>(twice.get()); });
            expect_failure([&] { owner.dispose(); });
            expect_failure([&] { owner.on_cleanup([] {}); });
            expect_failure([&] { static_cast<void>(ui.scoped(owner)); });
            expect_failure([&] { inbox.drain(1); });
            ui.ownerPost()([&] { value.set(3); });
        });
        worker.join();
        require(rejected == 5 && owner.active() && twice.get() == 4 && wakes == 1, "worker crossed UI boundary");
        require(inbox.drain(1) == 1 && twice.get() == 6, "worker message was not applied");
        std::atomic_bool started{};
        std::thread producer([&] {
            auto stream = ui.latest();
            std::uint64_t version{};
            while (stream.post(++version, [] {}) != PostResult::Closed) {
                started.store(true);
            }
        });
        while (!started.load()) {
            std::this_thread::yield();
        }
        inbox.close();
        producer.join();
        require(ui.stats().pending == 0, "pending work after close");
    }
    require(ui.post([] {}) == PostResult::Closed, "stale dispatcher");
}

} // namespace

int main() {
    try {
        test_capacity_order_and_revisions();
        test_cancellation_and_batch();
        test_worker_and_retirement();
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
