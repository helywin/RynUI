#include "examples.hpp"

#include <ryn/alert.hpp>
#include <ryn/button.hpp>
#include <ryn/card.hpp>
#include <ryn/grid.hpp>
#include <ryn/result.hpp>
#include <ryn/segmented.hpp>
#include <ryn/switch.hpp>
#include <ryn/tabs.hpp>

#include <array>
#include <memory>
#include <vector>

namespace rynui::web {
namespace {
using namespace ryn;
using namespace rynui::desktop;

const std::array<String, 4> screens{String{u8"团队信息"}, String{u8"空间设置"}, String{u8"核对信息"}, String{u8"完成"}};
constexpr float fullWidth = 616;
const std::array<String, 4> shortSteps{String{u8"团队"}, String{u8"设置"}, String{u8"核对"}, String{u8"完成"}};
const std::vector<String> groups{u8"产品设计", u8"软件开发", u8"内容运营", u8"其他"};

struct Setup final {
    Signal<std::size_t> step{0};
    FormRef info;
    FormField<String> name;
    FormField<SelectSelection> group;
    Signal<String> plan{String{u8"基础版"}};
    Signal<String> seats{String{u8"5 人"}};
    Signal<bool> digest{true};

    Setup() {
        required(name, u8"请填写团队名称");
        group.required(u8"请选择团队类型");
    }

    String estimate() const {
        const auto price = plan.get() == u8"基础版" ? 0 : 36;
        const auto count = std::stoi(std::string(seats.get().bytes()));
        return text("¥ " + std::to_string(price * count) + " / 月");
    }

