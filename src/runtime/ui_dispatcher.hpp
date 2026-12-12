#pragma once

#include <ryn/ui_dispatcher.hpp>

namespace ryn::detail {

class UiMailbox final {
public:
    UiMailbox(std::size_t capacity, std::function<void()> wake);
    UiMailbox(const UiMailbox&) = delete;
    UiMailbox& operator=(const UiMailbox&) = delete;
    ~UiMailbox();

    [[nodiscard]] UiDispatcher dispatcher() const;
    std::size_t drain(std::size_t limit);
    void close();

private:
    std::shared_ptr<UiQueue> queue_;
    bool draining_{};
};

} // namespace ryn::detail
