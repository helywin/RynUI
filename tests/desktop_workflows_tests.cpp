#include "component/card_component.hpp"
#include "component/form_component.hpp"
#include "component/modal_component.hpp"
#include "component/pagination_component.hpp"
#include "component/select_component.hpp"
#include "component/selection_component.hpp"
#include "component/statistic_component.hpp"
#include "component/table_component.hpp"
#include "pages.hpp"
#include "support/input_fixture.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>

namespace {
using namespace ryn;
using namespace rynui::desktop;
using runtime::ComponentId;
using runtime::Rect;

void check(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

float right(Rect box) {
    return box.x + box.width;
}

float bottom(Rect box) {
    return box.y + box.height;
}

float center(Rect box) {
    return box.y + box.height / 2;
}

struct Page final : ryn_test::input_component::Fixture {
    detail::SelectionComponentHost selection{services};
    Signal<WindowSize> viewport;
    int mounts{};

    explicit Page(WindowSize size) : viewport(size) {
        font_scale = size.scale;
        services.set_display_scale(size.scale);
    }

    Binding<WindowSize> dimensions() {
        return ryn::bind([this] { return viewport.get(); });
    }

    void sync() {
        const auto size = viewport.get();
        check(services.layout_and_synchronize({size.width, size.height}, {0, 0, size.width, size.height}),
              "page synchronization failed");
        check(mounts == 1, "page remounted");
    }

    void near(float actual, float expected, const char* message) {
        if (!(std::abs(actual - expected) * viewport.get().scale <= 1.0F)) {
            throw std::runtime_error(std::string(message) + " actual=" + std::to_string(actual) +
                                     " expected=" + std::to_string(expected));
        }
    }

    Rect box(ComponentId id) {
        const auto& node = nodes.require(services.components().root(id));
        auto result = node.bounds;
        result.x += node.translation.x;
        result.y += node.translation.y;
        return result;
    }

    void inside(Rect child, Rect parent, const char* message) {
        const float rounding = 1.0F / viewport.get().scale;
        check(child.width > 0 && child.height > 0 && child.x >= parent.x - rounding && child.y >= parent.y - rounding &&
                  right(child) <= right(parent) + rounding && bottom(child) <= bottom(parent) + rounding,
              message);
    }

    void fitWindow(const WindowOptions& options, const ThemeSnapshot& theme) {
        viewport.set({float(options.minimumWidth), float(options.minimumHeight), viewport.get().scale});
        sync();
        const auto last = box(services.card().mounted().back());
        // Window dimensions are whole logical units. Only the final extent rounds up.
        const auto needed = std::ceil(bottom(last) + theme.map().size_large);
        near(viewport.get().height, needed, "window bottom margin does not match its content");
    }

    Rect window() {
        return {0, 0, viewport.get().width, viewport.get().height};
    }

    detail::MountedTextComponent label(const String& content) {
        for (const auto& item : services.text().mounted_texts()) {
            if (scene.contains(item.scene) && scene.text_state(item.scene).content() == content.view() &&
                box(item.component).width > 0) {
                return item;
            }
        }
        throw std::runtime_error("missing visible text: " + std::string(content.bytes()));
    }

    float textLine(const String& content, float fontSize, float lineHeight) {
        const auto item = label(content);
        const auto& state = scene.text_state(item.scene);
        const auto font = services.text().resolved_typography(item.component);
        const auto rect = box(item.component);
        const auto& shaped = state.shaped();
        check(!state.truncated() && state.measurement().lines.size() == 1 && shaped.replacement_count == 0 &&
                  !shaped.glyphs.empty() &&
                  std::ranges::none_of(shaped.glyphs, [](auto& g) { return g.glyph_id == 0; }),
              "unexpected ellipsis, missing glyph or line break");
        near(font.font_size, fontSize, "font size drift");
        near(font.line_height, lineHeight, "line height drift");
        inside(rect, window(), "label escaped viewport");
        const auto base = state.measurement().lines.front().baseline;
        check(base > 0 && base <= rect.height, "text baseline outside line");
        return rect.y + base;
    }

    detail::TableSnapshot table() {
        const auto tables = services.table().mounted();
        check(tables.size() == 1, "expected a single retained table");
        return services.table().snapshot(tables.front());
    }

    void header(const ThemeSnapshot& theme, const String& title) {
        const auto& heading = theme.typography().heading(TypographyLevel::H3);
        textLine(title, heading.font_size, heading.line_height);
        const auto name = box(label(title).component);
        const auto action = box(buttons.mounted_buttons().front().component);
        const auto& map = theme.map();
        near(name.x, map.size_large, "leading title edge");
        near(right(action), window().width - map.size_large, "trailing action edge");
        near(center(name), center(action), "title and primary action centers");
        near(action.height, map.control_height, "primary action height");
        near(std::min(action.y, name.y), map.size_large, "top inset");
    }

    void primaryLabel(const String& caption, const ThemeSnapshot& theme) {
        const auto range = scene.primitive(label(caption).scene).instances;
        const auto color = theme.button().primary_color;
        const std::array expected{color.red(), color.green(), color.blue(), color.alpha()};
        check(range.count > 0 && scene.glyph_scene().instances().at(range.first).color == expected,
              "primary action did not inherit the button foreground");
    }

    void click(Rect target) {
        using namespace ryn::input;
        const auto x = target.x + target.width / 2;
        for (const auto action : {PointerAction::down, PointerAction::up}) {
            services.pointer().dispatch(
                {PointerIdentity::mouse(), action, PointerButton::primary, x, center(target), 1});
        }
        sync();
    }

    bool focusWithin(ComponentId root) {
        const auto id = services.focus().state().focused;
        const auto* active = id ? services.interactions().find(*id) : nullptr;
        if (!active) {
            return false;
        }
        for (auto node = std::optional{active->component}; node; node = services.components().parent(*node)) {
            if (*node == root) {
                return true;
            }
        }
        return false;
    }
};

Reading sample(double load) {
    return {load, 41.5, std::nullopt, 32.0, u8"09:17:05"};
}

void verifyMonitor(Page& page, const ThemeSnapshot& theme) {
    page.header(theme, u8"设备监控");
    page.primaryLabel(u8"暂停采集", theme);
    const auto cards = page.services.card().mounted();
    const auto metrics = page.services.statistic().mounted();
    check(cards.size() == 4 && metrics.size() == 3, "monitor card hierarchy");
    const auto first = page.box(cards.front());
    const auto log = page.box(cards.back());
    const auto& map = theme.map();
    page.near(first.x, map.size_large, "first metric left margin");
    page.near(right(page.box(cards[2])), page.window().width - map.size_large, "last metric right margin");
    page.near(log.x, first.x, "metric and log left edges");
    page.near(right(log), right(page.box(cards[2])), "metric and log right edges");
    page.near(log.y - bottom(first), map.size, "card row spacing");
    page.inside(log, page.window(), "records clipped");
    for (std::size_t i = 0; i < metrics.size(); ++i) {
        const auto card = page.box(cards[i]);
        page.near(card.y, first.y, "top edge of metrics");
        page.near(card.width, first.width, "metric width");
        page.near(card.height, first.height, "metric height");
        page.inside(page.box(metrics[i]), card, "statistic outside card");
        const auto statistic = page.services.statistic().snapshot(metrics[i]);
        const auto& token = theme.statistic().metrics;
        const auto value = page.box(statistic.value);
        page.near(value.height, token.content_line_height, "statistic content height");
        page.near(value.y - bottom(page.box(statistic.title)), token.title_gap, "statistic title gap");
        page.inside(value, page.box(statistic.content), "statistic value clipped");
        if (i) {
            page.near(card.x - right(page.box(cards[i - 1])), map.size, "metric gutter");
        }
    }
    const auto baseline = page.textLine(u8"CPU 使用率", map.font_size, map.line_height * map.font_size);
    page.near(page.textLine(u8"内存使用率", map.font_size, map.line_height * map.font_size), baseline,
              "CJK and Latin metric baseline");
    page.near(page.textLine(u8"CPU 温度", map.font_size, map.line_height * map.font_size), baseline,
              "temperature baseline");
    check(page.table().maximum_x == 0, "records require horizontal scrolling");
}

void monitor(const ThemeConfig& config, WindowSize size) {
    const auto theme = resolve_theme(config);
    auto model = std::make_shared<Monitor>();
    const auto generation = model->begin();
    model->receive(generation, sample(17.2));
    Page page(size);
    page.services.mount([&] {
        ++page.mounts;
        monitorPage(config, page.dimensions(), model, [model] {
            if (model->running.get()) {
                model->stop();
            } else {
                model->begin();
            }
        });
    });
    page.sync();
    verifyMonitor(page, theme);
    const auto heading = page.label(u8"设备监控");
    const auto shapes = page.scene.text_state(heading.scene).counters().shape_count;
    const auto card = page.services.card().mounted().front();
    for (int i = 0; i < 8; ++i) {
        model->receive(generation, sample(20.0 + i));
        page.sync();
    }
    check(page.services.card().mounted().front() == card && page.label(u8"设备监控").scene == heading.scene &&
              page.scene.text_state(heading.scene).counters().shape_count == shapes,
          "sample rebuilt static content");
    page.fitWindow(pageWindow(DesktopPage::Monitor, config), theme);
    verifyMonitor(page, theme);
    page.near(page.table().body.height, Spacing::initialLogRows * Spacing(theme).row,
              "monitor did not fit the initial log rows");
    const auto toggle = page.buttons.mounted_buttons().front().component;
    page.click(page.box(toggle));
    const auto stopped = model->reading.get();
    page.primaryLabel(u8"开始采集", theme);
    check(!model->running.get() && !page.services.next_frame_deadline(), "stopped monitor requested another frame");
    model->receive(generation, sample(81.1));
    check(model->reading.get() == stopped, "late sample after stop");
    page.click(page.box(toggle));
    model->receive(generation, sample(99.0));
    check(model->running.get() && !model->reading.get().cpu, "previous session entered restarted monitor");
    const auto restarted = model->begin();
    // Replace the whole history in one publication. Rows visited during
    // incremental updates may legitimately retain their keyed editor state.
    batch([&] {
        for (std::size_t i = 0; i < 2 * Monitor::logLimit; ++i) {
            model->receive(restarted, sample(static_cast<double>(i % 100)));
        }
    });
    page.sync();
    const auto log = page.table();
    check(model->log.get().size() == Monitor::logLimit && model->log.get().front().snapshot == model->reading.get() &&
              !log.visible_keys.empty() && log.visible_keys.front() == model->log.get().front().key,
          "log order or retention");
    const auto windowRows = static_cast<std::size_t>(std::ceil(log.body.height / Spacing(theme).row));
    const auto realizedLimit = windowRows + TableVirtualization{}.overscan;
    check(log.projected_rows == Monitor::logLimit && log.maximum_y > 0, "log has no scrollable history");
    check(log.rows.size() <= realizedLimit && log.visible_keys.size() >= windowRows,
          "log did not realize just the viewport and overscan on replacement");
    for (std::size_t i = 0; i < realizedLimit; ++i) {
        model->receive(restarted, sample(42));
        page.sync();
    }
    const auto updated = page.table();
    check(!updated.visible_keys.empty() && updated.visible_keys.size() <= realizedLimit + 1 &&
              updated.rows.size() <= Monitor::logLimit && updated.visible_keys.front() == model->log.get().front().key,
          "live updates exceeded the visible row window or lost the latest reading");
    const auto extra = 2 * Spacing(theme).row;
    page.viewport.set({size.width, page.window().height + extra, size.scale});
    page.sync();
    page.near(page.table().body.height, log.body.height + extra, "resizing did not reveal more complete rows");
    check(page.table().visible_keys.size() >= windowRows + 2, "resized log did not realize the new viewport");
    page.click(page.box(page.label(u8"清空记录").component));
    check(model->log.get().empty() && page.table().visible_keys.empty(), "clear did not update records");
    page.services.dispose();
}

void verifyDevices(Page& page, const ThemeSnapshot& theme) {
    page.header(theme, u8"设备管理");
    page.primaryLabel(u8"新增设备", theme);
    const auto& map = theme.map();
    const auto search = page.box(page.inputs.mounted_inputs().front().component);
    const auto filter = page.box(page.services.select().mounted().front());
    const auto reset = page.box(page.buttons.mounted_buttons()[1].component);
    const auto card = page.box(page.services.card().mounted().front());
    const auto table = page.box(page.services.table().mounted().front());
    const auto pager = page.box(page.services.pagination().mounted().front());
    page.inside(card, page.window(), "manager outside window");
    page.inside(pager, card, "pager clipped");
    page.near(search.height, map.control_height, "search height");
    page.near(filter.height, search.height, "select height");
    page.near(reset.height, search.height, "button height");
    page.near(center(search), center(filter), "input/select centers");
    page.near(center(search), center(reset), "input/reset centers");
    page.near(filter.x - right(search), map.size_xs, "search/filter gap");
    page.near(reset.x - right(filter), map.size_xs, "filter/reset gap");
    page.near(search.x - card.x, theme.card().metrics.body_padding, "card leading inset");
    page.near(search.x, table.x, "table and input leading edge");
    page.near(right(table), right(reset), "table and reset trailing edge");
    page.near(table.y - bottom(search), map.size, "filter/table spacing");
    page.near(pager.y - bottom(table), map.size, "table/pager spacing");
    page.near(center(page.box(page.label(u8"共 12 台设备").component)), center(pager), "pagination total alignment");
    const auto snapshot = page.table();
    check(snapshot.maximum_x <= 0.01F && snapshot.maximum_y <= 0.01F &&
              snapshot.visible_keys.size() == Devices::pageSize,
          "unexpected scroll or hidden rows");
    const auto& metric = theme.table().metrics;
    const auto baseline = page.textLine(u8"DV-001", metric.font_size, metric.line_height);
    page.near(page.textLine(u8"边缘计算网关", metric.font_size, metric.line_height), baseline, "row label baseline");
    page.near(page.textLine(u8"一号车间", metric.font_size, metric.line_height), baseline, "row area baseline");
    for (const auto& row : snapshot.rows) {
        if (std::ranges::find(snapshot.visible_keys, row.key) != snapshot.visible_keys.end()) {
            const auto rect = page.box(row.component);
            page.inside(rect, snapshot.body, "row clipped");
            page.near(rect.height, metric.line_height + 2 * metric.padding_block_middle, "row height");
        }
    }
}

void devices(const ThemeConfig& config, WindowSize size) {
    const auto theme = resolve_theme(config);
    const auto model = std::make_shared<Devices>();
    const auto original = model->rows.get();
    Page page(size);
    page.services.mount([&] {
        ++page.mounts;
        devicesPage(config, page.dimensions(), model);
    });
    page.sync();
    verifyDevices(page, theme);
    page.fitWindow(pageWindow(DesktopPage::Devices, config), theme);
    verifyDevices(page, theme);
    auto& pagination = page.services.pagination();
    const auto pager = pagination.snapshot(pagination.mounted().front());
    check(pager.pages == 2 && pager.items.size() >= 3, "missing pagination");
    const auto second = std::ranges::find(pager.targets, 2U);
    check(second != pager.targets.end(), "page two unavailable");
    page.click(page.box(pager.items[second - pager.targets.begin()]));
    check(model->page.get() == 2 && page.table().visible_keys.front() == original[Devices::pageSize].id,
          "page navigation changed record identity");
    const auto search = page.inputs.mounted_inputs().front();
    page.click(page.box(search.component));
    check(bool(page.inputs.dispatch(input::TextCommitted{String{u8"车间"}, page.inputs.sessions().active()})),
          "search editor rejected committed text");
    page.sync();
    check(model->page.get() == 1 && model->query.get() == String{u8"车间"} && page.table().visible_keys.size() == 4,
          "search should reset current page");
    auto& selects = page.services.select();
    const auto filter = selects.mounted().front();
    page.click(page.box(selects.snapshot(filter).selector));
    const auto choices = selects.snapshot(filter);
    check(choices.visible, "status menu did not open");
    check(choices.total_rows == 3, "expected all three statuses");
    const auto maintenance = std::ranges::find(choices.row_indices, 1U);
    check(maintenance != choices.row_indices.end(), "missing maintenance option");
    page.inside(choices.popup, page.window(), "status menu clipped");
    page.click(page.box(choices.rows[maintenance - choices.row_indices.begin()]));
    check(!selects.snapshot(filter).visible && model->filter.get() == selection(DeviceStatus::Maintenance) &&
              page.table().visible_keys == std::vector<String>{original[2].id},
          "combined filters");
    page.click(page.box(page.label(u8"编辑").component));
    check(model->editing.get() && model->editId.get() == original[2].id, "edit did not target filtered record");
    auto& modals = page.services.modal();
    const auto modal = [&] {
        return modals.snapshot(modals.mounted().front());
    };
    auto dialog = modal();
    check(dialog.visible && dialog.topmost, "editor missing");
    page.inside(dialog.bounds, page.window(), "editor exceeds viewport");
    const auto items = page.services.form().items();
    check(items.size() == 3, "editor field count");
    const auto leading = page.box(page.services.form().snapshot(items.front()).control).x;
    for (const auto id : items) {
        const auto fields = page.services.form().snapshot(id);
        const auto control = page.box(fields.control);
        const auto label = page.box(fields.label);
        page.near(control.x, leading, "misaligned controls");
        page.near(label.x, leading, "misaligned field label");
        page.inside(control, dialog.body_bounds, "field clipped");
        check(bottom(label) <= control.y + 0.01F, "label overlaps field");
    }
    model->name.set(u8" \u3000 ");
    page.sync();
    page.click(page.box(modal().ok));
    check(model->editing.get() && model->rows.get() == original &&
              !page.services.form().snapshot(items.front()).error.empty(),
          "invalid editor committed");
    check(page.focusWithin(page.services.form().snapshot(items.front()).control),
          "invalid field did not receive focus");
    page.click(page.box(modal().cancel));
    check(!model->editing.get() && !modal().visible && model->rows.get() == original, "cancel changed data");
    page.click(page.box(page.label(u8"编辑").component));
    check(model->name.get() == original[2].name && page.services.form().snapshot(items.front()).error.empty(),
          "stale draft or errors after reopen");
    model->area.set(u8"三号车间");
    page.sync();
    page.click(page.box(modal().ok));
    auto expected = original;
    expected[2].area = u8"三号车间";
    check(model->rows.get() == expected && !model->editing.get() && !modal().visible, "save changed another row");
    page.click(page.box(page.buttons.mounted_buttons()[1].component));
    check(page.table().visible_keys.size() == Devices::pageSize && !model->filter.get() && model->query.get().empty(),
          "reset did not restore all rows");
    page.click(page.box(page.buttons.mounted_buttons().front().component));
    model->name.set(u8"边缘设备长名称测试边缘设备长名称测试边缘设备长名称测试");
    model->area.set(u8"生产区");
    page.sync();
    page.click(page.box(modal().ok));
    const auto added = model->rows.get().front();
    check(model->rows.get().size() == original.size() + 1 &&
              std::ranges::find(original, added.id, &Device::id) == original.end() &&
              page.table().visible_keys.front() == added.id,
          "create or stable ID failed");
    const auto name = page.label(added.name);
    check(page.scene.text_state(name.scene).truncated() && page.table().maximum_x == 0, "long name not ellipsized");
    model->search(u8"dv-009");
    page.sync();
    check(page.table().visible_keys == std::vector<String>{original[8].id}, "identifier matching");
    model->search(u8"无匹配结果");
    page.sync();
    check(page.table().visible_keys.empty() && page.label(u8"没有匹配的设备").component.valid(), "empty state");
    page.services.dispose();
    check(!model->form.bound(), "form retained after unmount");
}

} // namespace

int main() {
    try {
        for (const auto scale : {1.0F, 1.25F, 1.5F, 2.0F}) {
            for (const bool compact : {false, true}) {
                for (const bool dark : {false, true}) {
                    std::cout << "scale=" << scale << " compact=" << compact << " dark=" << dark << std::endl;
                    const auto theme = pageTheme(dark, compact);
                    const WindowSize size{1000, 680, scale};
                    monitor(theme, size);
                    devices(theme, size);
                }
            }
        }
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
