#include "runtime/ui_dispatcher.hpp"

#include <ryn/reactive.hpp>

#include <algorithm>
#include <atomic>
#include <list>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <utility>

namespace ryn::detail {

struct UiLifetime final {
    std::shared_ptr<UiLifetime> parent;
    std::atomic_bool active{true};
};

struct UiRevision final {
    std::optional<std::uint64_t> accepted;
};

namespace {

bool valid(const std::shared_ptr<UiLifetime>& lifetime) {
    for (auto* current = lifetime.get(); current; current = current->parent.get()) {
        if (!current->active.load()) {
            return false;
        }
    }
    return true;
}

} // namespace

struct UiPending final {
    std::shared_ptr<UiLifetime> lifetime;
    std::shared_ptr<UiRevision> stream;
    std::uint64_t revision{};
    std::function<void()> task;
};

struct UiQueue final {
    ReactiveOwner owner;
    std::mutex mutex;
    std::list<UiPending> pending;
    std::size_t capacity{};
    DispatchStats stats;
    bool closed{};
    // The platform wake has its own lifetime barrier. Never invoke it under the queue lock.
    std::mutex wake_mutex;
    std::function<void()> wake;

    void notify() {
        std::lock_guard lock(wake_mutex);
        if (wake) {
            wake();
        }
    }

    PostResult enqueue(UiPending item) {
        if (!item.task) {
            throw std::invalid_argument("Missing UI callback");
        }
        bool notify_owner = false;
        {
            std::lock_guard lock(mutex);
            if (closed || !valid(item.lifetime)) {
                ++stats.cancelled;
                return PostResult::Closed;
            }
            if (item.stream) {
                auto& accepted = item.stream->accepted;
                if (accepted && item.revision <= *accepted) {
                    ++stats.stale;
                    return PostResult::Stale;
                }
                const auto found = std::find_if(pending.begin(), pending.end(),
                                                [&](const UiPending& task) { return task.stream == item.stream; });
                if (found != pending.end()) {
                    // Release the replaced capture after unlocking, even if it posts another message.
                    accepted = item.revision;
                    found->revision = item.revision;
                    found->task.swap(item.task);
                    pending.splice(pending.end(), pending, found);
                    ++stats.coalesced;
                    return PostResult::Coalesced;
                }
            }
            if (pending.size() == capacity) {
                ++stats.full;
                return PostResult::Full;
            }
            notify_owner = pending.empty();
            pending.push_back(std::move(item));
            if (auto& entry = pending.back(); entry.stream) {
                entry.stream->accepted = entry.revision;
            }
            ++stats.queued;
        }
        if (notify_owner) {
            notify();
        }
        return PostResult::Queued;
    }
};

UiMailbox::UiMailbox(std::size_t capacity, std::function<void()> wake) : queue_(std::make_shared<UiQueue>()) {
    if (!capacity) {
        throw std::invalid_argument("UI queue capacity must be positive");
    }
    queue_->capacity = capacity;
    queue_->wake = std::move(wake);
}

UiMailbox::~UiMailbox() {
    close();
}

UiDispatcher UiMailbox::dispatcher() const {
    UiDispatcher result;
    result.queue_ = queue_;
    return result;
}

void UiMailbox::close() {
    queue_->owner.check();
    std::list<UiPending> discarded;
    {
        std::lock_guard lock(queue_->mutex);
        queue_->closed = true;
        queue_->stats.cancelled += queue_->pending.size();
        discarded.swap(queue_->pending);
    }
    std::function<void()> retired;
    std::lock_guard lock(queue_->wake_mutex);
    retired.swap(queue_->wake);
}

std::size_t UiMailbox::drain(std::size_t limit) {
    queue_->owner.check();
    if (draining_ || !limit) {
        throw std::logic_error("Invalid UI queue drain");
    }
    std::list<UiPending> work;
    bool pending = false;
    {
        std::lock_guard lock(queue_->mutex);
        auto& source = queue_->pending;
        if (source.empty()) {
            return 0;
        }
        while (!source.empty() && work.size() < limit) {
            work.splice(work.end(), source, source.begin());
        }
        pending = !source.empty();
    }
    if (pending) {
        queue_->notify();
    }
    draining_ = true;

    struct Reset {
        bool& flag;

        ~Reset() {
            flag = false;
        }
    } reset{draining_};

    std::size_t executed{};
    batch([&] {
        for (auto& item : work) {
            {
                std::lock_guard lock(queue_->mutex);
                if (queue_->closed || !valid(item.lifetime)) {
                    ++queue_->stats.cancelled;
                    continue;
                }
                if (item.stream && item.stream->accepted != item.revision) {
                    ++queue_->stats.stale;
                    continue;
                }
                ++queue_->stats.executed;
            }
            item.task();
            ++executed;
        }
    });
    return executed;
}

} // namespace ryn::detail

namespace ryn {

PostResult UiDispatcher::post(std::function<void()> task) const {
    const auto queue = queue_.lock();
    return queue ? queue->enqueue({lifetime_, {}, 0, std::move(task)}) : PostResult::Closed;
}

UiDispatcher UiDispatcher::scoped(Scope& scope) const {
    const auto queue = queue_.lock();
    if (!queue) {
        return {};
    }
    queue->owner.check();
    auto result = *this;
    result.lifetime_ = std::make_shared<detail::UiLifetime>();
    result.lifetime_->parent = lifetime_;
    scope.on_cleanup([lifetime = result.lifetime_] { lifetime->active.store(false); });
    return result;
}

OwnerThreadPost UiDispatcher::ownerPost() const {
    return [target = *this](std::function<void()> task) {
        if (target.post(std::move(task)) == PostResult::Full) {
            throw std::overflow_error("UI queue is full");
        }
    };
}

DispatchStats UiDispatcher::stats() const {
    const auto queue = queue_.lock();
    if (!queue) {
        return {};
    }
    std::lock_guard lock(queue->mutex);
    auto stats = queue->stats;
    stats.pending = queue->pending.size();
    return stats;
}

UiLatest UiDispatcher::latest() const {
    return UiLatest(*this);
}

UiLatest::UiLatest(UiDispatcher target)
    : target_(std::move(target)), revision_(std::make_shared<detail::UiRevision>()) {}

PostResult UiLatest::post(std::uint64_t revision, std::function<void()> task) const {
    const auto queue = target_.queue_.lock();
    return queue ? queue->enqueue({target_.lifetime_, revision_, revision, std::move(task)}) : PostResult::Closed;
}

} // namespace ryn
