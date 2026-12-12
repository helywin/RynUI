#include "examples.hpp"

#include <ryn/badge.hpp>
#include <ryn/button.hpp>
#include <ryn/card.hpp>
#include <ryn/grid.hpp>
#include <ryn/icon.hpp>
#include <ryn/listy.hpp>
#include <ryn/modal.hpp>
#include <ryn/progress.hpp>
#include <ryn/segmented.hpp>
#include <ryn/tag.hpp>

#include <array>
#include <memory>
#include <vector>

namespace rynui::web {
namespace {
using namespace ryn;
using namespace rynui::desktop;

const std::array<String, 3> columns{String{u8"待处理"}, String{u8"进行中"}, String{u8"已完成"}};
const std::vector<String> members{u8"陈序", u8"林夏", u8"许文"};
const std::vector<String> priorities{u8"紧急", u8"普通", u8"稍后"};

struct Task final {
    String id;
    String title;
    String owner;
    String priority;
    std::size_t stage{};
    friend bool operator==(const Task&, const Task&) = default;
};

struct Board final {
    Signal<std::vector<Task>> tasks{std::vector<Task>{{u8"WEB-26", u8"检查首屏加载速度", members[1], priorities[0], 0},
                                                      {u8"WEB-25", u8"整理用户访谈记录", members[2], priorities[1], 0},
                                                      {u8"WEB-24", u8"更新帮助中心插图", members[0], priorities[2], 0},
                                                      {u8"WEB-23", u8"适配移动端导航", members[1], priorities[0], 1},
                                                      {u8"WEB-22", u8"校对英文定价页", members[2], priorities[1], 1},
                                                      {u8"WEB-21", u8"确认品牌主色", members[0], priorities[1], 2},
                                                      {u8"WEB-20", u8"接入站内搜索", members[1], priorities[0], 2}}};
    unsigned next{27};
    Signal<String> filter{String{u8"全部成员"}};
    Signal<String> active{columns.front()};
    Signal<std::size_t> current{1};
    Signal<bool> editing{false};
    Signal<String> editingId{String{}};
    FormRef form;
    FormField<String> title;
    FormField<SelectSelection> owner;
    FormField<SelectSelection> priority;

    Board() {
        required(title, u8"请输入任务名称");
        owner.required(u8"请选择负责人");
        priority.required(u8"请选择优先级");
    }

    bool matches(const Task& task) const {
        return filter.get() == u8"全部成员" || task.owner == filter.get();
    }

    std::vector<ListyItem<String>> lane(std::size_t index) const {
        std::vector<ListyItem<String>> items;
        for (const auto& task : tasks.get()) {
            if (task.stage == index && matches(task)) {
                items.emplace_back(task.id, task.title);
            }
        }
        return items;
    }

    std::size_t activeStage() const {
        return std::ranges::find(columns, active.get()) - columns.begin();
    }

    Task find(const String& id) const {
        const auto& all = tasks.get();
        const auto it = std::ranges::find(all, id, &Task::id);
        return it == all.end() ? Task{} : *it;
    }

    void move(const String& id) {
        auto data = tasks.get();
        auto it = std::ranges::find(data, id, &Task::id);
        if (it != data.end()) {
            it->stage = (it->stage + 1) % columns.size();
            batch([&] {
                active.set(columns[it->stage]);
                current.set(1);
                std::rotate(data.begin(), it, std::next(it));
                tasks.set(std::move(data));
            });
        }
    }

    void edit(const Task& task) {
        if (form.bound()) {
            static_cast<void>(form.reset());
        }
        const auto initial = filter.get() == u8"全部成员" ? members[0] : filter.get();
        batch([&] {
            editingId.set(task.id);
            title.set(task.title);
            owner.set(SelectValue{task.id.empty() ? initial : task.owner});
            priority.set(SelectValue{task.id.empty() ? priorities[1] : task.priority});
            editing.set(true);
        });
    }

