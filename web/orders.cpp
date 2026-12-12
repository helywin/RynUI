#include "examples.hpp"

#include <ryn/button.hpp>
#include <ryn/card.hpp>
#include <ryn/grid.hpp>
#include <ryn/icon.hpp>
#include <ryn/modal.hpp>
#include <ryn/pagination.hpp>
#include <ryn/segmented.hpp>
#include <ryn/statistic.hpp>
#include <ryn/steps.hpp>
#include <ryn/table.hpp>
#include <ryn/tag.hpp>

#include <array>
#include <cmath>
#include <memory>
#include <numeric>
#include <vector>

namespace rynui::web {
namespace {
using namespace ryn;
using namespace rynui::desktop;

struct Product final {
    String name;
    int price;
};

const std::array<Product, 5> catalog{
    {{u8"白蜡木书架", 1280}, {u8"亚麻休闲椅", 860}, {u8"胡桃木边几", 520}, {u8"折纸吊灯", 360}, {u8"釉面花器", 168}}};

struct Stage final {
    String name;
    PresetColor color;
    String action;
};

const std::array<Stage, 4> stages{{{u8"待付款", PresetColor::Orange, u8"确认收款"},
                                   {u8"待发货", PresetColor::Blue, u8"确认发货"},
                                   {u8"运输中", PresetColor::Purple, u8"确认签收"},
                                   {u8"已完成", PresetColor::Green, u8"关闭"}}};

struct Order final {
    String number;
    String client;
    std::size_t product{};
    int quantity{};
    std::size_t stage{};

    [[nodiscard]] int amount() const {
        return catalog[product].price * quantity;
    }

    friend bool operator==(const Order&, const Order&) = default;
};

String money(int amount) {
    auto digits = std::to_string(amount);
    for (auto pos = static_cast<int>(digits.size()) - 3; pos > 0; pos -= 3) {
        digits.insert(static_cast<std::size_t>(pos), ",");
    }
    return text("¥ " + digits);
}

struct Orders final {
    static constexpr std::size_t pageSize = 6;
    unsigned nextNumber{1049};
    Signal<std::vector<Order>> rows{std::vector<Order>{{u8"SO-1048", u8"青屿民宿", 0, 2, 1},
                                                       {u8"SO-1047", u8"南山书店", 3, 6, 0},
                                                       {u8"SO-1046", u8"有光咖啡", 1, 8, 2},
                                                       {u8"SO-1045", u8"禾木设计", 4, 3, 3},
                                                       {u8"SO-1044", u8"山野营地", 2, 4, 1},
                                                       {u8"SO-1043", u8"竹里茶室", 0, 1, 2},
                                                       {u8"SO-1042", u8"青屿民宿", 2, 5, 3},
                                                       {u8"SO-1041", u8"远方公寓", 3, 3, 1},
                                                       {u8"SO-1040", u8"禾木设计", 1, 2, 0},
                                                       {u8"SO-1039", u8"小满花房", 4, 12, 3},
                                                       {u8"SO-1038", u8"有光咖啡", 3, 3, 3},
                                                       {u8"SO-1037", u8"南山书店", 0, 6, 3}}};
    Signal<String> query{String{}};
    Signal<String> filter{String{u8"全部"}};
    Signal<std::size_t> current{1};
    Signal<Order> detail{Order{}};
    Signal<bool> reviewing{false};
    Signal<bool> creating{false};
    FormRef form;
    FormField<String> client;
    FormField<SelectSelection> product;
    FormField<SelectSelection> units;

    Orders() {
        required(client, u8"请填写客户名称");
        product.required(u8"请选择商品");
        units.required(u8"请选择数量");
    }

    std::vector<Order> filtered() const {
        const auto needle = folded(query.get());
        std::vector<Order> result;
        for (const auto& row : rows.get()) {
            if (filter.get() != u8"全部" && filter.get() != stages[row.stage].name) {
                continue;
            }
            if (needle.empty() || folded(row.client).find(needle) != std::string::npos ||
                folded(row.number).find(needle) != std::string::npos ||
                folded(catalog[row.product].name).find(needle) != std::string::npos) {
                result.push_back(row);
            }
        }
        return result;
    }