    void reset() {
        if (info.bound()) {
            static_cast<void>(info.reset());
        }
        batch([&] {
            step.set(0);
            name.set({});
            group.set({});
            plan.set(u8"基础版");
            seats.set(u8"5 人");
            digest.set(true);
        });
    }
};

using Draft = std::shared_ptr<Setup>;

void actions(const Draft& data, String label, std::function<void()> proceed) {
    Flex(FlexProps{}.gap(SpaceSize::Middle).justify(FlexJustify::End), [=] {
        Button(ButtonProps{}.onClick([=] { data->step.set(data->step.get() - 1); }), [] { Text(u8"上一步"); });
        Button(ButtonProps{}.type(ButtonType::Primary).onClick(proceed), [=] { Text(label); });
    });
}

void information(const Draft& data, Spacing spacing) {
    Flex(FlexProps{}.vertical(true).gap(dp(spacing.gap)), [=] {
        Alert(AlertProps{}
                  .message(spacing.narrow ? String{u8"仅供体验，可返回修改，不会扣费。"}
                                          : String{u8"可以随时返回修改。所有内容仅保留在当前示例中。"})
                  .showIcon());
        Form(FormProps{}.ref(data->info).layout(FormLayout::Vertical).focusFirstInvalid().onFinish([=](FormResult) {
            data->step.set(1);
        }),
             [=] {
                 FormItem(FormItemProps{}.field(String{u8"team"}, data->name).label(String{u8"团队名称"}), [] {
                     FormControl(InputProps{}.placeholder(u8"例如，山禾设计工作室").maxLength(32).allowClear(true));
                 });
                 FormItem(FormItemProps{}.field(String{u8"group"}, data->group).label(String{u8"团队类型"}), [] {
                     FormControl(SelectProps{}.placeholder(u8"选择一种团队类型").options(choices(groups)));
                 });
             });
        Flex(FlexProps{}.justify(FlexJustify::End), [=] {
            Button(ButtonProps{}.type(ButtonType::Primary).onClick([=] { static_cast<void>(data->info.submit()); }),
                   [] { Text(u8"下一步"); });
        });
    });
}

void configuration(const Draft& data, Spacing spacing) {
    Flex(FlexProps{}.vertical(true).gap(dp(spacing.gap)), [=] {
        Text(TypographyProps{}.strong(true).content(u8"订阅方案"));
        Segmented(SegmentedProps{}.block().value(data->plan).onChange([=](String plan) { data->plan.set(plan); }),
                  std::vector<SegmentedOption>{{u8"基础版", u8"基础版 · 免费"},
                                               {u8"专业版", spacing.narrow ? String{u8"专业版 · ¥36/人/月"}
                                                                           : String{u8"专业版 · 每人每月 36 元"}}});
        Text(TypographyProps{}.strong(true).content(u8"成员名额"));
        Segmented(SegmentedProps{}.block().value(data->seats).onChange([=](String seats) { data->seats.set(seats); }),
                  std::vector<SegmentedOption>{{u8"5 人", u8"5 人"}, {u8"10 人", u8"10 人"}, {u8"20 人", u8"20 人"}});
        Flex(FlexProps{}.align(FlexAlign::Center).justify(FlexJustify::SpaceBetween), [=] {
            Text(u8"接收每周工作摘要");
            Switch(SwitchProps{}.checked(data->digest).onChange([=](bool enabled) { data->digest.set(enabled); }));
        });
        pairRow(u8"预计费用", ryn::bind([=] { return data->estimate(); }));
        actions(data, u8"下一步", [=] { data->step.set(2); });
    });
}

void review(const Draft& data, Spacing spacing) {
    Flex(FlexProps{}.vertical(true).gap(dp(spacing.gap)), [=] {
        pairRow(u8"团队名称", ryn::bind([=] { return data->name.get(); }));
        pairRow(u8"团队类型", ryn::bind([=] { return choice(data->group.get()); }));
        pairRow(u8"订阅方案", ryn::bind([=] { return data->plan.get(); }));
        pairRow(u8"成员名额", ryn::bind([=] { return data->seats.get(); }));
        pairRow(u8"每周摘要", ryn::bind([=] { return data->digest.get() ? String{u8"开启"} : String{u8"关闭"}; }));
        pairRow(u8"预计费用", ryn::bind([=] { return data->estimate(); }));
        actions(data, u8"创建空间", [=] { data->step.set(3); });
    });
}

void done(const Draft& data) {
    ResultSlots slots;
    slots.extra = ResultExtra{[data] {
        Button(ButtonProps{}.type(ButtonType::Primary).onClick([data] { data->reset(); }), [] { Text(u8"再建一个"); });
    }};
    Result(ResultProps{}.status(Status::Success).title(u8"示例空间已创建").subtitle(ryn::bind([=] {
        return text(std::string(data->name.get().bytes()) + " · " + std::string(data->plan.get().bytes()) + " · " +
                    std::string(data->seats.get().bytes()));
    })),
           std::move(slots));
}

void workspace(const ThemeConfig& theme, Binding<WindowSize> viewport, const Draft& data) {
    const auto tokens = resolve_theme(theme);
    const Spacing spacing{tokens, viewport.get().width < fullWidth};
    const auto contentWidth = ryn::bind([=] { return dp(spacing.cardContentWidth(viewport.get().width)); });
    page(
        theme, viewport, spacing, u8"新建团队空间", [] { secondary(String{u8"模拟开通，不会扣费"}); },
        [=] { Button(ButtonProps{}.onClick([=] { data->reset(); }), [] { Text(u8"重新填写"); }); },
        [=] {
            Card(CardProps{}.size(spacing.cardSize), [=] {
                std::vector<TabItem> pages;
                const std::array<std::function<void()>, 4> content{[=] { information(data, spacing); },
                                                                   [=] { configuration(data, spacing); },
                                                                   [=] { review(data, spacing); }, [=] { done(data); }};
                for (std::size_t i = 0; i < screens.size(); ++i) {
                    // Keep the same content column as the form even when a step only has short labels.
                    const auto panel = [contentWidth, body = content[i]] {
                        Flex(FlexProps{}.vertical(true).layout(LayoutStyle{}.width(contentWidth)), body);
                    };
                    const auto& label = spacing.narrow ? shortSteps[i] : screens[i];
                    pages
                        .emplace_back(screens[i], text(std::to_string(i + 1) + "  " + std::string(label.bytes())),
                                      TabContent{panel})
                        .disabled(ryn::bind([=] { return i > data->step.get() || (data->step.get() == 3 && i != 3); }));
                }
                Tabs(TabsProps{}
                         .activeKey(ryn::bind([=] { return screens[data->step.get()]; }))
                         .onChange([=](String next) {
                             const auto it = std::ranges::find(screens, next);
                             if (it != screens.end()) {
                                 data->step.set(static_cast<std::size_t>(it - screens.begin()));
                             }
                         }),
                     std::move(pages));
            });
        });
}
} // namespace

Example onboarding() {
    return {[model = std::make_shared<Setup>()](const ThemeConfig& theme, Binding<WindowSize> viewport) {
                workspace(theme, viewport, model);
            },
            fullWidth,
            562,
            {},
            Spacing::minWidth,
            510};
}

} // namespace rynui::web