    void save() {
        if (!editing.get()) {
            return;
        }
        auto data = tasks.get();
        auto it = std::ranges::find(data, editingId.get(), &Task::id);
        if (it == data.end()) {
            it = data.insert(data.begin(), Task{});
            it->id = text("WEB-" + std::to_string(next++));
        }
        it->title = title.get();
        it->owner = choice(owner.get());
        it->priority = choice(priority.get());
        const bool hidden = !matches(*it);
        batch([&] {
            editing.set(false);
            active.set(columns[it->stage]);
            if (editingId.get().empty() || hidden) {
                current.set(1);
            }
            if (hidden) {
                filter.set(u8"全部成员");
            }
            tasks.set(std::move(data));
        });
    }
};

using Project = std::shared_ptr<Board>;

void taskCard(const Project& model, Spacing spacing, ListyItemView<String> item) {
    const auto id = item.key;
    Card(CardProps{}.size(CardSize::Small).layout(LayoutStyle{}.margin_bottom(dp(spacing.inlineGap))), [=] {
        Flex(FlexProps{}.vertical(true).gap(dp(spacing.inlineGap)), [=] {
            Row(RowProps{}.align(RowAlign::Middle).justify(RowJustify::SpaceBetween), [=] {
                Col(ColProps{}, [=] { secondary(id); });
                Col(ColProps{}, [=] {
                    Tag(TagProps{}.color(ryn::bind([=] {
                        const auto priority = model->find(id).priority;
                        return TagColor{priority == priorities[0]   ? PresetColor::Volcano
                                        : priority == priorities[1] ? PresetColor::Blue
                                                                    : PresetColor::Default};
                    })),
                        [=] { Text(TextProps{}.content(ryn::bind([=] { return model->find(id).priority; }))); });
                });
            });
            Text(TypographyProps{}.strong(true).ellipsis(TypographyEllipsis{}).content(item.data()));
            Row(RowProps{}.align(RowAlign::Middle).justify(RowJustify::SpaceBetween), [=] {
                Col(ColProps{}, [=] { secondary(ryn::bind([=] { return model->find(id).owner; })); });
                Col(ColProps{}, [=] {
                    Flex(FlexProps{}.gap(dp(spacing.gap)).align(FlexAlign::Center), [=] {
                        Link(LinkProps{}.content(u8"编辑").onClick([=] { model->edit(model->find(id)); }));
                        Button(ButtonProps{}.size(ControlSize::Small).onClick([=] { model->move(id); }), [=] {
                            Text(TextProps{}.content(ryn::bind([=] {
                                static const std::array<String, 3> actions{String{u8"开始"}, String{u8"完成"},
                                                                           String{u8"重开"}};
                                return actions[model->find(id).stage];
                            })));
                        });
                    });
                });
            });
        });
    });
}

void editor(Spacing spacing, Binding<WindowSize> viewport, const Project& model) {
    Modal(
        ModalProps{}
            .open(model->editing)
            .centered(true)
            .width(spacing.modalWidth(viewport, 440))
            .title(
                ryn::bind([=] { return model->editingId.get().empty() ? String{u8"新建任务"} : String{u8"编辑任务"}; }))
            .okText(u8"保存")
            .cancelText(u8"取消")
            .onOk([=] { static_cast<void>(model->form.submit()); })
            .onCancel([=](ModalCancelReason) { model->editing.set(false); }),
        [=] {
            Form(
                FormProps{}.ref(model->form).layout(FormLayout::Vertical).focusFirstInvalid().onFinish([=](FormResult) {
                    model->save();
                }),
                [=] {
                    FormItem(FormItemProps{}.field(String{u8"title"}, model->title).label(String{u8"任务名称"}),
                             [] { FormControl(InputProps{}.placeholder(u8"要完成什么？").maxLength(40)); });
                    FormItem(FormItemProps{}.field(String{u8"owner"}, model->owner).label(String{u8"负责人"}),
                             [] { FormControl(SelectProps{}.options(choices(members))); });
                    FormItem(FormItemProps{}.field(String{u8"priority"}, model->priority).label(String{u8"优先级"}),
                             [] { FormControl(SelectProps{}.options(choices(priorities))); });
                });
        });
}

void workspace(const ThemeConfig& theme, Binding<WindowSize> viewport, const Project& model) {
    const Spacing spacing{resolve_theme(theme), viewport.get().width < Spacing::fullWidth};
    page(
        theme, viewport, spacing, u8"项目看板", [] { secondary(String{u8"官网改版"}); },
        [model] {
            Button(
                ButtonProps{}.type(ButtonType::Primary).onClick([=] { model->edit({}); }), [] { Text(u8"新建任务"); },
                [] { Icon(IconProps{}.name(IconName::PlusOutlined)); });
        },
        [=] {
            Flex(FlexProps{}
                     .vertical(spacing.narrow)
                     .align(spacing.narrow ? FlexAlign::Stretch : FlexAlign::Center)
                     .gap(dp(spacing.gap)),
                 [=] {
                     std::vector<SegmentedOption> options{{u8"全部成员", u8"全部成员"}};
                     for (const auto& member : members) {
                         options.emplace_back(member, member);
                     }
                     Segmented(SegmentedProps{}.block(spacing.narrow).value(model->filter).onChange([=](String owner) {
                         batch([&] {
                             model->current.set(1);
                             model->filter.set(std::move(owner));
                         });
                     }),
                               std::move(options));
                     Progress(ProgressProps{}
                                  .size(ControlSize::Small)
                                  .layout(spacing.narrow ? LayoutStyle{} : fill())
                                  .percent(ryn::bind([=] {
                                      const auto total = std::ranges::count_if(
                                          model->tasks.get(), [&](const Task& task) { return model->matches(task); });
                                      return total ? 100.0F * float(model->lane(2).size()) / float(total) : 0.0F;
                                  })));
                 });
            const auto label = [model](std::size_t index) {
                return ryn::bind([=] {
                    return text(std::string(columns[index].bytes()) + "  " + std::to_string(model->lane(index).size()));
                });
            };
            const auto list = [=](Binding<std::vector<ListyItem<String>>> items) {
                auto props =
                    ListyProps<String>{}
                        .items(items)
                        .emptyContent(ListyEmpty{[] { secondary(String{u8"暂无任务"}); }})
                        .itemRender([=](ListyItemView<String> item) { taskCard(model, spacing, std::move(item)); });
                if (spacing.narrow) {
                    props.pagination().pageSize(3).current(model->current).onChange([=](std::size_t next, std::size_t) {
                        model->current.set(next);
                    });
                } else {
                    props.height(ryn::bind([=] {
                        return viewport.get().height - 2 * spacing.margin - 3 * spacing.unit - 3 * spacing.gap -
                               spacing.inlineGap;
                    }));
                }
                Listy(std::move(props));
            };
            if (spacing.narrow) {
                std::vector<SegmentedOption> lanes;
                for (std::size_t i = 0; i < columns.size(); ++i) {
                    lanes.emplace_back(columns[i], columns[i]).label(label(i));
                }
                Segmented(SegmentedProps{}.block().value(model->active).onChange([=](String next) {
                    batch([&] {
                        model->current.set(1);
                        model->active.set(std::move(next));
                    });
                }),
                          std::move(lanes));
                list(ryn::bind([=] { return model->lane(model->activeStage()); }));
            } else {
                Flex(FlexProps{}.gap(dp(spacing.gap)), [=] {
                    for (std::size_t index = 0; index < columns.size(); ++index) {
                        Flex(FlexProps{}.vertical(true).gap(dp(spacing.inlineGap)).layout(fill()), [=] {
                            const std::array<Status, 3> dots{Status::Default, Status::Processing, Status::Success};
                            Badge(BadgeProps{}.status(dots[index]).text(label(index)));
                            list(ryn::bind([=] { return model->lane(index); }));
                        });
                    }
                });
            }
            editor(spacing, viewport, model);
        });
}
} // namespace

Example board() {
    return {[model = std::make_shared<Board>()](const ThemeConfig& theme, Binding<WindowSize> viewport) {
                workspace(theme, viewport, model);
            },
            Spacing::fullWidth,
            624,
            {},
            Spacing::minWidth,
            680};
}

} // namespace rynui::web