    void advance() {
        auto order = detail.get();
        if (order.stage + 1 == stages.size()) {
            reviewing.set(false);
            return;
        }
        auto data = rows.get();
        const auto it = std::ranges::find(data, order.number, &Order::number);
        if (it == data.end()) {
            return;
        }
        ++order.stage;
        *it = order;
        batch([&] {
            reviewing.set(false);
            rows.set(std::move(data));
            const auto pages = (filtered().size() + pageSize - 1) / pageSize;
            current.set(std::clamp(current.get(), std::size_t{1}, std::max(std::size_t{1}, pages)));
        });
    }

    void begin() {
        if (form.bound()) {
            static_cast<void>(form.reset());
        }
        batch([&] {
            client.set({});
            product.set(SelectValue{catalog[0].name});
            units.set(SelectValue{String{u8"1"}});
            creating.set(true);
        });
    }

    Order draft() const {
        const auto found = std::ranges::find(catalog, choice(product.get()), &Product::name);
        const auto count = choice(units.get());
        if (found == catalog.end() || count.empty()) {
            return {};
        }
        const auto index = static_cast<std::size_t>(found - catalog.begin());
        return {{}, client.get(), index, std::stoi(std::string(count.bytes())), 0};
    }

    void create() {
        auto value = draft();
        if (!creating.get() || !value.quantity) {
            return;
        }
        auto data = rows.get();
        value.number = text("SO-" + std::to_string(nextNumber++));
        data.insert(data.begin(), value);
        batch([&] {
            creating.set(false);
            filter.set(u8"全部");
            query.set({});
            current.set(1);
            rows.set(std::move(data));
        });
    }
};

using Store = std::shared_ptr<Orders>;

constexpr float fullWidth = 760;

struct OrderLayout final {
    Spacing spacing;
    bool narrow;
    CardSize cardSize;
    float height;

    OrderLayout(const ThemeSnapshot& theme, bool compact)
        : spacing(theme), narrow(compact), cardSize(compact ? CardSize::Small : CardSize::Default) {
        const auto& card = theme.card().metrics;
        const auto& metric = theme.statistic().metrics;
        const auto header = std::max(theme.typography().heading(TypographyLevel::H3).line_height, spacing.unit);
        const auto summary = metric.title_line_height + metric.title_gap + metric.content_line_height;
        const auto inset = compact ? card.body_padding_small : card.body_padding;
        if (compact) {
            spacing.margin = inset;
            spacing.gap = inset;
        }
        const auto filters =
            compact ? spacing.unit + theme.map().control_height_small + spacing.inlineGap : spacing.unit;
        height = std::ceil(2 * spacing.margin + header + 4 * spacing.gap + 4 * inset + summary + filters +
                           (Orders::pageSize + 1) * spacing.row + theme.pagination().metrics.item_size);
    }

