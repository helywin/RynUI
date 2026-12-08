#pragma once

#include <ryn/component.hpp>
#include <ryn/form_geometry.hpp>
#include <ryn/control_size.hpp>
#include <ryn/input_types.hpp>
#include <ryn/icon.hpp>
#include <ryn/layout_style.hpp>
#include <ryn/prop.hpp>
#include <ryn/string.hpp>
#include <ryn/text_direction.hpp>

#include <cstddef>
#include <functional>
#include <memory>
#include <optional>
#include <utility>

namespace ryn {
namespace detail {
struct ConfigDefaults;
}

class InputRef;

namespace detail {
struct FormAutoControlAccess;
struct FormFocusContext;
struct FormNativeControl;
std::pair<std::function<bool(const FormFocusContext&)>, std::function<void()>> capture_form_input(const InputRef&);
std::function<std::optional<FormControlGeometry>(const FormFocusContext&)> capture_form_input_geometry(const InputRef&);
FormNativeControl capture_form_native_input(const InputRef&);
struct InputPropsAccess;
struct PasswordPropsAccess;
struct SearchPropsAccess;
struct InputRefState;
struct TextAreaPropsAccess;
struct TextAreaPropsData;
struct OTPPropsAccess;
struct OTPInputCellConfig;
struct InputNumberPropsAccess;
struct InputNumberConfig;
class OTPComponentHost;
class AutoCompleteComponentHost;
class SelectComponentHost;

struct InputContentPadding final {
    float inline_start{};
    float block{};

