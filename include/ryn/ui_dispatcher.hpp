#pragma once

#include <ryn/async_options.hpp>

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>

namespace ryn {

class Scope;
class UiLatest;

namespace detail {
struct UiQueue;
struct UiLifetime;
struct UiRevision;
class UiMailbox;
} // namespace detail

enum class PostResult { Queued, Coalesced, Stale, Full, Closed };

struct DispatchStats final {
    std::size_t pending{};
    std::uint64_t queued{};
    std::uint64_t coalesced{};
    std::uint64_t stale{};
    std::uint64_t full{};
    std::uint64_t cancelled{};
    std::uint64_t executed{};
};

// Copy this handle to a worker. Only the queued callback executes on the UI thread.
class UiDispatcher final {
public:
    UiDispatcher() = default;
    [[nodiscard]] PostResult post(std::function<void()> task) const;
    [[nodiscard]] UiLatest latest() const;
    [[nodiscard]] UiDispatcher scoped(Scope& scope) const;
    [[nodiscard]] OwnerThreadPost ownerPost() const;
    [[nodiscard]] DispatchStats stats() const;

private:
    friend class detail::UiMailbox;
    friend class UiLatest;

    std::weak_ptr<detail::UiQueue> queue_;
    std::shared_ptr<detail::UiLifetime> lifetime_;
};

// Each call to latest() creates one independent stream. Copies share its revision.
class UiLatest final {
public:
    [[nodiscard]] PostResult post(std::uint64_t revision, std::function<void()> task) const;

private:
    friend class UiDispatcher;
    explicit UiLatest(UiDispatcher target);

    UiDispatcher target_;
    std::shared_ptr<detail::UiRevision> revision_;
};

} // namespace ryn
