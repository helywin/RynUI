#include "pages.hpp"

#include <ryn/badge.hpp>
#include <ryn/button.hpp>
#include <ryn/card.hpp>
#include <ryn/flex.hpp>
#include <ryn/icon.hpp>
#include <ryn/modal.hpp>
#include <ryn/pagination.hpp>
#include <ryn/table.hpp>
#include <ryn/typography.hpp>

#include <string>
#include <utility>

namespace rynui::desktop {
namespace {

using namespace ryn;

std::vector<SelectOption> statuses() {
    std::vector<SelectOption> options;
    for (auto value : {DeviceStatus::Online, DeviceStatus::Maintenance, DeviceStatus::Offline}) {
        SelectOption option;
        option.value = *selection(value);
        option.label = statusLabel(value);
        options.push_back(std::move(option));
    }
    return options;
}

Status indicator(DeviceStatus status) {
    switch (status) {
    case DeviceStatus::Online:
        return Status::Success;
    case DeviceStatus::Maintenance:
        return Status::Warning;
    case DeviceStatus::Offline:
        return Status::Default;
    }
    return Status::Default;
}

void filters(Spacing spacing, const std::shared_ptr<Devices>& model) {
    Flex(FlexProps{}
             .vertical(spacing.narrow)
             .align(spacing.narrow ? FlexAlign::Stretch : FlexAlign::Center)
             .gap(dp(spacing.inlineGap)),
         [=] {
             Input(InputProps{}
                       .value(model->query)
                       .placeholder(u8"搜索设备名称、编号或区域")
                       .allowClear(true)
                       .onChange([model](String text) { model->search(std::move(text)); })
                       .layout(spacing.narrow ? LayoutStyle{} : fill()),
                   InputPrefix{[] { Icon(IconProps{}.name(IconName::SearchOutlined)); }});
             const auto controls = [=] {
                 Select(SelectProps{}
                            .value(model->filter)
                            .options(statuses())
                            .placeholder(u8"全部状态")
                            .allowClear()
                            .onChange([model](SelectSelection value) { model->select(std::move(value)); })
                            .layout(spacing.narrow ? fill() : LayoutStyle{}.width(dp(5 * spacing.unit))));
                 Button(
                     ButtonProps{}.onClick([model] { model->reset(); }), [] { Text(u8"重置"); },
                     [] { Icon(IconProps{}.name(IconName::ReloadOutlined)); });
             };
             if (spacing.narrow) {
                 Flex(FlexProps{}.align(FlexAlign::Center).gap(dp(spacing.inlineGap)), controls);
             } else {
                 controls();
             }
         });
}

TableColumn<Device> textColumn(String key, String label, String Device::* member) {
    return {key, label, [member](TableCell<Device> cell) {
                Text(TypographyProps{}
                         .content(ryn::bind([=] { return cell.value().*member; }))
                         .ellipsis(TypographyEllipsis{}));
            }};
}

void deviceTable(Spacing spacing, const std::shared_ptr<Devices>& model) {
    const auto data = ryn::bind([model] { return model->filtered(); });
    std::vector<TableColumn<Device>> columns{
        textColumn(u8"name", u8"设备名称", &Device::name),
        TableColumn<Device>{u8"status", u8"状态",
                            [](TableCell<Device> cell) {
                                Badge(BadgeProps{}
                                          .status(ryn::bind([cell] { return indicator(cell.value().status); }))
                                          .text(ryn::bind([cell] { return statusLabel(cell.value().status); })));
                            }}
            .width((spacing.narrow ? 3 : 4) * spacing.unit),
        TableColumn<Device>{u8"action", u8"操作",
                            [model](TableCell<Device> cell) {
                                Link(LinkProps{}.content(u8"编辑").onClick(
                                    [model, cell] { model->edit(cell.value()); }));
                            }}
            .align(TableAlign::Right)
            .width((spacing.narrow ? 2 : 3) * spacing.unit)};
    if (!spacing.narrow) {
        columns.insert(columns.begin(), textColumn(u8"id", u8"设备编号", &Device::id).width(4 * spacing.unit));
        columns.insert(columns.begin() + 2, textColumn(u8"area", u8"所在区域", &Device::area));
    }
    Table(TableProps<Device>{}
              .dataSource(data)
              .rowKey([](const Device& row) { return row.id; })
              .current(model->page)
              .pageSize(Devices::pageSize)
              .size(ControlSize::Middle)
              .scrollY(Devices::pageSize * spacing.row)
              .columns(std::move(columns)),
          TableEmpty{[] { Text(TypographyProps{}.type(TypographyType::Secondary).content(u8"没有匹配的设备")); }});
    Pagination(PaginationProps{}
                   .align(PaginationAlign::End)
                   .showSizeChanger(false)
                   .total(ryn::bind([data] { return data.get().size(); }))
                   .current(model->page)
                   .pageSize(Devices::pageSize)
                   .showTotal([](std::size_t total, PaginationRange) {
                       return String::from_utf8("共 " + std::to_string(total) + " 台设备").value();
                   })
                   .onChange([model](std::size_t next, std::size_t) { model->page.set(next); }));
}

void editor(Spacing spacing, Binding<WindowSize> viewport, const std::shared_ptr<Devices>& model) {
    Modal(ModalProps{}
              .open(model->editing)
              .centered(true)
              .width(spacing.modalWidth(viewport, 440))
              .title(ryn::bind([=] {
                  const auto& id = model->editId.get();
                  if (id.empty()) {
                      return String{u8"新增设备"};
                  }
                  return spacing.narrow ? String::from_utf8("编辑设备 " + std::string(id.bytes())).value()
                                        : String{u8"编辑设备"};
              }))
              .okText(u8"保存")
              .cancelText(u8"取消")
              .onOk([model] { static_cast<void>(model->form.submit()); })
              .onCancel([model](ModalCancelReason) { model->cancel(); }),
          [model] {
              Form(FormProps{}
                       .ref(model->form)
                       .layout(FormLayout::Vertical)
                       .focusFirstInvalid()
                       .onFinish([model](FormResult) { model->save(); }),
                   [model] {
                       FormItem(FormItemProps{}.field(String{u8"name"}, model->name).label(String{u8"设备名称"}),
                                [] { FormControl(InputProps{}.placeholder(u8"输入设备名称").maxLength(48)); });
                       FormItem(FormItemProps{}.field(String{u8"area"}, model->area).label(String{u8"所在区域"}),
                                [] { FormControl(InputProps{}.placeholder(u8"输入所在区域").maxLength(32)); });
                       FormItem(FormItemProps{}.field(String{u8"status"}, model->status).label(String{u8"设备状态"}),
                                [] { FormControl(SelectProps{}.options(statuses())); });
                   });
          });
}

} // namespace

void devicesPage(const ThemeConfig& config, Binding<WindowSize> viewport, const std::shared_ptr<Devices>& model) {
    const Spacing spacing{resolve_theme(config), viewport.get().width < Spacing::fullWidth};
    page(
        config, viewport, spacing, u8"设备管理",
        [] { Text(TypographyProps{}.type(TypographyType::Secondary).content(u8"示例数据仅在本次会话保留")); },
        [model] {
            Button(
                ButtonProps{}.type(ButtonType::Primary).onClick([model] { model->edit({}); }),
                [] { Text(u8"新增设备"); }, [] { Icon(IconProps{}.name(IconName::PlusOutlined)); });
        },
        [=] {
            Card(CardProps{}.size(spacing.cardSize), [=] {
                Flex(FlexProps{}.vertical(true).gap(dp(spacing.gap)), [=] {
                    filters(spacing, model);
                    deviceTable(spacing, model);
                });
            });
            editor(spacing, viewport, model);
        });
}

} // namespace rynui::desktop