    friend bool operator==(InputContentPadding, InputContentPadding) = default;
};

struct InputPropsData final {
    bool config_resolved_{};
    std::optional<Prop<String>> value_;
    std::optional<String> default_value_;
    Prop<String> placeholder_{String{}};
    Prop<TextDirection> direction_{TextDirection::Auto};
    bool explicit_direction_{};
    Prop<ControlSize> size_{ControlSize::Middle};
    bool explicit_size_{};
    Prop<InputStatus> status_{InputStatus::Default};
    Prop<InputVariant> variant_{InputVariant::Outlined};
    Prop<bool> disabled_{false};
    bool explicit_disabled_{};
    Prop<bool> read_only_{false};
    std::optional<Prop<bool>> allow_clear_;
    Prop<bool> clear_disabled_{false};
    Prop<IconSource> clear_icon_{IconSource{IconName::CloseCircleFilled}};
    std::function<void()> on_clear_;
    std::optional<Prop<std::size_t>> max_length_;
    std::optional<Prop<bool>> show_count_;
    Prop<InputCountOptions> count_{InputCountOptions{}};
    std::function<std::size_t(StringView)> count_strategy_;
    std::function<String(InputCountInfo)> count_formatter_;
    std::function<String(String, std::size_t)> exceed_formatter_;
    std::function<void(String)> on_change_;
    std::function<void(String)> on_submit_;
    std::function<void()> on_focus_;
    std::function<void()> on_blur_;
    Prop<InputPurpose> purpose_{InputPurpose::Text};
    Prop<InputCapitalization> capitalization_{InputCapitalization::None};
    Prop<bool> autocorrect_{true};
    bool auto_focus_{};
    bool search_control_height_{};
    std::shared_ptr<InputRefState> reference_;
    LayoutStyle layout_;
};
} // namespace detail

class InputRef final {
public:
    InputRef();
    [[nodiscard]] bool focus(InputFocusOptions options = {}) const;
    [[nodiscard]] bool blur() const;
    // UTF-8 byte offsets must be complete grapheme boundaries.
    [[nodiscard]] bool select(std::size_t anchor, std::size_t caret) const;
    [[nodiscard]] bool bound() const;

private:
    template <class> friend class InputPropsBase;
    friend std::pair<std::function<bool(const detail::FormFocusContext&)>, std::function<void()>>
    detail::capture_form_input(const InputRef&);
    friend std::function<std::optional<FormControlGeometry>(const detail::FormFocusContext&)>
    detail::capture_form_input_geometry(const InputRef&);
    friend detail::FormNativeControl detail::capture_form_native_input(const InputRef&);
    friend struct detail::ConfigDefaults;
    friend struct detail::FormAutoControlAccess;
    std::shared_ptr<detail::InputRefState> state_;
};

template <class Derived> class InputPropsBase {
public:
    Derived& value(Prop<String> value) {
        common_.value_ = std::move(value);
        return self();
    }

    template <std::size_t N> Derived& value(const char8_t (&value)[N]) {
        return this->value(String{value});
    }

    Derived& defaultValue(String value) {
        common_.default_value_ = std::move(value);
        return self();
    }

    template <std::size_t N> Derived& defaultValue(const char8_t (&value)[N]) {
        return defaultValue(String{value});
    }

    Derived& placeholder(Prop<String> value) {
        common_.placeholder_ = std::move(value);
        return self();
    }

    template <std::size_t N> Derived& placeholder(const char8_t (&value)[N]) {
        return placeholder(String{value});
    }

    Derived& size(Prop<ControlSize> value) {
        common_.size_ = std::move(value);
        common_.explicit_size_ = true;
        return self();
    }

    Derived& direction(Prop<TextDirection> value) {
        common_.direction_ = std::move(value);
        common_.explicit_direction_ = true;
        return self();
    }

    Derived& status(Prop<InputStatus> value) {
        common_.status_ = std::move(value);
        return self();
    }

    Derived& variant(Prop<InputVariant> value) {
        common_.variant_ = std::move(value);
        return self();
    }

    Derived& disabled(Prop<bool> value) {
        common_.disabled_ = std::move(value);
        common_.explicit_disabled_ = true;
        return self();
    }

    Derived& readOnly(Prop<bool> value) {
        common_.read_only_ = std::move(value);
        return self();
    }

    Derived& allowClear(Prop<bool> value) {
        common_.allow_clear_ = std::move(value);
        return self();
    }

    Derived& maxLength(Prop<std::size_t> value) {
        common_.max_length_ = std::move(value);
        return self();
    }

    Derived& clearDisabled(Prop<bool> value) {
        common_.clear_disabled_ = std::move(value);
        return self();
    }

    Derived& clearIcon(Prop<IconSource> value) {
        common_.clear_icon_ = std::move(value);
        return self();
    }

    Derived& onClear(std::function<void()> callback) {
        common_.on_clear_ = std::move(callback);
        return self();
    }

    Derived& onChange(std::function<void(String)> callback) {
        common_.on_change_ = std::move(callback);
        return self();
    }

    Derived& showCount(Prop<bool> value = true) {
        common_.show_count_ = std::move(value);
        return self();
    }

    Derived& count(Prop<InputCountOptions> value) {
        common_.count_ = std::move(value);
        return self();
    }

    Derived& countStrategy(std::function<std::size_t(StringView)> callback) {
        common_.count_strategy_ = std::move(callback);
        return self();
    }

    Derived& countFormatter(std::function<String(InputCountInfo)> callback) {
        common_.count_formatter_ = std::move(callback);
        return self();
    }

    Derived& exceedFormatter(std::function<String(String, std::size_t)> callback) {
        common_.exceed_formatter_ = std::move(callback);
        return self();
    }

    Derived& onSubmit(std::function<void(String)> callback) {
        common_.on_submit_ = std::move(callback);
        return self();
    }

    Derived& onFocus(std::function<void()> callback) {
        common_.on_focus_ = std::move(callback);
        return self();
    }

    Derived& onBlur(std::function<void()> callback) {
        common_.on_blur_ = std::move(callback);
        return self();
    }

    Derived& ref(const InputRef& value) {
        common_.reference_ = value.state_;
        return self();
    }

    Derived& autoFocus(bool value = true) {
        common_.auto_focus_ = value;
        return self();
    }

    Derived& purpose(Prop<InputPurpose> value) {
        common_.purpose_ = std::move(value);
        return self();
    }

    Derived& capitalization(Prop<InputCapitalization> value) {
        common_.capitalization_ = std::move(value);
        return self();
    }

    Derived& autocorrect(Prop<bool> value) {
        common_.autocorrect_ = std::move(value);
        return self();
    }

    Derived& layout(LayoutStyle value) {
        common_.layout_ = std::move(value);
        return self();
    }

protected:
    friend struct detail::ConfigDefaults;
    friend struct detail::FormAutoControlAccess;
    friend class detail::AutoCompleteComponentHost;
    friend struct detail::InputPropsAccess;
    friend struct detail::PasswordPropsAccess;
    friend struct detail::SearchPropsAccess;
    friend struct detail::TextAreaPropsAccess;
    friend struct detail::OTPPropsAccess;
    friend struct detail::InputNumberPropsAccess;
    detail::InputPropsData common_;

private:
    Derived& self() {
        return static_cast<Derived&>(*this);
    }
};

class InputProps final : public InputPropsBase<InputProps> {
private:
    friend class detail::OTPComponentHost;
    friend class detail::SelectComponentHost;
    friend struct detail::InputPropsAccess;
    friend struct detail::PasswordPropsAccess;
    friend struct detail::TextAreaPropsAccess;
    friend struct detail::OTPPropsAccess;
    friend struct detail::InputNumberPropsAccess;
    std::optional<Prop<bool>> password_visible_;
    std::shared_ptr<void> password_lifetime_;
    std::optional<Prop<bool>> suffix_presence_;
    std::shared_ptr<detail::TextAreaPropsData> textarea_;
    std::shared_ptr<detail::OTPInputCellConfig> otp_;
    std::shared_ptr<detail::InputNumberConfig> number_;
    bool fit_affixes_{};
    bool mirror_affixes_{};
    bool reserve_borderless_frame_{};
    Prop<std::optional<detail::InputContentPadding>> content_padding_{std::optional<detail::InputContentPadding>{}};
    Prop<std::optional<float>> embedded_value_opacity_{std::optional<float>{}};
    Prop<bool> embedded_font_box_caret_{false};
};

struct InputPrefixSlot final {};

struct InputSuffixSlot final {};

using InputPrefix = SlotContent<InputPrefixSlot>;
using InputSuffix = SlotContent<InputSuffixSlot>;

void Input(InputProps props, std::optional<InputPrefix> prefix = {}, std::optional<InputSuffix> suffix = {});

} // namespace ryn
