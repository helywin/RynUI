#pragma once

#include <ryn/form.hpp>

#include <optional>
#include <vector>

namespace rynui::desktop {

enum class DeviceStatus { Online, Maintenance, Offline };

struct Device final {
    ryn::String id;
    ryn::String name;
    ryn::String area;
    DeviceStatus status{};
    friend bool operator==(const Device&, const Device&) = default;
};

class Devices final {
public:
    static constexpr std::size_t pageSize = 6;

    Devices();
    ryn::Signal<std::vector<Device>> rows;
    ryn::Signal<ryn::String> query{ryn::String{}};
    ryn::Signal<ryn::SelectSelection> filter{ryn::SelectSelection{}};
    ryn::Signal<std::size_t> page{1};
    ryn::Signal<bool> editing{false};
    ryn::Signal<ryn::String> editId{ryn::String{}};
    ryn::FormRef form;
    ryn::FormField<ryn::String> name;
    ryn::FormField<ryn::String> area;
    ryn::FormField<ryn::SelectSelection> status;

    [[nodiscard]] std::vector<Device> filtered() const;
    void search(ryn::String text);
    void select(ryn::SelectSelection value);
    void reset();
    void edit(const Device& device);
    void cancel();
    void save();

private:
    std::size_t next_id_{};
};

ryn::String statusLabel(DeviceStatus status);
ryn::SelectSelection selection(DeviceStatus status);

} // namespace rynui::desktop
