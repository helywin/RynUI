#include "devices.hpp"

#include <algorithm>
#include <string>
#include <utility>

namespace rynui::desktop {
namespace {

std::vector<Device> exampleRows() {
    return {{u8"DV-001", u8"边缘计算网关", u8"一号车间", DeviceStatus::Online},
            {u8"DV-002", u8"温湿度传感器", u8"原料仓库", DeviceStatus::Online},
            {u8"DV-003", u8"视觉检测站", u8"二号车间", DeviceStatus::Maintenance},
            {u8"DV-004", u8"能耗采集器", u8"配电室", DeviceStatus::Offline},
            {u8"DV-005", u8"输送线控制器", u8"一号车间", DeviceStatus::Online},
            {u8"DV-006", u8"包装线终端", u8"成品仓库", DeviceStatus::Online},
            {u8"DV-007", u8"压力传感器", u8"二号车间", DeviceStatus::Online},
            {u8"DV-008", u8"冷却机组", u8"动力站", DeviceStatus::Maintenance},
            {u8"DV-009", u8"质量追溯终端", u8"检测中心", DeviceStatus::Online},
            {u8"DV-010", u8"门禁控制器", u8"原料仓库", DeviceStatus::Offline},
            {u8"DV-011", u8"扫码工作站", u8"成品仓库", DeviceStatus::Online},
            {u8"DV-012", u8"工业交换机", u8"网络机房", DeviceStatus::Online}};
}

std::string folded(const ryn::String& text) {
    std::string result(text.bytes());
    for (auto& c : result) {
        if (c >= 'A' && c <= 'Z') {
            c = static_cast<char>(c - 'A' + 'a');
        }
    }
    return result;
}

} // namespace

ryn::String statusLabel(DeviceStatus status) {
    switch (status) {
    case DeviceStatus::Online:
        return u8"在线";
    case DeviceStatus::Maintenance:
        return u8"维护中";
    case DeviceStatus::Offline:
        return u8"离线";
    }
    return {};
}

ryn::SelectSelection selection(DeviceStatus status) {
    return ryn::SelectValue{static_cast<int>(status)};
}

Devices::Devices() : rows(exampleRows()), next_id_(rows.get().size() + 1) {
    const auto nonblank = [](ryn::String message) {
        ryn::FormRule rule;
        rule.whitespace = true;
        rule.message = std::move(message);
        return rule;
    };
    name.required(u8"请输入设备名称").rules({nonblank(u8"名称不能为空白")});
    area.required(u8"请输入所在区域").rules({nonblank(u8"区域不能为空白")});
    status.required(u8"请选择设备状态");
}

std::vector<Device> Devices::filtered() const {
    const auto text = folded(query.get());
    const auto selected = filter.get();
    std::vector<Device> result;
    for (const auto& row : rows.get()) {
        if (selected && selected != selection(row.status)) {
            continue;
        }
        if (text.empty() || folded(row.id).find(text) != std::string::npos ||
            folded(row.name).find(text) != std::string::npos || folded(row.area).find(text) != std::string::npos) {
            result.push_back(row);
        }
    }
    return result;
}

void Devices::search(ryn::String text) {
    ryn::batch([&] {
        query.set(std::move(text));
        page.set(1);
    });
}

void Devices::select(ryn::SelectSelection value) {
    ryn::batch([&] {
        filter.set(std::move(value));
        page.set(1);
    });
}

void Devices::reset() {
    ryn::batch([&] {
        search({});
        select({});
    });
}

void Devices::edit(const Device& device) {
    if (form.bound()) {
        static_cast<void>(form.reset());
    }
    ryn::batch([&] {
        editId.set(device.id);
        name.set(device.name);
        area.set(device.area);
        status.set(selection(device.status));
        editing.set(true);
    });
}

void Devices::cancel() {
    editing.set(false);
}

void Devices::save() {
    // Called by Form onFinish, after required and whitespace rules have both passed.
    if (!editing.get()) {
        return;
    }
    const auto selected = status.get();
    if (!selected) {
        return;
    }
    const auto* code = std::get_if<std::int64_t>(&selected->storage());
    if (!code || *code < 0 || *code > static_cast<int>(DeviceStatus::Offline)) {
        return;
    }
    auto data = rows.get();
    Device updated{editId.get(), name.get(), area.get(), static_cast<DeviceStatus>(*code)};
    const bool adding = updated.id.empty();
    if (adding) {
        const auto digits = std::to_string(next_id_++);
        updated.id =
            ryn::String::from_utf8("DV-" + std::string(3 - std::min<std::size_t>(digits.size(), 3), '0') + digits)
                .value();
        data.insert(data.begin(), updated);
    } else {
        const auto found = std::ranges::find(data, updated.id, &Device::id);
        if (found == data.end()) {
            return;
        }
        *found = updated;
    }
    ryn::batch([&] {
        editing.set(false);
        rows.set(std::move(data));
        if (adding) {
            reset();
        } else {
            const auto count = filtered().size();
            page.set(std::min(page.get(), std::max<std::size_t>(1, (count + pageSize - 1) / pageSize)));
        }
    });
}

} // namespace rynui::desktop
