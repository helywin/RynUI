#include "pages.hpp"

#include <ryn/badge.hpp>
#include <ryn/button.hpp>
#include <ryn/card.hpp>
#include <ryn/flex.hpp>
#include <ryn/grid.hpp>
#include <ryn/icon.hpp>
#include <ryn/statistic.hpp>
#include <ryn/table.hpp>
#include <ryn/typography.hpp>

#include <charconv>
#include <iterator>
#include <string>
#include <utility>

namespace rynui::desktop {
namespace {

using namespace ryn;

String number(double value, const String& suffix) {
    char digits[64]{};
    const auto result = std::to_chars(std::begin(digits), std::end(digits), value, std::chars_format::fixed, 1);
    if (result.ec != std::errc{}) {
        return u8"—";
    }
    std::string output(digits, result.ptr);
    output.append(suffix.bytes());
    return String::from_utf8(output).value();
}

using Metric = std::optional<double> Reading::*;

void metricCard(Spacing spacing, const std::shared_ptr<Monitor>& model, String title, Metric metric, String unit,
                Binding<String> description) {
    const auto reading = StatisticProps{}
                             .title(title)
                             .precision(1)
                             .value(ryn::bind([=] {
                                 const auto& value = model->reading.get().*metric;
                                 return value ? StatisticValue{*value} : StatisticValue{u8"—"};
                             }))
                             .suffix(ryn::bind([=] { return model->reading.get().*metric ? unit : String{}; }));
    if (spacing.narrow) {
        Col(ColProps{}.span(8), [=] { Statistic(reading); });
        return;
    }
    Card(CardProps{}.layout(fill()), [=] {
        Flex(FlexProps{}.vertical(true).gap(dp(spacing.inlineGap)), [=] {
            Statistic(reading);
            Text(TypographyProps{}.type(TypographyType::Secondary).content(description).ellipsis(TypographyEllipsis{}));
        });
    });
}

TableColumn<LogEntry> metricColumn(String key, String label, Metric metric, String unit) {
    return TableColumn<LogEntry>{key, label,
                                 [=](TableCell<LogEntry> cell) {
                                     Text(TypographyProps{}.content(ryn::bind([=] {
                                         const auto value = cell.value().snapshot.*metric;
                                         return value ? number(*value, unit) : String{u8"—"};
                                     })));
                                 }}
        .align(TableAlign::Right);
}

void records(Spacing spacing, Binding<WindowSize> viewport, const std::shared_ptr<Monitor>& model) {
    CardSlots slots;
    slots.extra = CardExtra{[model] {
        Button(
            ButtonProps{}
                .type(ButtonType::Text)
                .disabled(ryn::bind([model] { return model->log.get().empty(); }))
                .onClick([model] { model->clear(); }),
            [] { Text(u8"清空记录"); }, [] { Icon(IconProps{}.name(IconName::ClearOutlined)); });
    }};
    Card(
        CardProps{}.size(spacing.cardSize).title(u8"采集记录"),
        [=] {
            std::vector<TableColumn<LogEntry>> columns{
                {u8"time", u8"时间",
                 [](TableCell<LogEntry> cell) {
                     Text(TypographyProps{}.content(ryn::bind([cell] { return cell.value().time; })));
                 }},
                {u8"event", u8"事件",
                 [](TableCell<LogEntry> cell) {
                     Text(TypographyProps{}.content(ryn::bind([cell] { return cell.value().event; })));
                 }},
                metricColumn(u8"cpu", spacing.narrow ? String{u8"CPU"} : String{u8"CPU 使用率"}, &Reading::cpu, u8"%"),
                metricColumn(u8"memory", spacing.narrow ? String{u8"内存"} : String{u8"内存使用率"}, &Reading::memory,
                             u8"%"),
            };
            if (spacing.narrow) {
                const auto width = ryn::bind([viewport, spacing, count = float(columns.size())] {
                    return spacing.cardContentWidth(viewport.get().width) / count;
                });
                for (auto& column : columns) {
                    column.width(width);
                }
            } else {
                columns.push_back(metricColumn(u8"temperature", u8"CPU 温度", &Reading::temperature, u8" °C"));
            }
            Table(
                TableProps<LogEntry>{}
                    .dataSource(model->log)
                    .rowKey([](const LogEntry& row) { return row.key; })
                    .pageSize(Monitor::logLimit)
                    .size(ControlSize::Middle)
                    .scrollY(ryn::bind([=] { return spacing.logHeight(viewport.get().height); }))
                    .virtualRows(TableVirtualization{.row_height = spacing.row})
                    .columns(std::move(columns)),
                TableEmpty{[] { Text(TypographyProps{}.type(TypographyType::Secondary).content(u8"暂无采集记录")); }});
        },
        std::move(slots));
}

} // namespace

void monitorPage(const ThemeConfig& config, Binding<WindowSize> viewport, const std::shared_ptr<Monitor>& model,
                 std::function<void()> toggle) {
    const Spacing spacing{resolve_theme(config), viewport.get().width < Spacing::fullWidth};
    page(
        config, viewport, spacing, u8"设备监控",
        [model] {
            Badge(BadgeProps{}
                      .status(ryn::bind([model] { return model->running.get() ? Status::Success : Status::Default; }))
                      .text(ryn::bind(
                          [model] { return model->running.get() ? String{u8"采集中"} : String{u8"已暂停"}; })));
        },
        [model, toggle] {
            Button(
                ButtonProps{}.type(ButtonType::Primary).onClick(toggle),
                [model] {
                    Text(TextProps{}.content(ryn::bind(
                        [model] { return model->running.get() ? String{u8"暂停采集"} : String{u8"开始采集"}; })));
                },
                [model] {
                    Icon(IconProps{}.name(ryn::bind([model] {
                        return model->running.get() ? IconName::PauseOutlined : IconName::PlayCircleOutlined;
                    })));
                });
        },
        [=] {
            const auto metrics = [=] {
                metricCard(spacing, model, u8"CPU 使用率", &Reading::cpu, u8"%", ryn::bind([model] {
                               const auto& reading = model->reading.get();
                               if (reading.cpu) {
                                   return String::from_utf8("采样时间  " + std::string(reading.time.bytes())).value();
                               }
                               return model->running.get() ? String{u8"等待采样"} : String{u8"尚无数据"};
                           }));
                metricCard(spacing, model, u8"内存使用率", &Reading::memory, u8"%", ryn::bind([model] {
                               const auto total = model->reading.get().totalMemoryGiB;
                               return total ? number(*total, u8" GiB 物理内存") : String{u8"容量不可用"};
                           }));
                metricCard(spacing, model, u8"CPU 温度", &Reading::temperature, u8"°C", ryn::bind([model] {
                               return model->reading.get().temperature ? String{u8"处理器传感器"}
                                                                       : String{u8"传感器不可用"};
                           }));
            };
            if (spacing.narrow) {
                Card(CardProps{}.size(spacing.cardSize),
                     [=] { Row(RowProps{}.gutter(dp(spacing.gap)).align(RowAlign::Middle), metrics); });
            } else {
                Flex(FlexProps{}.gap(dp(spacing.gap)), metrics);
            }
            records(spacing, viewport, model);
        });
}

} // namespace rynui::desktop