    Binding<float> modalWidth(Binding<WindowSize> view, float preferred) const {
        return ryn::bind(
            [view, preferred, margin = spacing.margin] { return std::min(preferred, view.get().width - 2 * margin); });
    }
};

void summary(OrderLayout layout, const Store& model) {
    const auto spacing = layout.spacing;
    Card(CardProps{}.size(layout.cardSize), [=] {
        // A grid owns the available width inside a card's unconstrained content slot.
        Row(RowProps{}.gutter(dp(spacing.gap)).align(RowAlign::Middle), [=] {
            Col(ColProps{}.span(layout.narrow ? 12 : 8), [=] {
                Statistic(StatisticProps{}.title(u8"订单金额").prefix(u8"¥").value(ryn::bind([=] {
                    const auto& orders = model->rows.get();
                    return StatisticValue{
                        std::accumulate(orders.begin(), orders.end(), 0LL,
                                        [](auto sum, const Order& order) { return sum + order.amount(); })};
                })));
            });
            for (std::size_t index = 0; index < stages.size(); ++index) {
                if (layout.narrow && (index == 0 || index + 1 == stages.size())) {
                    continue;
                }
                Col(ColProps{}.span(layout.narrow ? 6 : 4), [=] {
                    Statistic(StatisticProps{}.title(stages[index].name).value(ryn::bind([=] {
                        return StatisticValue{std::ranges::count(model->rows.get(), index, &Order::stage)};
                    })));
                });
            }
        });
    });
}

void filters(OrderLayout layout, const Store& model) {
    const auto spacing = layout.spacing;
    Flex(FlexProps{}
             .vertical(layout.narrow)
             .align(layout.narrow ? FlexAlign::Stretch : FlexAlign::Center)
             .gap(dp(layout.narrow ? spacing.inlineGap : spacing.gap)),
         [=] {
             std::vector<SegmentedOption> options{{u8"全部", u8"全部"}};
             for (const auto& stage : stages) {
                 options.emplace_back(stage.name, stage.name);
             }
             Segmented(SegmentedProps{}
                           .size(layout.narrow ? ControlSize::Small : ControlSize::Middle)
                           .block(layout.narrow)
                           .value(model->filter)
                           .onChange([=](String value) {
                               batch([&] {
                                   model->filter.set(value);
                                   model->current.set(1);
                               });
                           }),
                       std::move(options));
             Input(InputProps{}
                       .value(model->query)
                       .placeholder(u8"搜索单号、客户或商品")
                       .allowClear(true)
                       .onChange([=](String value) {
                           batch([&] {
                               model->query.set(value);
                               model->current.set(1);
                           });
                       })
                       .layout(layout.narrow ? LayoutStyle{} : fill()),
                   InputPrefix{[] { Icon(IconProps{}.name(IconName::SearchOutlined)); }});
         });
}

void orderTable(OrderLayout layout, const Store& model) {
    const auto spacing = layout.spacing;
    const auto data = ryn::bind([=] { return model->filtered(); });
    using Column = TableColumn<Order>;
    using Cell = TableCell<Order>;
    std::vector<Column> columns{
        Column{
            u8"amount", u8"金额",
            [](Cell row) { Text(TypographyProps{}.content(ryn::bind([=] { return money(row.value().amount()); }))); }}
            .align(TableAlign::Right)
            .width((layout.narrow ? 2.75F : 3.5F) * spacing.unit),
        Column{u8"stage", u8"状态",
               [](Cell row) {
                   Tag(TagProps{}.color(ryn::bind([=] { return TagColor{stages[row.value().stage].color}; })),
                       [=] { Text(TextProps{}.content(ryn::bind([=] { return stages[row.value().stage].name; }))); });
               }}
            .align(TableAlign::Center)
            .width((layout.narrow ? 2.5F : 3.5F) * spacing.unit),
        Column{u8"action", u8"操作",
               [model](Cell row) {
                   Link(LinkProps{}.content(u8"详情").onClick([=] {
                       batch([&] {
                           model->detail.set(row.value());
                           model->reviewing.set(true);
                       });
                   }));
               }}
            .align(TableAlign::Right)
            .width((layout.narrow ? 1.75F : 2) * spacing.unit)};

    if (!layout.narrow) {
        columns.insert(columns.begin(),
                       Column{u8"product", u8"商品", [](Cell row) {
                                  Text(TypographyProps{}.ellipsis(TypographyEllipsis{}).content(ryn::bind([=] {
                                      const auto order = row.value();
                                      return text(std::string(catalog[order.product].name.bytes()) + " × " +
                                                  std::to_string(order.quantity));
                                  })));
                              }});
    }
    columns.insert(columns.begin(),
                   Column{u8"client", u8"客户", [](Cell row) {
                              Text(TypographyProps{}.ellipsis(TypographyEllipsis{}).content(ryn::bind([=] {
                                  return row.value().client;
                              })));
                          }});
    if (!layout.narrow) {
        columns.insert(
            columns.begin(),
            Column{u8"id", u8"订单编号",
                   [](Cell row) { Text(TypographyProps{}.content(ryn::bind([=] { return row.value().number; }))); }}
                .width(3.5F * spacing.unit));
    }
    Table(TableProps<Order>{}
              .dataSource(data)
              .rowKey([](const Order& order) { return order.number; })
              .current(model->current)
              .pageSize(Orders::pageSize)
              .size(ControlSize::Middle)
              .scrollY(spacing.row * Orders::pageSize)
              .columns(std::move(columns)),
          TableEmpty{[] { secondary(String{u8"没有匹配的订单，试试其他关键词或状态"}); }});
    Pagination(PaginationProps{}
                   .align(PaginationAlign::End)
                   .showSizeChanger(false)
                   .total(ryn::bind([data] { return data.get().size(); }))
                   .current(model->current)
                   .pageSize(Orders::pageSize)
                   .showTotal([](std::size_t total, PaginationRange) {
                       return text("共 " + std::to_string(total) + " 笔订单");
                   })
                   .onChange([model](std::size_t next, std::size_t) { model->current.set(next); }));
}

void details(OrderLayout layout, Binding<WindowSize> viewport, const Store& model) {
    const auto spacing = layout.spacing;
    Modal(ModalProps{}
              .open(model->reviewing)
              .centered(true)
              .width(layout.modalWidth(viewport, 540))
              .title(ryn::bind([=] { return text("订单详情  " + std::string(model->detail.get().number.bytes())); }))
              .okText(ryn::bind([=] { return stages[model->detail.get().stage].action; }))
              .cancelText(u8"返回")
              .onCancel([=](ModalCancelReason) { model->reviewing.set(false); })
              .onOk([=] { model->advance(); }),
          [=] {
              Flex(FlexProps{}.vertical(true).gap(dp(spacing.gap)), [=] {
                  if (layout.narrow) {
                      pairRow(u8"状态", ryn::bind([=] { return stages[model->detail.get().stage].name; }));
                  } else {
                      std::vector<StepsItem> steps;
                      for (const auto& stage : stages) {
                          steps.emplace_back(stage.name, stage.name);
                      }
                      Steps(StepsProps{}.size(StepsSize::Small).responsive(false).current(ryn::bind([=] {
                          return model->detail.get().stage;
                      })),
                            std::move(steps));
                  }
                  pairRow(u8"客户", ryn::bind([=] { return model->detail.get().client; }));
                  pairRow(u8"商品", ryn::bind([=] { return catalog[model->detail.get().product].name; }));
                  pairRow(u8"数量", ryn::bind([=] { return text(std::to_string(model->detail.get().quantity)); }));
                  pairRow(u8"订单金额", ryn::bind([=] { return money(model->detail.get().amount()); }));
              });
          });
}

void createOrder(OrderLayout layout, Binding<WindowSize> viewport, const Store& model) {
    Modal(
        ModalProps{}
            .open(model->creating)
            .centered(true)
            .width(layout.modalWidth(viewport, 440))
            .title(u8"新建订单")
            .okText(u8"创建订单")
            .cancelText(u8"取消")
            .onOk([=] { static_cast<void>(model->form.submit()); })
            .onCancel([=](ModalCancelReason) { model->creating.set(false); }),
        [=] {
            Form(
                FormProps{}.ref(model->form).layout(FormLayout::Vertical).focusFirstInvalid().onFinish([=](FormResult) {
                    model->create();
                }),
                [=] {
                    FormItem(FormItemProps{}.field(String{u8"client"}, model->client).label(String{u8"客户名称"}),
                             [] { FormControl(InputProps{}.placeholder(u8"输入客户名称").maxLength(24)); });
                    FormItem(FormItemProps{}.field(String{u8"product"}, model->product).label(String{u8"商品"}), [] {
                        std::vector<String> names;
                        for (const auto& product : catalog) {
                            names.push_back(product.name);
                        }
                        FormControl(SelectProps{}.options(choices(names)));
                    });
                    FormItem(FormItemProps{}.field(String{u8"quantity"}, model->units).label(String{u8"数量"}), [] {
                        FormControl(
                            SelectProps{}.options(choices({u8"1", u8"2", u8"3", u8"4", u8"5", u8"6", u8"8", u8"10"})));
                    });
                });
            pairRow(u8"应收金额", ryn::bind([=] { return money(model->draft().amount()); }));
        });
}

void workspace(const ThemeConfig& theme, Binding<WindowSize> viewport, const Store& model) {
    const OrderLayout layout{resolve_theme(theme), viewport.get().width < fullWidth};
    const auto spacing = layout.spacing;
    page(
        theme, viewport, spacing, u8"订单管理",
        [=] {
            if (!layout.narrow) {
                secondary(String{u8"木棉家居"});
            }
        },
        [model] {
            Button(
                ButtonProps{}.type(ButtonType::Primary).onClick([=] { model->begin(); }), [] { Text(u8"新建订单"); },
                [] { Icon(IconProps{}.name(IconName::PlusOutlined)); });
        },
        [=] {
            summary(layout, model);
            Card(CardProps{}.size(layout.cardSize), [=] {
                Flex(FlexProps{}.vertical(true).gap(dp(spacing.gap)), [=] {
                    filters(layout, model);
                    orderTable(layout, model);
                });
            });
            details(layout, viewport, model);
            createOrder(layout, viewport, model);
        });
}
} // namespace

Example orders() {
    const auto theme = resolve_theme(pageTheme(false, false));
    return {[model = std::make_shared<Orders>()](const ThemeConfig& config, Binding<WindowSize> viewport) {
                workspace(config, viewport, model);
            },
            fullWidth,
            OrderLayout(theme, false).height,
            {},
            352,
            OrderLayout(theme, true).height};
}

} // namespace rynui::web
