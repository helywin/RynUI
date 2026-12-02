#include "component/config_defaults.hpp"
#include "component/input_component.hpp"
#include "component/form_focus_context.hpp"
#include "component/form_native_control.hpp"
#include <ryn/form.hpp>
#include "component/form_control_binding.hpp"
#include "component/input_affix_action.hpp"
#include "component/input_material_transition.hpp"
#include "component/input_caret_blink.hpp"
#include "component/space_compact.hpp"
#include "runtime/layout_style_adapter.hpp"
#include "runtime/prop_connection.hpp"
#include "theme/input_tokens.hpp"
#include "component/otp_input_cell.hpp"
#include "component/input_number_actions.hpp"
#include "i18n/number_format.hpp"
#include "reactive/untracked.hpp"
#include "runtime/config_context.hpp"
#include <ryn/password.hpp>
#include <ryn/text.hpp>
#include <ryn/text_area.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <thread>
#include <utility>

namespace ryn::detail {
struct InputRefState final {
    std::thread::id owner{std::this_thread::get_id()};
    std::optional<runtime::ComponentId> binding;
    std::uint64_t generation{};
    const WindowComponentServices* form_window{};
    bool form_enter_capable{};
    std::function<void()> form_connection_cleanup;
    std::function<bool(InputFocusOptions)> focus;
    std::function<bool(const FormFocusContext&)> form_focus;
    std::function<std::optional<FormControlGeometry>(const FormFocusContext&)> form_geometry;
    std::function<bool()> blur;
    std::function<bool(std::size_t, std::size_t)> select;
    std::function<bool()> reset_form_draft;

    void ensure_owner() const {
        if (owner != std::this_thread::get_id()) {
            throw std::logic_error("InputRef requires its owner thread");
        }
    }
};

namespace {
thread_local InputComponentHost* active_input_host{};
constexpr auto text_dirty = runtime::DirtyFlags::Text | runtime::DirtyFlags::Measure | runtime::DirtyFlags::Layout |
                            runtime::DirtyFlags::Geometry;

struct InputContainerPresentation {
    runtime::Rect bounds;
    runtime::Rect clip;
    runtime::Rect decoration_clip;
    float radius{};
    float border_width{};
    Color background;
    Color border;
    ShadowList shadows;
    std::array<Color, input_shadow_layer_capacity> shadow_colors;
    float shadow_opacity{};
    std::array<bool, 4> corners{true, true, true, true};
    InputVariant variant{InputVariant::Outlined};
    Color focus_color;
    float focus_width{};
    bool focus_visible{};
    float inherited_opacity{1};
    friend bool operator==(const InputContainerPresentation&, const InputContainerPresentation&) = default;
};

struct TextAreaState {
    std::size_t rows{4};
    TextAreaAutoSize auto_size;
    bool wrap{true};
    TextAreaResize resize{TextAreaResize::Vertical};
    std::function<void(TextAreaSize)> on_resize;
    runtime::Size clear_size;
    runtime::Size count_size;
    float footer_height{};
    float vertical_scroll{};
    std::optional<float> resized_width;
    std::optional<float> resized_height;
    std::optional<float> preferred_x;
    bool reveal_caret{true};
    std::optional<input::PointerIdentity> resizing_pointer;
    runtime::Point resize_start;
    TextAreaSize resize_initial;
    std::optional<TextAreaSize> published_size;
};

struct InputNumberState final {
    explicit InputNumberState(std::shared_ptr<InputNumberConfig> config)
        : config(std::move(config)),
          model(read_prop(this->config->options), this->config->initial, this->config->value.has_value()),
          locale(read_prop(this->config->locale)), edit_locale(locale) {}

    std::shared_ptr<InputNumberConfig> config;
    NumberModel model;
    StatisticLocale locale;
    StatisticLocale edit_locale;
    std::uint64_t revision{};
    std::uint64_t edit_generation{};
    bool format_frozen{};
    InputNumberActions actions;
    InputNumberActions spinner_up;
    InputNumberActions spinner_down;
    bool custom_prefix{};
    InputNumberMode mode{InputNumberMode::Input};
    std::optional<NumberValue> emitted;
    std::function<void()> failure_cleanup;
    std::function<String()> input_context;
    bool controls{true};
    bool keyboard{true};
    bool composition_active{};
    bool edited{};
};

template <class F> void number_callback(const std::function<void()>& cleanup, F&& callback) {
    try {
        callback();
    } catch (...) {
        if (cleanup) {
            cleanup();
        }
        throw;
    }
}

String format_number(const InputNumberState& state, bool typing, String draft) {
    auto plain = NumberModel::format(state.model.value());
    const auto config = state.config;
    const auto formatter = config->formatter;
    const auto explicit_separator = state.edit_locale.decimal_separator;
    const auto cleanup = state.failure_cleanup;
    const auto context = state.input_context;
    if (!formatter) {
        if (plain.empty()) {
            return plain;
        }
        NumberFormatOptions options;
        options.grouping = false;
        return format_decimal_text(plain, state.edit_locale, options);
    }
    // Explicit formatters retain their original canonical input and explicit separator contract.
    const auto separator = config->separator ? explicit_separator : String{u8"."};
    if (separator != String{u8"."}) {
        auto text = std::string{plain.bytes()};
        const auto dot = text.find('.');
        if (dot != text.npos) {
            text.replace(dot, 1, separator.bytes());
            plain = String::from_utf8(text).value();
        }
    }
    if (!typing) {
        draft = context ? context() : plain;
    }
    try {
        return formatter(plain, {typing, std::move(draft)});
    } catch (...) {
        if (cleanup) {
            cleanup();
        }
        throw;
    }
}

std::optional<NumberValue> parse_number(const InputNumberState& state, String draft, bool finish = false) {
    const auto parser = state.config->parser;
    const auto model = state.model;
    if (parser) {
        const auto cleanup = state.failure_cleanup;
        try {
            draft = parser(std::move(draft));
        } catch (...) {
            if (cleanup) {
                cleanup();
            }
            throw;
        }
    } else {
        draft = parse_decimal_text(draft, state.edit_locale);
    }
    return model.parse(draft.bytes(), finish);
}

struct InputState {
    runtime::ComponentId applied_prefix;
    runtime::ComponentId applied_suffix;
    MountedInputComponent mounted;
    bool controlled{};
    std::optional<Prop<String>> authoritative_value;
    bool disabled{};
    bool read_only{};
    bool focused{};
    bool focus_visible{};
    bool active{true};
    TextDirection direction{TextDirection::Auto};
    bool align_inherited_direction{};
    std::optional<runtime::SemanticTypography> inherited_typography;
    std::function<void(String)> on_internal_commit;
    std::function<void(String)> on_internal_blur;
    std::function<void()> on_internal_cancel;
    std::function<void()> on_owner_form_reset;
    bool password{};
    bool visible{};
    std::optional<input::TextInputProperties> session_properties;
    InputPurpose purpose{InputPurpose::Text};
    InputCapitalization capitalization{InputCapitalization::None};
    bool autocorrect{true};
    std::shared_ptr<InputRefState> reference;
    bool allow_clear{};
    bool clear_disabled{};
    std::function<void()> on_clear;
    bool custom_suffix{};
    Signal<bool> clear_visible{false};
    bool show_count{};
    InputCountOptions count_options;
    std::optional<std::size_t> hard_max;
    std::function<std::size_t(StringView)> count_strategy;
    std::function<String(InputCountInfo)> count_formatter;
    std::function<String(String, std::size_t)> exceed_formatter;
    Signal<String> count_text{String{}};
    runtime::NodeId count_node;
    std::size_t count_value{};
    bool count_exceeded{};
    std::optional<std::uint64_t> count_revision;
    std::uint64_t count_generation{};
    bool counting{};
    bool count_ready{};
    bool search_control_height{};
    bool reserve_borderless_frame{};
    detail::InputSelectionLayout selection_layout{detail::InputSelectionLayout::Default};
    std::shared_ptr<void> password_lifetime;
    std::size_t hovering_pointers{};
    std::optional<input::PointerIdentity> selecting_pointer;
    runtime::Point last_selection_position;
    ControlSize size{ControlSize::Middle};
    InputStatus status{InputStatus::Default};
    InputVariant variant{InputVariant::Outlined};
    String placeholder;
    std::optional<float> embedded_value_opacity;
    bool embedded_font_box_caret{};
    std::function<void(String)> on_change;
    std::function<void(String)> on_submit;
    std::function<void()> on_form_submit;
    std::function<void()> on_focus;
    std::function<void()> on_blur;
    runtime::NodeId viewport;
    TextSceneId text_scene;
    TextSceneId selected_scene;
    TextSceneId placeholder_scene;
    runtime::SceneFragmentId text_fragment;
    std::vector<graphics::SceneDrawCommand> text_commands;
    std::vector<graphics::SceneDrawCommand> pending_text_commands;
    runtime::SceneFragmentId container_fragment;
    component::RetainedSurfaceId selection_surface;
    component::RetainedSurfaceId overlay_surface;
    // Both shadow kinds retain all slots; changing a typed list never changes topology.
    std::vector<graphics::RoundedEffectId> container_effects;
    std::optional<CompactMetadata> compact;
    std::weak_ptr<CompactContext> compact_context;
    std::optional<InputContainerPresentation> container_presentation;
    std::vector<graphics::SceneDrawCommand> container_commands;
    std::optional<InputPaintSnapshot> published_paint;
    std::optional<runtime::Rect> container_clip;
    runtime::Rect next_container_clip;
    layout::InputContentLayout layout;
    runtime::SemanticTypography typography;
    Signal<runtime::SemanticTypography> slot_typography{runtime::SemanticTypography{}};
    Signal<runtime::SemanticForeground> slot_foreground{runtime::SemanticForeground{0, 0, 0, 1}};
    theme_runtime::Subscription theme_subscription;
    InputLayoutSnapshot geometry;
    InputCaretBlink caret_blink;
    InputDisplayState display;
    std::unique_ptr<InputMaterialTransition> transition;
    text::TextCaretMap carets;
    text::TextCaretAffinity affinity{text::TextCaretAffinity::Downstream};
    bool mapped_rtl_editor_edges{};
    std::vector<TextCoverageClip> selected_clips;
    std::vector<graphics::QuadInstance> selection_quads;
    std::vector<graphics::QuadInstance> overlay_quads;
    std::optional<std::size_t> caret_surface_offset;
    std::uint64_t measured_value_revision{};
    std::unique_ptr<TextAreaState> textarea;
    std::shared_ptr<OTPInputCellConfig> otp;
    std::unique_ptr<InputNumberState> number;
    String mask_glyph{u8"•"};
};

bool synchronize_input_carets(TextSceneService& scene, InputState& state) {
    const auto display = state.display.snapshot();
    const bool rtl_editor_edges = state.align_inherited_direction && state.direction == TextDirection::RightToLeft &&
                                  !state.number && !state.password && !display.placeholder && !display.composing;
    if (state.carets.revision() == scene.text_state(state.text_scene).revision() &&
        state.mapped_rtl_editor_edges == rtl_editor_edges) {
        return true;
    }
    const bool mapped = state.textarea ? scene.synchronize_line_caret_map(state.text_scene, state.carets)
                                       : scene.synchronize_caret_map(state.text_scene, state.carets, rtl_editor_edges);
    if (mapped) {
        state.mapped_rtl_editor_edges = rtl_editor_edges;
    }
    return mapped;
}

struct InputSlotState {};

struct InputVisuals {
    Color background;
    Color border;
    Color foreground;
    Color affix;
    Color caret;
    const ShadowList* shadow{};
    bool shadow_visible{};
};

input::TextInputProperties input_properties(const InputState& state) noexcept {
    input::TextInputProperties result;
    result.type = static_cast<input::TextInputType>(state.purpose);
    result.capitalization = static_cast<input::TextCapitalization>(state.capitalization);
    result.autocorrect = state.autocorrect;
    if (state.password) {
        result.type = state.visible ? input::TextInputType::password_visible : input::TextInputType::password_hidden;
        result.autocorrect = false;
    }
    return result;
}

InputVisuals resolve_visuals(const InputState& state, const InputTokenSet& tokens) {
    const auto& colors = tokens.colors;
    const bool error =
        state.status == InputStatus::Error || (state.status == InputStatus::Default && state.count_exceeded);
    const bool warning = state.status == InputStatus::Warning;
    const Color status_color = error ? colors.error_border : warning ? colors.warning_border : colors.border;
    const Color hover_border = error     ? colors.error_hover_border
                               : warning ? colors.warning_hover_border
                                         : colors.hover_border;
    const Color active_border = error || warning ? status_color : colors.active_border;
    const Color foreground = state.disabled ? colors.disabled_foreground : colors.foreground;
    InputVisuals result{
        state.disabled            ? colors.disabled_background
        : state.focused           ? colors.active_background
        : state.hovering_pointers ? colors.hover_background
                                  : colors.background,
        state.disabled            ? (error || warning ? status_color : colors.disabled_border)
        : state.focused           ? active_border
        : state.hovering_pointers ? hover_border
                                  : status_color,
        foreground,
        state.disabled     ? foreground
        : error || warning ? status_color
                           : foreground,
        error     ? colors.error_caret
        : warning ? colors.warning_caret
                  : colors.caret,
        error     ? &tokens.error_active_shadow
        : warning ? &tokens.warning_active_shadow
                  : &tokens.active_shadow,
        state.focused && !state.disabled,
    };
    const Color transparent{0, 0, 0, 0};
    if (state.variant == InputVariant::Borderless) {
        result.background = transparent;
        result.foreground = error || warning ? status_color : foreground;
        result.affix = result.foreground;
        result.shadow_visible = false;
    } else if (state.variant == InputVariant::Filled) {
        result.background =
            state.disabled  ? colors.disabled_background
            : state.focused ? colors.active_background
            : error         ? (state.hovering_pointers ? colors.error_hover_background : colors.error_background)
            : warning       ? (state.hovering_pointers ? colors.warning_hover_background : colors.warning_background)
            : state.hovering_pointers ? colors.filled_hover_background
                                      : colors.filled_background;
        result.border = state.disabled ? colors.disabled_border : state.focused ? active_border : transparent;
        result.foreground = state.disabled ? colors.disabled_foreground
                            : error        ? colors.error_foreground
                            : warning      ? colors.warning_foreground
                                           : foreground;
        result.shadow_visible = false;
    } else if (state.variant == InputVariant::Underlined) {
        if (state.disabled) {
            result.background = colors.background;
        }
        result.shadow_visible = false;
    }
    return result;
}

std::array<float, 4> channels(Color color) {
    return {color.red(), color.green(), color.blue(), color.alpha()};
}

InputMaterialValues material_values(const InputState& state, const InputTokenSet& tokens) {
    const auto visual = resolve_visuals(state, tokens);
    InputMaterialValues result;
    result.colors[0] = visual.background;
    result.colors[1] = visual.border;
    result.colors[2] = visual.foreground;
    result.colors[3] = visual.affix;
    result.colors[4] = visual.caret;
    result.colors[5] = tokens.colors.placeholder;
    result.colors[6] = tokens.colors.selection_background;
    result.colors[7] = tokens.colors.selection_foreground;
    if (state.embedded_value_opacity) {
        // The selected preview uses value ink. Its editable paint group
        // dims the preview and caret together after they have overlapped.
        result.colors[5] = visual.foreground;
    }
    for (std::size_t i = 0; i < input_shadow_layer_capacity; ++i) {
        result.colors[8 + i] = i < visual.shadow->size() ? (*visual.shadow)[i].color : Color(0, 0, 0, 0);
    }
    result.shadow_opacity = visual.shadow_visible ? 1.0F : 0.0F;
    return result;
}

runtime::Rect translated_bounds(const runtime::NodeStore& nodes, runtime::NodeId id) {
    const auto& node = nodes.require(id);
    auto result = node.bounds;
    // Layout bounds are absolute, and scene translation is stored per node.
    result.x += node.translation.x;
    result.y += node.translation.y;
    return result;
}

graphics::QuadInstance clipped_quad(runtime::Rect bounds, runtime::Rect clip, runtime::Size, std::array<float, 4> color,
                                    float opacity) {
    bounds = graphics::intersect_effect_bounds(bounds, clip);
    return {{bounds.x, bounds.y, bounds.width, bounds.height}, color, opacity};
}

runtime::Rect pixel_clip(runtime::Rect clip, float scale) {
    const float left = std::ceil(clip.x * scale) / scale;
    const float top = std::ceil(clip.y * scale) / scale;
    const float right = std::floor((clip.x + clip.width) * scale) / scale;
    const float bottom = std::floor((clip.y + clip.height) * scale) / scale;
    return {left, top, std::max(0.0F, right - left), std::max(0.0F, bottom - top)};
}

void check(bool result) {
    if (!result) {
        throw std::runtime_error("Input visual coverage mapping failed");
    }
}

void check(input::TextEditResult result) {
    if (!result) {
        throw std::runtime_error("Input editor update failed");
    }
}

void validate(ControlSize value) {
    if (value != ControlSize::Small && value != ControlSize::Middle && value != ControlSize::Large) {
        throw std::invalid_argument("Invalid Input size");
    }
}

void validate(InputStatus value) {
    if (value != InputStatus::Default && value != InputStatus::Warning && value != InputStatus::Error) {
        throw std::invalid_argument("Invalid Input status");
    }
}

void validate(InputPurpose value) {
    if (value < InputPurpose::Text || value > InputPurpose::Number) {
        throw std::invalid_argument("Invalid Input purpose");
    }
}

void validate(InputCapitalization value) {
    if (value < InputCapitalization::None || value > InputCapitalization::Letters) {
        throw std::invalid_argument("Invalid Input capitalization");
    }
}

void validate(InputVariant value) {
    if (value < InputVariant::Outlined || value > InputVariant::Underlined) {
        throw std::invalid_argument("Invalid Input variant");
    }
}

void validate(InputCountOptions value) {
    if (value.unit < InputCountUnit::Scalar || value.unit > InputCountUnit::Grapheme) {
        throw std::invalid_argument("Invalid Input count unit");
    }
}

std::size_t count_value(StringView value, InputCountUnit unit, const std::function<std::size_t(StringView)>& strategy) {
    if (strategy) {
        return strategy(value);
    }
    input::TextBoundaryMap boundaries;
    if (!boundaries.assign(value.bytes())) {
        throw std::invalid_argument("Invalid Input count value");
    }
    return unit == InputCountUnit::Grapheme ? boundaries.grapheme_count() : boundaries.scalar_count();
}
} // namespace

struct InputPropsAccess {
    static void mount(InputComponentHost& owner, const InputProps& props, std::optional<InputPrefix> prefix,
                      const std::optional<InputSuffix>& suffix) {
        // Resolve and validate before allocating component, editor or interaction identities.
        if (props.common_.value_ && props.common_.default_value_) {
            throw std::invalid_argument("Input value and defaultValue are mutually exclusive");
        }
        auto number = props.number_ ? std::make_unique<InputNumberState>(props.number_) : nullptr;
        const auto initial = number                 ? format_number(*number, false, {})
                             : props.common_.value_ ? read_prop(*props.common_.value_)
                                                    : props.common_.default_value_.value_or(String{});
        const auto direction = read_prop(props.common_.direction_);
        if (!text::valid_text_direction(direction)) {
            throw std::invalid_argument("Invalid Input text direction");
        }
        if (props.otp_) {
            validate_otp_mask(read_prop(props.otp_->mask));
        }
        if (props.textarea_) {
            const auto rows = read_prop(props.textarea_->rows);
            const auto autosize = read_prop(props.textarea_->auto_size);
            const auto resize = read_prop(props.textarea_->resize);
            if (rows == 0 || autosize.min_rows == 0 || (autosize.max_rows && *autosize.max_rows < autosize.min_rows) ||
                resize < TextAreaResize::None || resize > TextAreaResize::Both) {
                throw std::invalid_argument("Invalid TextArea sizing configuration");
            }
        }
        auto& build = runtime::require_component_build_context();
        const auto compact = nearest_compact(build);
        const auto size =
            compact && !props.common_.explicit_size_ ? compact->metadata.size : read_prop(props.common_.size_);
        const auto status = read_prop(props.common_.status_);
        const auto variant = read_prop(props.common_.variant_);
        validate(size);
        validate(status);
        validate(variant);
        const auto count_options = read_prop(props.common_.count_);
        validate(count_options);
        const auto purpose = read_prop(props.common_.purpose_);
        const auto capitalization = read_prop(props.common_.capitalization_);
        validate(purpose);
        validate(capitalization);
        if (props.common_.reference_) {
            props.common_.reference_->ensure_owner();
            if (props.common_.reference_->binding) {
                throw std::invalid_argument("InputRef is already bound to a live Input");
            }
        }
        const auto disabled = read_prop(props.common_.disabled_);
        const auto read_only = read_prop(props.common_.read_only_);
        const input::TextEditorLimits limits{props.common_.max_length_ ? read_prop(*props.common_.max_length_)
                                                                       : std::numeric_limits<std::size_t>::max()};
        auto& host = *owner.host_;
        const auto component = build.mount_component<InputState>();
        auto& state = build.state<InputState>(component);
        state.mounted.component = component;
        state.mounted.node = build.root(component);
        state.otp = props.otp_;
        state.number = std::move(number);
        if (state.number) {
            state.number->input_context = [&owner, component] {
                const auto* live = owner.host_->components().state<InputState>(component);
                if (!live) {
                    return String{};
                }
                return String::from_utf8(owner.editors_.require(live->mounted.editor).value()).value();
            };
            state.number->failure_cleanup = [&owner, component] {
                if (const auto* live = owner.host_->components().state<InputState>(component); live && live->number) {
                    const auto actions = live->number->actions;
                    const auto up = live->number->spinner_up;
                    const auto down = live->number->spinner_down;
                    cancel_input_number_actions(*owner.host_, actions);
                    cancel_input_number_actions(*owner.host_, up);
                    cancel_input_number_actions(*owner.host_, down);
                }
            };
            state.number->controls = read_prop(state.number->config->controls);
            state.number->keyboard = read_prop(state.number->config->keyboard);
            state.number->mode = read_prop(state.number->config->mode);
        }
        if (props.textarea_) {
            state.textarea = std::make_unique<TextAreaState>();
            state.textarea->rows = read_prop(props.textarea_->rows);
            state.textarea->auto_size = read_prop(props.textarea_->auto_size);
            state.textarea->wrap = read_prop(props.textarea_->wrap);
            state.textarea->resize = read_prop(props.textarea_->resize);
            state.textarea->on_resize = props.textarea_->on_resize;
        }
        if (compact) {
            compact->claim(component);
            state.compact = compact->metadata;
            state.compact_context = compact;
            build.on_resource_cleanup(component, [compact, component] { compact->detach(component); });
        }
        state.controlled = props.common_.value_.has_value();
        state.authoritative_value = props.common_.value_;
        state.direction = direction;
        state.align_inherited_direction = !props.common_.explicit_direction_ && !state.textarea && !state.otp;
        state.size = size;
        state.status = status;
        state.variant = variant;
        state.disabled = disabled;
        state.read_only = read_only;
        state.password = props.password_visible_.has_value();
        state.visible = props.password_visible_ ? read_prop(*props.password_visible_) : true;
        if (state.otp) {
            const auto mask = read_prop(state.otp->mask);
            state.password = mask.enabled;
            state.visible = !mask.enabled;
            state.mask_glyph = mask.glyph;
        }
        state.allow_clear = props.common_.allow_clear_ && read_prop(*props.common_.allow_clear_);
        state.clear_disabled = read_prop(props.common_.clear_disabled_);
        state.on_clear = props.common_.on_clear_;
        state.custom_suffix = props.suffix_presence_ ? read_prop(*props.suffix_presence_) : suffix.has_value();
        state.search_control_height = props.common_.search_control_height_;
        state.show_count = props.common_.show_count_ && read_prop(*props.common_.show_count_);
        state.count_options = count_options;
        state.hard_max =
            props.common_.max_length_ ? std::optional{read_prop(*props.common_.max_length_)} : std::nullopt;
        state.count_strategy = props.common_.count_strategy_;
        state.count_formatter = props.common_.count_formatter_;
        state.exceed_formatter = props.common_.exceed_formatter_;
        state.clear_visible.set(state.allow_clear && !initial.empty() && !disabled && !read_only);
        state.password_lifetime = props.password_lifetime_;
        state.on_change = props.common_.on_change_;
        state.on_submit = props.common_.on_submit_;
        if (!state.textarea && !props.common_.on_submit_) {
            state.on_form_submit = form_enter_handler(component);
        }
        state.on_focus = props.common_.on_focus_;
        state.on_blur = props.common_.on_blur_;
        state.purpose = purpose;
        state.capitalization = capitalization;
        state.autocorrect = read_prop(props.common_.autocorrect_);
        state.reference = props.common_.reference_;
        // Install cleanup before subsequent resource acquisition can fail.
        build.on_resource_cleanup(component, [&owner, component] {
            auto& host = *owner.host_;
            if (auto* current = host.components().state<InputState>(component)) {
                std::function<void()> form_cleanup;
                if (const auto reference = current->reference; reference && reference->binding == component) {
                    form_cleanup = std::exchange(reference->form_connection_cleanup, {});
                    reference->form_window = nullptr;
                    reference->form_enter_capable = false;
                    reference->binding.reset();
                    reference->focus = {};
                    reference->form_focus = {};
                    reference->form_geometry = {};
                    reference->blur = {};
                    reference->select = {};
                    reference->reset_form_draft = {};
                }
                std::erase(owner.auto_focus_requests_, component);
                current->transition.reset();
                const auto mounted = current->mounted;
                host.focus().cancel_interaction(mounted.interaction);
                host.pointer().cancel_interaction(mounted.interaction);
                static_cast<void>(host.interactions().remove(mounted.interaction));
                if (owner.sessions_.active().owner == mounted.editor) {
                    static_cast<void>(owner.sessions_.blur());
                }
                owner.edit_services_->unbind_editor(mounted.editor);
                static_cast<void>(owner.editors_.destroy(mounted.editor));
                static_cast<void>(host.surfaces().destroy_content_range(current->selection_surface));
                static_cast<void>(host.surfaces().destroy_content_range(current->overlay_surface));
                for (const auto effect : current->container_effects) {
                    static_cast<void>(host.rounded_effects().remove(effect));
                }
                static_cast<void>(host.scene_composer().remove_fragment(current->container_fragment));
                static_cast<void>(host.scene_composer().remove_fragment(current->text_fragment));
                static_cast<void>(host.text().scene_service().destroy(current->selected_scene));
                static_cast<void>(host.text().scene_service().destroy(current->placeholder_scene));
                static_cast<void>(host.text().scene_service().destroy(current->text_scene));
                static_cast<void>(host.layout().remove_intrinsic_measure(current->viewport));
                static_cast<void>(host.layout().remove_layout(mounted.node));
                std::erase_if(owner.mounted_, [component](const auto& item) { return item.component == component; });
                if (form_cleanup) {
                    form_cleanup();
                }
            }
        });
        if (state.reference) {
            // Reserve before prefix/suffix content can reuse the same reference.
            state.reference->binding = component;
            state.reference->form_window = &host;
            state.reference->form_enter_capable = bool(state.on_form_submit);
            ++state.reference->generation;
        }
        state.mounted.editor = owner.editors_.create(
            initial.bytes(), limits, state.textarea ? input::TextEditMode::MultiLine : input::TextEditMode::SingleLine);
        owner.editors_.require(state.mounted.editor).set_eligibility(disabled, read_only);
        std::optional<input::InteractionId> parent;
        for (auto ancestor = host.components().parent(component); ancestor && !parent;
             ancestor = host.components().parent(*ancestor)) {
            for (const auto interaction : host.interactions().declaration_order()) {
                if (const auto* record = host.interactions().find(interaction);
                    record && record->component == *ancestor) {
                    parent = interaction;
                    break;
                }
            }
        }
        state.mounted.interaction =
            host.interactions().create({component, state.mounted.node, parent, !disabled, true, {}});
        owner.edit_services_->bind_editor(state.mounted.editor, component, state.mounted.interaction);
        input::InteractionHandlers pointer_handlers;
        pointer_handlers.target = [&owner, component](input::PointerDispatchContext& context) {
            if (auto* current = owner.host_->components().state<InputState>(component)) {
                const auto before = current->hovering_pointers;
                if (context.kind() == input::PointerEventKind::enter) {
                    ++current->hovering_pointers;
                } else if (context.kind() == input::PointerEventKind::leave && current->hovering_pointers) {
                    --current->hovering_pointers;
                }
                if ((before == 0) != (current->hovering_pointers == 0)) {
                    owner.invalidate(component, runtime::DirtyFlags::Material);
                }
                owner.dispatch_pointer(component, context);
            }
        };
        host.interactions().set_handlers(state.mounted.interaction, std::move(pointer_handlers));
        input::FocusHandlers handlers;
        handlers.state_changed = [&owner, component](input::FocusPresentation focus) {
            if (auto* current = owner.host_->components().state<InputState>(component)) {
                const bool was_focused = current->focused;
                current->focused = focus.focused;
                current->focus_visible = focus.focus_visible;
                if (!focus.focused) {
                    current->caret_blink.stop();
                    if (current->number) {
                        const auto actions = current->number->actions;
                        const auto up = current->number->spinner_up;
                        const auto down = current->number->spinner_down;
                        cancel_input_number_actions(*owner.host_, actions);
                        cancel_input_number_actions(*owner.host_, up);
                        cancel_input_number_actions(*owner.host_, down);
                    }
                    current->selecting_pointer.reset();
                    owner.host_->pointer().cancel_pointer_interaction(current->mounted.interaction);
                    current->hovering_pointers = 0;
                }
                if (focus.focused) {
                    current->session_properties = input_properties(*current);
                    static_cast<void>(owner.sessions_.focus(current->mounted.editor, *current->session_properties));
                } else if (was_focused) {
                    static_cast<void>(owner.sessions_.blur());
                }
                owner.invalidate(component, runtime::DirtyFlags::Material);
                auto focus_callback = !was_focused && focus.focused ? current->on_focus : std::function<void()>{};
                auto blur_callback = was_focused && !focus.focused ? current->on_blur : std::function<void()>{};
                if (was_focused && !focus.focused && current->number) {
                    const auto config = current->number->config;
                    const auto edit_generation = current->number->edit_generation;
                    const auto change_on_blur = read_prop(config->change_on_blur);
                    current = owner.host_->components().state<InputState>(component);
                    if (!current || !current->number || current->focused ||
                        current->number->edit_generation != edit_generation) {
                        return;
                    }
                    if (change_on_blur) {
                        owner.finish_number(component);
                    } else {
                        // End the format session without committing a disabled changeOnBlur draft.
                        current->number->edited = false;
                        current->number->format_frozen = false;
                        owner.localize_number(component, current->number->locale);
                    }
                    current = owner.host_->components().state<InputState>(component);
                    if (!current) {
                        return;
                    }
                }
                if (was_focused && !focus.focused && current->active && current->on_internal_blur) {
                    auto callback = current->on_internal_blur;
                    auto value = String::from_utf8(owner.editors_.require(current->mounted.editor).value()).value();
                    callback(std::move(value));
                }
                if (focus_callback) {
                    focus_callback();
                }
                if (blur_callback) {
                    blur_callback();
                }
            }
        };
        // Enter submission is routed separately from Button's Space/Enter activation.
        handlers.activation_allowed = [] {
            return false;
        };
        handlers.text_edit = [&owner, component](const input::KeyboardInputEvent& event) {
            return owner.dispatch_keyboard(component, event);
        };
        host.interactions().set_focus_handlers(state.mounted.interaction, std::move(handlers));
        state.container_fragment =
            build.register_scene_fragment(component, runtime::SceneFragmentPlacement::before_children);
        state.container_effects.resize(input_effect_layer_count * (compact ? 4 : 1));
        for (auto& effect : state.container_effects) {
            effect = host.rounded_effects().add({});
        }
        const auto mount_overlay = [&](runtime::ComponentBuildContext& context, runtime::ComponentId overlay_owner) {
            const auto fragment =
                context.register_scene_fragment(overlay_owner, runtime::SceneFragmentPlacement::after_children);
            const std::array<graphics::QuadInstance, 2> empty_overlays{};
            state.overlay_surface = host.surfaces().create_content_range(
                fragment, state.textarea ? std::span<const graphics::QuadInstance>{} : empty_overlays);
        };
        if (!props.reserve_borderless_frame_) {
            mount_overlay(build, component);
        }
        const auto count_text = state.count_text;
        std::optional<InputSuffix> composed_suffix = suffix;
        if (state.number) {
            state.number->custom_prefix = prefix.has_value();
            prefix = InputPrefix{[&owner, component, original = prefix] {
                if (original) {
                    SlotContentAccess::function (*original)();
                }
                auto* current = owner.host_->components().state<InputState>(component);
                if (!current || !current->number) {
                    return;
                }
                current->number->spinner_down = mount_input_number_actions(
                    *owner.host_, current->mounted.interaction,
                    [&owner, component](auto direction) {
                        owner.step_number(component, direction, InputNumberStepSource::Button);
                    },
                    InputNumberControls{.enabled = false}, 1);
            }};
            composed_suffix = InputSuffix{[&owner, component, suffix] {
                auto* current = owner.host_->components().state<InputState>(component);
                if (suffix) {
                    SlotContentAccess::function (*suffix)();
                }
                current->number->actions = mount_input_number_actions(
                    *owner.host_, current->mounted.interaction,
                    [&owner, component](InputNumberStepDirection direction) {
                        owner.step_number(component, direction, InputNumberStepSource::Button);
                    },
                    current->number->config->icons);
                current = owner.host_->components().state<InputState>(component);
                if (!current || !current->number) {
                    return;
                }
                current->number->spinner_up = mount_input_number_actions(
                    *owner.host_, current->mounted.interaction,
                    [&owner, component](auto direction) {
                        owner.step_number(component, direction, InputNumberStepSource::Button);
                    },
                    InputNumberControls{.enabled = false}, 0);
            }};
        }
        if (props.common_.allow_clear_ || props.common_.show_count_) {
            const auto clear_visible = state.clear_visible;
            const bool has_clear = props.common_.allow_clear_.has_value();
            const bool has_count = props.common_.show_count_.has_value();
            composed_suffix =
                InputSuffix{[&owner, component, clear_visible, suffix, count_text, has_clear, has_count,
                             clear_icon = props.common_.clear_icon_, clear_disabled = props.common_.clear_disabled_] {
                    if (has_clear) {
                        mount_input_clear_action(
                            *owner.host_, clear_icon, clear_disabled, [&owner, component] { owner.clear(component); },
                            clear_visible);
                    }
                    if (suffix) {
                        SlotContentAccess::function (*suffix)();
                    }
                    if (!has_count) {
                        return;
                    }
                    auto& build = runtime::require_component_build_context();
                    const auto counter = build.mount_component<InputSlotState>();
                    const auto node = build.root(counter);
                    owner.host_->components().state<InputState>(component)->count_node = node;
                    owner.host_->layout().set_layout(node, layout::BoxLayout{});
                    owner.host_->nodes().require(node).clip_content = true;
                    owner.host_->nodes().require(node).external_layout.width = 0.0F;
                    owner.host_->nodes().require(node).external_layout.height = 0.0F;
                    build.on_resource_cleanup(
                        counter, [host = owner.host_, node] { static_cast<void>(host->layout().remove_layout(node)); });
                    build.mount_slot(counter, Content{[count_text] { Text(TextProps{}.content(count_text)); }});
                }};
        }
        state.layout.prefix = prefix.has_value();
        state.layout.suffix = state.custom_suffix || state.clear_visible.get();
        state.layout.right_to_left = props.mirror_affixes_ && direction == TextDirection::RightToLeft;
        state.layout.fit_affixes = props.fit_affixes_;
        state.reserve_borderless_frame = props.reserve_borderless_frame_;
        state.selection_layout = detail::read_prop(props.selection_layout_);
        state.embedded_value_opacity = detail::read_prop(props.embedded_value_opacity_);
        state.embedded_font_box_caret = detail::read_prop(props.embedded_font_box_caret_);
        build.mount_slot(
            component, Content{[&] {
                auto& slots = runtime::require_component_build_context();
                const auto make_slot = [&] {
                    const auto slot = slots.mount_component<InputSlotState>();
                    const auto node = slots.root(slot);
                    host.layout().set_layout(node, layout::BoxLayout{});
                    slots.on_resource_cleanup(
                        slot, [layout = &host.layout(), node] { static_cast<void>(layout->remove_layout(node)); });
                    return slot;
                };
                const auto prefix_component = make_slot();
                state.applied_prefix = prefix_component;
                if (prefix) {
                    slots.mount_slot_with_semantic_text_style(prefix_component, *prefix,
                                                              Prop<runtime::SemanticForeground>{state.slot_foreground},
                                                              Prop<runtime::SemanticTypography>{state.slot_typography});
                }
                const auto editable = make_slot();
                state.viewport = slots.root(editable);
                const auto selection_fragment =
                    slots.register_scene_fragment(editable, runtime::SceneFragmentPlacement::before_children);
                const std::array<graphics::QuadInstance, 1> empty_selection{};
                state.selection_surface = host.surfaces().create_content_range(
                    selection_fragment, state.textarea ? std::span<const graphics::QuadInstance>{} : empty_selection);
                state.text_fragment =
                    slots.register_scene_fragment(editable, runtime::SceneFragmentPlacement::before_children);
                if (state.reserve_borderless_frame) {
                    host.scene_composer().set_fragment(state.text_fragment, {});
                    mount_overlay(slots, editable);
                }
                host.layout().set_layout(state.viewport, layout::LeafLayout{});
                const auto suffix_component = make_slot();
                state.applied_suffix = suffix_component;
                layout::FlexLayout suffix_layout;
                suffix_layout.align = layout::FlexAlign::center;
                suffix_layout.item_policy = layout::FlexItemPolicy::sequential;
                host.layout().set_layout(slots.root(suffix_component), suffix_layout);
                if (composed_suffix) {
                    slots.mount_slot_with_semantic_text_style(suffix_component, *composed_suffix,
                                                              Prop<runtime::SemanticForeground>{state.slot_foreground},
                                                              Prop<runtime::SemanticTypography>{state.slot_typography});
                }
            }});
        owner.update_theme(component);
        static_cast<void>(host.text().scene_service().set_direction(state.text_scene, direction));
        state.transition = std::make_unique<InputMaterialTransition>(
            host.animations(),
            material_values(state, derive_input_tokens(host.components().theme_scope(component)->snapshot())),
            [&owner, component] { owner.apply_material_transition(component); });
        state.selected_scene = host.text().scene_service().create_view(state.text_scene, state.viewport);
        state.placeholder_scene = host.text().scene_service().create_view(state.text_scene, state.viewport);
        owner.configure_count_transform(component);
        owner.update_text(component);
        host.layout().set_intrinsic_measure(
            state.viewport, 1, [&owner, component](layout::Constraints constraints) -> layout::IntrinsicMeasurement {
                auto* current = owner.host_->components().state<InputState>(component);
                if (!current) {
                    return runtime::Size{};
                }
                auto& scene = owner.host_->text().scene_service();
                const auto width = current->textarea && current->textarea->wrap
                                       ? constraints.max_width
                                       : std::numeric_limits<float>::infinity();
                if (!scene.synchronize_measurement(current->text_scene, width)) {
                    throw std::runtime_error("Input intrinsic text measurement failed");
                }
                const auto& measurement = scene.text_state(current->text_scene).measurement();
                return {{measurement.width, measurement.height}, measurement.first_baseline};
            });
        auto& scope = build.scope(component);
        runtime::connect_layout_style(scope, props.common_.layout_, state.mounted.node, host.nodes(), host.dirty());
        const auto connect = [&]<typename T, typename Apply>(const Prop<T>& prop, Apply apply) {
            static_cast<void>(connect_prop(scope, prop, [&owner, component, apply](T value) {
                if (auto* current = owner.host_->components().state<InputState>(component)) {
                    apply(owner, *current, std::move(value));
                }
            }));
        };
        connect(props.embedded_value_opacity_, [](auto& owner, auto& current, std::optional<float> opacity) {
            if (current.embedded_value_opacity != opacity) {
                current.embedded_value_opacity = opacity;
                owner.invalidate(current.mounted.component, runtime::DirtyFlags::Material);
            }
        });
        connect(props.embedded_font_box_caret_, [](auto& owner, auto& current, bool enabled) {
            if (current.embedded_font_box_caret != enabled) {
                current.embedded_font_box_caret = enabled;
                owner.invalidate(current.mounted.component, runtime::DirtyFlags::Material);
            }
        });
        connect(props.selection_layout_, [](auto& owner, auto& current, detail::InputSelectionLayout layout) {
            if (current.selection_layout != layout) {
                current.selection_layout = layout;
                owner.update_theme(current.mounted.component);
            }
        });
        connect(props.common_.direction_, [mirror_affixes = props.mirror_affixes_](auto& owner, auto& current,
                                                                                   TextDirection value) {
            if (!text::valid_text_direction(value)) {
                throw std::invalid_argument("Invalid Input text direction");
            }
            if (current.direction == value) {
                return;
            }
            auto& scene = owner.host_->text().scene_service();
            static_cast<void>(scene.set_direction(current.text_scene, value));
            current.direction = value;
            current.affinity = text::TextCaretAffinity::Downstream;
            const auto right_to_left = mirror_affixes && value == TextDirection::RightToLeft;
            if (!current.textarea && current.layout.right_to_left != right_to_left) {
                current.layout.right_to_left = right_to_left;
                owner.configure_layout(current.mounted.component);
            }
            if (current.textarea) {
                current.textarea->preferred_x.reset();
                current.textarea->reveal_caret = true;
            }
            const auto revisions = scene.revisions(current.text_scene);
            owner.host_->layout().set_intrinsic_revision(current.viewport, revisions.content + revisions.layout);
            owner.invalidate(current.mounted.component, text_dirty);
        });
        if (props.textarea_) {
            connect(props.textarea_->rows, [](auto& owner, auto& current, std::size_t rows) {
                if (rows == 0) {
                    throw std::invalid_argument("TextArea rows must be positive");
                }
                current.textarea->rows = rows;
                owner.invalidate(current.mounted.component, text_dirty);
            });
            connect(props.textarea_->auto_size, [](auto& owner, auto& current, TextAreaAutoSize value) {
                if (value.min_rows == 0 || (value.max_rows && *value.max_rows < value.min_rows)) {
                    throw std::invalid_argument("Invalid TextArea autoSize bounds");
                }
                current.textarea->auto_size = value;
                current.textarea->resized_height.reset();
                current.textarea->resized_width.reset();
                if (value.enabled) {
                    owner.host_->pointer().cancel_pointer_interaction(current.mounted.interaction);
                    current.textarea->resizing_pointer.reset();
                }
                owner.invalidate(current.mounted.component, text_dirty);
            });
            connect(props.textarea_->wrap, [](auto& owner, auto& current, bool value) {
                current.textarea->wrap = value;
                owner.invalidate(current.mounted.component, text_dirty);
            });
            connect(props.textarea_->resize, [](auto& owner, auto& current, TextAreaResize value) {
                if (value < TextAreaResize::None || value > TextAreaResize::Both) {
                    throw std::invalid_argument("Invalid TextArea resize direction");
                }
                current.textarea->resize = value;
                owner.host_->pointer().cancel_pointer_interaction(current.mounted.interaction);
                current.textarea->resizing_pointer.reset();
                owner.invalidate(current.mounted.component,
                                 runtime::DirtyFlags::Geometry | runtime::DirtyFlags::HitTest);
            });
        }
        if (props.common_.value_) {
            connect(*props.common_.value_, [](auto& owner, auto& current, String value) {
                const auto result = owner.editors_.require(current.mounted.editor).reconcile(value.bytes());
                check(result.edit);
                if (result.edit.value_changed) {
                    owner.update_text(current.mounted.component);
                }
            });
        }
        if (props.password_visible_) {
            connect(*props.password_visible_, [](auto& owner, auto& current, bool value) {
                if (current.visible == value) {
                    return;
                }
                current.visible = value;
                owner.update_text(current.mounted.component);
            });
        }
        connect(props.common_.placeholder_, [](auto& owner, auto& current, String value) {
            if (current.placeholder == value) {
                return;
            }
            current.placeholder = std::move(value);
            if (owner.editors_.require(current.mounted.editor).value().empty()) {
                owner.update_text(current.mounted.component);
            }
        });
        if (!compact || props.common_.explicit_size_) {
            connect(props.common_.size_, [](auto& owner, auto& current, ControlSize value) {
                validate(value);
                if (current.size == value) {
                    return;
                }
                current.size = value;
                owner.update_theme(current.mounted.component);
            });
        }
        connect(props.common_.status_, [](auto& owner, auto& current, InputStatus value) {
            validate(value);
            if (current.status == value) {
                return;
            }
            current.status = value;
            owner.invalidate(current.mounted.component, runtime::DirtyFlags::Material);
        });
        connect(props.common_.variant_, [](auto& owner, auto& current, InputVariant value) {
            validate(value);
            if (current.variant != value) {
                current.variant = value;
                owner.update_theme(current.mounted.component);
                if (const auto compact = current.compact_context.lock()) {
                    compact->refresh();
                }
            }
        });
        const auto eligibility = [](auto& owner, auto& current) {
            const auto component = current.mounted.component;
            if (current.disabled || current.read_only) {
                current.caret_blink.stop();
            }
            if (current.disabled && current.focused) {
                current.selecting_pointer.reset();
                current.hovering_pointers = 0;
                static_cast<void>(owner.sessions_.blur());
            }
            auto* live = owner.host_->components().template state<InputState>(component);
            if (!live) {
                return;
            }
            owner.editors_.require(live->mounted.editor)
                .set_eligibility(live->disabled || !live->active, live->read_only);
            owner.host_->interactions().set_eligible(live->mounted.interaction, live->active && !live->disabled);
            if (live->disabled) {
                owner.host_->pointer().cancel_interaction(live->mounted.interaction);
            }
            if (!owner.host_->components().contains(component)) {
                return;
            }
            owner.host_->focus().synchronize();
            if (!owner.host_->components().contains(component)) {
                return;
            }
            owner.update_clear_visibility(component);
            owner.refresh_number(component);
            owner.invalidate(component, runtime::DirtyFlags::Material | runtime::DirtyFlags::HitTest);
        };
        connect(props.common_.disabled_, [eligibility](auto& owner, auto& current, bool value) {
            if (current.disabled == value) {
                return;
            }
            current.disabled = value;
            eligibility(owner, current);
        });
        connect(props.common_.read_only_, [eligibility](auto& owner, auto& current, bool value) {
            if (current.read_only == value) {
                return;
            }
            current.read_only = value;
            eligibility(owner, current);
        });
        connect(props.common_.purpose_, [](auto& owner, auto& current, InputPurpose value) {
            validate(value);
            if (current.purpose != value) {
                current.purpose = value;
                owner.update_text(current.mounted.component, false);
            }
        });
        connect(props.common_.capitalization_, [](auto& owner, auto& current, InputCapitalization value) {
            validate(value);
            if (current.capitalization != value) {
                current.capitalization = value;
                owner.update_text(current.mounted.component, false);
            }
        });
        connect(props.common_.autocorrect_, [](auto& owner, auto& current, bool value) {
            if (current.autocorrect != value) {
                current.autocorrect = value;
                owner.update_text(current.mounted.component, false);
            }
        });
        if (props.common_.allow_clear_) {
            connect(*props.common_.allow_clear_, [](auto& owner, auto& current, bool value) {
                if (current.allow_clear == value) {
                    return;
                }
                current.allow_clear = value;
                owner.update_clear_visibility(current.mounted.component);
            });
        }
        connect(props.common_.clear_disabled_,
                [](auto&, auto& current, bool value) { current.clear_disabled = value; });
        if (props.suffix_presence_) {
            connect(*props.suffix_presence_, [](auto& owner, auto& current, bool value) {
                if (current.custom_suffix != value) {
                    current.custom_suffix = value;
                    owner.update_suffix_layout(current.mounted.component);
                }
            });
        }
        if (props.common_.max_length_) {
            connect(*props.common_.max_length_, [](auto& owner, auto& current, std::size_t value) {
                auto& editor = owner.editors_.require(current.mounted.editor);
                if (editor.limits().max_scalars == value) {
                    return;
                }
                auto limits = editor.limits();
                limits.max_scalars = value;
                current.hard_max = value;
                ++current.count_generation;
                current.count_revision.reset();
                const auto result = editor.set_limits(limits);
                check(result);
                owner.configure_count_transform(current.mounted.component);
                owner.update_text(current.mounted.component);
            });
        }
        if (props.common_.show_count_) {
            connect(*props.common_.show_count_, [](auto& owner, auto& current, bool value) {
                if (current.show_count != value) {
                    current.show_count = value;
                    ++current.count_generation;
                    current.count_revision.reset();
                    owner.update_text(current.mounted.component, false);
                }
            });
        }
        connect(props.common_.count_, [](auto& owner, auto& current, InputCountOptions value) {
            validate(value);
            if (current.count_options != value) {
                current.count_options = value;
                ++current.count_generation;
                current.count_revision.reset();
                owner.configure_count_transform(current.mounted.component);
                owner.update_text(current.mounted.component, false);
            }
        });
        const auto theme = build.theme_scope();
        if (state.number) {
            const auto config = state.number->config;
            connect(config->options, [](auto& owner, auto& current, NumberOptions value) {
                current.number->model.configure(value);
                ++current.number->revision;
                owner.refresh_number(current.mounted.component);
            });
            connect(config->controls, [](auto& owner, auto& current, bool value) {
                current.number->controls = value;
                owner.refresh_number(current.mounted.component);
            });
            connect(config->mode, [](auto& owner, auto& current, InputNumberMode value) {
                if (value != InputNumberMode::Input && value != InputNumberMode::Spinner) {
                    throw std::invalid_argument("Invalid InputNumber mode");
                }
                current.number->mode = value;
                owner.refresh_number(current.mounted.component);
            });
            connect(config->locale, [](auto& owner, auto& current, StatisticLocale value) {
                owner.localize_number(current.mounted.component, std::move(value));
            });
            connect(config->keyboard, [](auto&, auto& current, bool value) { current.number->keyboard = value; });
            if (config->value) {
                connect(*config->value, [](auto& owner, auto& current, NumberValue value) {
                    const auto component = current.mounted.component;
                    auto& number = *current.number;
                    number.model.reconcile(value);
                    const auto revision = ++number.revision;
                    const bool echo = current.focused && number.edited && number.emitted && *number.emitted == value;
                    if (!echo) {
                        number.format_frozen = false;
                        number.edit_locale = number.locale;
                        const auto formatted = format_number(number, false, {});
                        auto* live = owner.host_->components().template state<InputState>(component);
                        if (!live || !live->number || live->number->revision != revision) {
                            return;
                        }
                        check(owner.editors_.require(live->mounted.editor).reconcile(formatted.bytes()).edit);
                        live->number->edited = false;
                        live->number->emitted.reset();
                        owner.update_text(component);
                    }
                    owner.refresh_number(component);
                });
            }
        }
        state.theme_subscription =
            theme->capture([&owner, component](theme_runtime::DirtyPhase) { owner.update_theme(component); },
                           [theme, numeric = bool(state.number)] {
                               if (numeric) {
                                   static_cast<void>(theme->input_number_colors());
                                   static_cast<void>(theme->input_number_metrics());
                               }
                               static_cast<void>(theme->text_font_family());
                               static_cast<void>(theme->text_font_weight());
                               static_cast<void>(theme->input_layout_metrics());
                               static_cast<void>(theme->input_typography());
                               static_cast<void>(theme->input_border_radius());
                               static_cast<void>(theme->input_colors());
                               static_cast<void>(theme->input_shadows());
                               static_cast<void>(theme->motion_unit());
                               static_cast<void>(theme->motion_base());
                               static_cast<void>(theme->motion_enabled());
                           });
        owner.mounted_.push_back(state.mounted);
        if (state.otp) {
            static_cast<void>(
                connect_prop(build.scope(component), state.otp->mask, [&owner, component](const OTPMask& mask) {
                    validate_otp_mask(mask);
                    if (auto* current = owner.host_->components().state<InputState>(component)) {
                        current->password = mask.enabled;
                        current->visible = !mask.enabled;
                        current->mask_glyph = mask.glyph;
                        owner.update_text(component);
                    }
                }));
        }
        if (state.reference) {
            state.reference->binding = component;
            state.reference->focus = [&owner, component](InputFocusOptions options) {
                return owner.focus(component, options);
            };
            state.reference->form_focus = [&owner, component](const FormFocusContext& context) {
                return context.visible(*owner.host_, component) && owner.focus(component, {});
            };
            state.reference->form_geometry = [&owner, component](const FormFocusContext& context) {
                auto geometry = context.geometry(*owner.host_, component);
                const auto* state = owner.host_->components().state<InputState>(component);
                if (geometry) {
                    const auto* record = state ? owner.host_->interactions().find(state->mounted.interaction) : nullptr;
                    geometry->eligible &=
                        state && state->active && !state->disabled && !state->read_only && record && record->eligible;
                }
                return geometry;
            };
            state.reference->blur = [&owner, component] {
                return owner.blur(component);
            };
            state.reference->select = [&owner, component](std::size_t anchor, std::size_t caret) {
                return owner.select(component, anchor, caret);
            };
            state.reference->reset_form_draft = [&owner, component] {
                return owner.reset_form_draft(component);
            };
        }
        if (props.common_.auto_focus_) {
            owner.auto_focus_requests_.push_back(component);
        }
        if (compact) {
            compact->attach(
                component,
                [&owner, component, explicit_size = props.common_.explicit_size_](const CompactMetadata& value) {
                    if (auto* current = owner.host_->components().state<InputState>(component);
                        current && current->compact != value) {
                        current->compact = value;
                        if (!explicit_size && current->size != value.size) {
                            current->size = value.size;
                            owner.update_theme(component);
                        }
                        owner.invalidate(component, runtime::DirtyFlags::Geometry);
                    }
                },
                [&owner, component] {
                    const auto& current = *owner.host_->components().state<InputState>(component);
                    const auto& theme = owner.host_->components().theme_scope(component)->snapshot();
                    const auto bounds = translated_bounds(owner.host_->nodes(), current.mounted.node);
                    const auto& tokens = derive_input_tokens(theme);
                    return CompactBorder{
                        .shape = {bounds, std::clamp(tokens.size(current.size).border_radius, 0.0F,
                                                     0.5F * std::min(bounds.width, bounds.height))},
                        .corners = current.compact->corners,
                        .color = current.transition->value().colors[1],
                        .width = current.variant == InputVariant::Outlined || current.variant == InputVariant::Filled
                                     ? current.layout.border_width
                                     : 0.0F,
                        .priority = current.disabled            ? 0
                                    : current.hovering_pointers ? 4
                                    : current.focused           ? 3
                                                                : 2,
                        .clip = current.container_clip ? std::optional{graphics::EffectClip{1, *current.container_clip}}
                                                       : std::nullopt};
                },
                &host.surfaces());
        }
        owner.invalidate(component, text_dirty | runtime::DirtyFlags::HitTest);
        state.count_ready = true;
    }
};

struct InputNumberPropsAccess final {
    static void mount(InputNumberProps props, std::optional<InputPrefix> prefix, std::optional<InputSuffix> suffix) {
        if ((props.value_ || props.string_value_) && (props.default_value_ || props.string_default_)) {
            throw std::invalid_argument("InputNumber value and defaultValue are mutually exclusive");
        }
        if ((props.string_mode_ && (props.on_change_ || props.on_step_ || props.on_submit_)) ||
            (!props.string_mode_ && (props.string_change_ || props.string_submit_ || props.string_step_callback_))) {
            throw std::invalid_argument("InputNumber callback value type must match stringMode");
        }
        if ((props.string_mode_ && (props.value_ || props.default_value_)) ||
            (!props.string_mode_ && (props.string_value_ || props.string_default_ || props.string_min_ ||
                                     props.string_max_ || props.string_step_))) {
            throw std::invalid_argument("InputNumber exact and double props cannot be mixed");
        }
        auto config = std::make_shared<InputNumberConfig>();
        if (props.string_value_) {
            config->value = bind([p = *props.string_value_] { return NumberValue{read_prop(p)}; });
        } else if (props.value_) {
            config->value = bind([p = *props.value_] { return NumberValue{read_prop(p)}; });
        }
        config->initial = config->value        ? read_prop(*config->value)
                          : props.string_mode_ ? NumberValue{props.string_default_.value_or(InputNumberStringValue{})}
                                               : NumberValue{props.default_value_.value_or(InputNumberValue{})};
        config->options = bind([min = props.min_, max = props.max_, step = props.step_, precision = props.precision_,
                                lo = props.string_min_, hi = props.string_max_, increment = props.string_step_,
                                exact = props.string_mode_, emin = props.explicit_min_, emax = props.explicit_max_,
                                estep = props.explicit_step_] {
            NumberOptions o;
            o.numeric = {read_prop(min), read_prop(max), read_prop(step), read_prop(precision)};
            o.exact = exact;
            if (lo) {
                o.min = read_prop(*lo);
            } else if (exact && emin) {
                o.min = Decimal{InputNumberModel::format(o.numeric.min)};
            }
            if (hi) {
                o.max = read_prop(*hi);
            } else if (exact && emax) {
                o.max = Decimal{InputNumberModel::format(o.numeric.max)};
            }
            if (increment) {
                o.step = read_prop(*increment);
            } else if (exact && estep) {
                o.step = Decimal{InputNumberModel::format(o.numeric.step)};
            }
            return o;
        });
        config->mode = props.mode_;
        config->separator = props.separator_;
        config->locale =
            bind([scope = runtime::require_component_build_context().config_scope(), separator = props.separator_] {
                auto locale = scope->snapshot().format_locale.pack.data().statistic;
                if (separator) {
                    auto value = read_prop(*separator);
                    if (value.empty() || value.bytes().size() > 8 ||
                        value.bytes().find_first_of("0123456789+-eE") != std::string_view::npos) {
                        throw std::invalid_argument("Invalid decimal separator");
                    }
                    locale.decimal_separator = std::move(value);
                }
                return locale;
            });
        config->icons = std::move(props.icons_);
        config->formatter = std::move(props.formatter_);
        config->parser = std::move(props.parser_);
        config->on_input = std::move(props.on_input_);
        config->wheel = props.wheel_;
        config->change_on_blur = props.change_on_blur_;
        config->string_change = std::move(props.string_change_);
        config->string_submit = std::move(props.string_submit_);
        config->string_step = std::move(props.string_step_callback_);
        config->controls = props.controls_;
        config->keyboard = props.keyboard_;
        config->on_change = std::move(props.on_change_);
        config->on_step = std::move(props.on_step_);
        config->on_submit = std::move(props.on_submit_);
        auto input = std::move(props.input_);
        input.purpose(InputPurpose::Number).autocorrect(false);
        input.number_ = config;
        input.suffix_presence_ = bind([controls = config->controls, disabled = input.common_.disabled_,
                                       read_only = input.common_.read_only_, custom = suffix.has_value()] {
            return custom || (read_prop(controls) && !read_prop(disabled) && !read_prop(read_only));
        });
        Input(std::move(input), std::move(prefix), std::move(suffix));
    }
};

struct TextAreaPropsAccess final {
    static void mount(TextAreaProps props) {
        InputProps input;
        input.common_ = std::move(props.common_);
        input.textarea_ = std::make_shared<TextAreaPropsData>(std::move(props.textarea_));
        Input(std::move(input));
    }
};

struct PasswordPropsAccess final {
    struct VisibilityBridge {
        explicit VisibilityBridge(bool initial) : visible(initial) {}

        Signal<bool> visible;
        Scope scope;
    };

    static void mount(PasswordProps props, std::optional<InputPrefix> prefix,
                      std::optional<InputSuffix> custom_suffix) {
        if (!active_input_host) {
            throw std::logic_error("Password requires an active InputComponentHost");
        }
        if (props.common_.value_ && props.common_.default_value_) {
            throw std::invalid_argument("Password value and defaultValue are mutually exclusive");
        }
        if (props.visible_ && props.default_visible_) {
            throw std::invalid_argument("Password visible and defaultVisible are mutually exclusive");
        }
        validate(read_prop(props.common_.size_));
        validate(read_prop(props.common_.status_));
        const auto action = read_prop(props.action_);
        if (action < PasswordAction::Click || action > PasswordAction::Hover) {
            throw std::invalid_argument("Invalid Password action");
        }
        const bool controlled = props.visible_.has_value();
        auto bridge = std::make_shared<VisibilityBridge>(controlled ? read_prop(*props.visible_)
                                                                    : props.default_visible_.value_or(false));
        if (controlled) {
            const std::weak_ptr<VisibilityBridge> weak = bridge;
            static_cast<void>(connect_prop(bridge->scope, *props.visible_, [weak](bool value) {
                if (const auto current = weak.lock()) {
                    current->visible.set(value);
                }
            }));
        }
        InputProps input;
        input.common_ = std::move(props.common_);
        input.password_visible_ = bridge->visible;
        input.password_lifetime_ = bridge;
        std::optional<InputSuffix> suffix = custom_suffix;
        const auto* fixed_toggle = PropAccess::static_value(props.visibility_toggle_);
        if (!fixed_toggle || *fixed_toggle) {
            input.suffix_presence_ = bind([toggle = props.visibility_toggle_, has_suffix = custom_suffix.has_value()] {
                return read_prop(toggle) || has_suffix;
            });
            suffix = InputSuffix{[bridge, controlled, disabled = input.common_.disabled_,
                                  callback = std::move(props.on_visible_change_), custom_suffix,
                                  toggle = props.visibility_toggle_, focusable = props.toggle_focusable_,
                                  action = props.action_, renderer = props.icon_render_] {
                mount_input_affix_action(
                    *active_input_host->host_, bind([bridge, renderer] {
                        const auto visible = bridge->visible.get();
                        return renderer ? renderer(visible)
                                        : IconSource{visible ? IconName::EyeOutlined : IconName::EyeInvisibleOutlined};
                    }),
                    disabled,
                    [disabled, bridge, controlled, callback] {
                        if (read_prop(disabled)) {
                            return;
                        }
                        const bool next = !bridge->visible.get();
                        if (!controlled) {
                            bridge->visible.set(next);
                        }
                        if (callback) {
                            callback(next);
                        }
                    },
                    toggle, focusable, focusable, bind([action] {
                        const auto value = read_prop(action);
                        if (value < PasswordAction::Click || value > PasswordAction::Hover) {
                            throw std::invalid_argument("Invalid Password action");
                        }
                        return value == PasswordAction::Hover;
                    }));
                if (custom_suffix) {
                    SlotContentAccess::function (*custom_suffix)();
                }
            }};
        }
        Input(std::move(input), std::move(prefix), std::move(suffix));
    }
};

InputComponentHost::InputComponentHost(WindowComponentServices& host, input::TextInputPlatform& platform,
                                       input::TextClipboard& clipboard)
    : host_(&host), edit_services_(&host.bind_text_edit(platform, clipboard)), editors_(edit_services_->editors()),
      sessions_(edit_services_->sessions()), clipboard_(edit_services_->clipboard()) {
    host_->attach_input_host(*this);
    host_->set_input_runtime(this);
}

InputComponentHost::~InputComponentHost() {
    dispose();
    host_->set_input_runtime(nullptr);
    host_->detach_input_host(*this);
}

void InputComponentHost::mount(const Content& content) {
    host_->mount(content);
}

void* InputComponentHost::begin_mount() noexcept {
    return std::exchange(active_input_host, this);
}

void InputComponentHost::end_mount(void* previous) noexcept {
    active_input_host = static_cast<InputComponentHost*>(previous);
}

void InputComponentHost::on_destroy() noexcept {
    std::erase_if(mounted_, [this](const auto& mounted) { return !host_->components().contains(mounted.component); });
}

void InputComponentHost::on_dispose() noexcept {
    mounted_.clear();
    auto_focus_requests_.clear();
}

bool InputComponentHost::focus(runtime::ComponentId component, InputFocusOptions options) {
    if (options.cursor < InputFocusCursor::Keep || options.cursor > InputFocusCursor::All) {
        throw std::invalid_argument("Invalid Input focus cursor");
    }
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->active || state->disabled || !host_->interactions().component_active(component) ||
        !host_->focus().state().window_active) {
        return false;
    }
    const auto interaction = state->mounted.interaction;
    if (options.cursor != InputFocusCursor::Keep) {
        state->affinity = text::TextCaretAffinity::Downstream;
        if (state->textarea) {
            state->textarea->preferred_x.reset();
            state->textarea->reveal_caret = true;
        }
        auto& editor = editors_.require(state->mounted.editor);
        if (editor.composition().active) {
            static_cast<void>(sessions_.cancel_composition());
        }
        const auto result = options.cursor == InputFocusCursor::All     ? editor.select_all()
                            : options.cursor == InputFocusCursor::Start ? editor.place(0)
                                                                        : editor.place(editor.value().size());
        if (!result) {
            return false;
        }
        update_text(component, false);
    }
    // Safe from onFocus/onBlur handlers: the manager flushes generation-checked
    // transfers after the enclosing focus transaction.
    host_->focus().defer_focus(interaction, input::FocusModality::keyboard);
    return host_->components().contains(component);
}

bool InputComponentHost::blur(runtime::ComponentId component) {
    const auto* state = host_->components().state<InputState>(component);
    if (!state || host_->focus().state().focused != state->mounted.interaction) {
        return false;
    }
    host_->focus().defer_focus({}, input::FocusModality::keyboard);
    return true;
}

bool InputComponentHost::select(runtime::ComponentId component, std::size_t anchor, std::size_t caret) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->active || state->disabled || !host_->interactions().component_active(component)) {
        return false;
    }
    auto& editor = editors_.require(state->mounted.editor);
    if (!editor.boundaries().is_boundary(anchor) || !editor.boundaries().is_boundary(caret)) {
        return false;
    }
    state->affinity = text::TextCaretAffinity::Downstream;
    if (state->textarea) {
        state->textarea->preferred_x.reset();
        state->textarea->reveal_caret = true;
    }
    if (editor.composition().active) {
        static_cast<void>(sessions_.cancel_composition());
    }
    const auto result = editor.select({anchor, caret});
    if (result) {
        update_text(component, false);
    }
    return static_cast<bool>(result);
}

void InputComponentHost::dispose() noexcept {
    while (!mounted_.empty()) {
        const auto id = mounted_.back().component;
        if (!host_->destroy(id)) {
            mounted_.pop_back();
        }
    }
}

void InputComponentHost::set_window_active(bool active) {
    if (!active) {
        for (const auto& mounted : mounted_) {
            if (auto* state = host_->components().state<InputState>(mounted.component)) {
                state->caret_blink.stop();
            }
        }
    }
    static_cast<void>(sessions_.set_window_active(active));
    host_->set_window_active(active);
}

void InputComponentHost::set_display_scale(float scale) {
    if (!std::isfinite(scale) || scale <= 0) {
        throw std::invalid_argument("Input display scale must be positive and finite");
    }
    if (display_scale_ == scale) {
        return;
    }
    display_scale_ = scale;
    for (const auto& mounted : mounted_) {
        if (auto* state = host_->components().state<InputState>(mounted.component)) {
            // The window owner updates its font resolver before this call.
            host_->text().scene_service().set_font_chain(state->text_scene,
                                                         host_->text().resolve_fonts(state->typography));
            invalidate(mounted.component, runtime::DirtyFlags::Geometry);
        }
    }
}

bool InputComponentHost::synchronize_input_area(double scale, int width, int height) {
    if (!std::isfinite(scale) || scale <= 0 || width <= 0 || height <= 0) {
        throw std::invalid_argument("Input window coordinate transform must be positive and finite");
    }
    const auto session = sessions_.active();
    if (!session.valid()) {
        return true;
    }
    for (const auto& mounted : mounted_) {
        if (mounted.editor == session.owner) {
            const auto geometry = layout_snapshot(mounted.component);
            auto bounds = geometry.viewport;
            if (const auto* state = host_->components().state<InputState>(mounted.component);
                state && state->textarea) {
                bounds.height = std::min(bounds.height, state->typography.line_height);
                bounds.y = std::clamp(geometry.caret.y, geometry.viewport.y,
                                      geometry.viewport.y + geometry.viewport.height - bounds.height);
            }
            const auto clip = geometry.clip;
            return sessions_.set_input_area({{bounds.x, bounds.y, bounds.width, bounds.height},
                                             {clip.x, clip.y, clip.width, clip.height},
                                             0,
                                             0,
                                             geometry.caret_x,
                                             scale,
                                             width,
                                             height});
        }
    }
    return false;
}

void InputComponentHost::invalidate(runtime::ComponentId component, runtime::DirtyFlags flags) {
    if (auto* current = host_->components().state<InputState>(component)) {
        host_->dirty().invalidate(current->mounted.node, flags);
        if (runtime::has_any(flags, runtime::DirtyFlags::Material)) {
            update_caret(component);
            const auto& theme = host_->components().theme_scope(component)->snapshot();
            const auto values = material_values(*current, derive_input_tokens(theme));
            if (current->transition) {
                const auto spec =
                    animation::resolve_motion_policy(theme, host_->motion_preference())
                        .transition(animation::MotionDurationToken::mid, animation::MotionEasingToken::ease_in_out);
                current->transition->retarget(values, spec, host_->animation_time());
            }
            const auto color = current->transition ? current->transition->value().colors[3] : values.colors[3];
            current->slot_foreground.set({color.red(), color.green(), color.blue(), color.alpha()});
        }
    }
}

void InputComponentHost::apply_material_transition(runtime::ComponentId component) {
    if (auto* state = host_->components().state<InputState>(component); state && state->transition) {
        host_->dirty().invalidate(state->mounted.node, runtime::DirtyFlags::Material | runtime::DirtyFlags::Animation);
        const auto color = state->transition->value().colors[3];
        state->slot_foreground.set({color.red(), color.green(), color.blue(), color.alpha()});
    }
}

void InputComponentHost::synchronize_auxiliary_motion() {
    for (const auto& mounted : mounted_) {
        invalidate(mounted.component, runtime::DirtyFlags::Material);
    }
}

void InputComponentHost::update_caret(runtime::ComponentId component, bool reset) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    const bool eligible =
        state->focused && !state->disabled && !state->read_only && host_->focus().state().window_active;
    const auto policy = animation::resolve_motion_policy(host_->components().theme_scope(component)->snapshot(),
                                                         host_->motion_preference());
    if (state->caret_blink.configure(eligible, policy.enabled() && !policy.reduced(), host_->animation_time(), reset)) {
        host_->dirty().invalidate(state->mounted.node, runtime::DirtyFlags::Geometry);
    }
}

std::size_t InputComponentHost::tick_auxiliary(animation::AnimationTime now) {
    std::size_t changed{};
    const auto mounted_copy = mounted_;
    for (const auto& mounted : mounted_copy) {
        if (!host_->interactions().component_active(mounted.component)) {
            continue;
        }
        if (auto* state = host_->components().state<InputState>(mounted.component); state && state->number) {
            const auto actions = state->number->actions;
            changed += tick_input_number_actions(*host_, actions, now);
            if (auto* live = host_->components().state<InputState>(mounted.component); live && live->number) {
                const auto up = live->number->spinner_up;
                const auto down = live->number->spinner_down;
                changed += tick_input_number_actions(*host_, up, now);
                changed += tick_input_number_actions(*host_, down, now);
            }
        }
        if (auto* state = host_->components().state<InputState>(mounted.component);
            state && state->caret_blink.tick(now)) {
            host_->dirty().invalidate_in_frame(mounted.node, runtime::DirtyFlags::Material);
            ++changed;
        }
    }
    return changed;
}

void InputComponentHost::dispatch_pointer(runtime::ComponentId component, input::PointerDispatchContext& context) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    if (state->textarea && dispatch_text_area_resize(component, context)) {
        return;
    }
    const auto& event = context.event();
    const auto kind = context.kind();
    const bool owned = state->selecting_pointer == event.pointer;
    if (kind == input::PointerEventKind::cancel) {
        if (owned) {
            state->selecting_pointer.reset();
            static_cast<void>(context.release_pointer_capture());
        }
        return;
    }
    const bool down = kind == input::PointerEventKind::down && event.button == input::PointerButton::primary;
    const bool up = kind == input::PointerEventKind::up && event.button == input::PointerButton::primary;
    if (!down && !(owned && (kind == input::PointerEventKind::move || up))) {
        return;
    }
    if (state->disabled || !state->focused || (down && state->selecting_pointer && !owned)) {
        return;
    }
    if (state->otp) {
        auto callback = state->otp->clicked;
        if (down && callback) {
            callback();
        }
        return;
    }
    const auto viewport = state->geometry.viewport;
    const auto clip = state->geometry.clip;
    // Affixes/padding may focus the Input, but are not editable text hit areas.
    if (down && (event.x < clip.x || event.x > clip.x + clip.width || event.y < clip.y ||
                 event.y > clip.y + clip.height || clip.width <= 0 || clip.height <= 0)) {
        return;
    }
    update_text(component, false);
    auto& scene = host_->text().scene_service();
    if (!synchronize_input_carets(scene, *state)) {
        throw std::runtime_error("Input pointer caret mapping failed");
    }
    const auto x = event.x - viewport.x + state->geometry.scroll_offset;
    const auto stop = state->textarea
                          ? state->carets.nearest(x, event.y - viewport.y + state->textarea->vertical_scroll,
                                                  state->carets.revision())
                          : state->carets.nearest(x, state->carets.revision());
    if (!stop) {
        return;
    }
    state->affinity = stop->affinity;
    if (state->textarea) {
        state->textarea->preferred_x.reset();
        state->textarea->reveal_caret = true;
    }
    const auto byte = state->display.display_to_committed(stop->byte);
    auto& editor = editors_.require(state->mounted.editor);
    if (down) {
        if (editor.composition().active) {
            static_cast<void>(sessions_.cancel_composition());
        }
        check(event.click_count == 2 ? editor.select_word(byte) : editor.place(byte));
        if (context.capture_pointer()) {
            state->selecting_pointer = event.pointer;
        }
        state->last_selection_position = {event.x, event.y};
        update_caret(component, true);
    } else {
        // A release at the last position preserves a double-click word selection.
        if (state->last_selection_position != runtime::Point{event.x, event.y}) {
            check(editor.place(byte, true));
        }
        state->last_selection_position = {event.x, event.y};
        if (up) {
            state->selecting_pointer.reset();
            static_cast<void>(context.release_pointer_capture());
        }
    }
    update_text(component, false);
}

bool InputComponentHost::dispatch_text_area_resize(runtime::ComponentId component,
                                                   input::PointerDispatchContext& context) {
    auto& state = *host_->components().state<InputState>(component);
    auto& area = *state.textarea;
    const auto& event = context.event();
    const auto kind = context.kind();
    const bool owned = area.resizing_pointer == event.pointer;
    if (kind == input::PointerEventKind::cancel && owned) {
        area.resizing_pointer.reset();
        static_cast<void>(context.release_pointer_capture());
        return true;
    }
    const bool primary_up = kind == input::PointerEventKind::up && event.button == input::PointerButton::primary;
    if (owned && (kind == input::PointerEventKind::move || primary_up)) {
        if (!state.disabled && !area.auto_size.enabled && area.resize != TextAreaResize::None) {
            if (area.resize == TextAreaResize::Horizontal || area.resize == TextAreaResize::Both) {
                area.resized_width =
                    std::max(state.layout.control_height, area.resize_initial.width + event.x - area.resize_start.x);
            }
            if (area.resize == TextAreaResize::Vertical || area.resize == TextAreaResize::Both) {
                area.resized_height =
                    std::max(state.layout.control_height, area.resize_initial.height + event.y - area.resize_start.y);
            }
            invalidate(component, text_dirty | runtime::DirtyFlags::HitTest);
        }
        if (primary_up) {
            area.resizing_pointer.reset();
            static_cast<void>(context.release_pointer_capture());
        }
        return true;
    }
    if (area.resizing_pointer) {
        return true;
    }
    if (kind != input::PointerEventKind::down || event.button != input::PointerButton::primary || state.disabled ||
        area.auto_size.enabled || area.resize == TextAreaResize::None || area.resizing_pointer) {
        return false;
    }
    auto bounds = translated_bounds(host_->nodes(), state.mounted.node);
    bounds.height = std::max(0.0F, bounds.height - area.footer_height);
    const auto grip = std::min(12.0F, std::min(bounds.width, bounds.height));
    if (event.x < bounds.x + bounds.width - grip || event.x > bounds.x + bounds.width ||
        event.y < bounds.y + bounds.height - grip || event.y > bounds.y + bounds.height) {
        return false;
    }
    if (context.capture_pointer()) {
        area.resizing_pointer = event.pointer;
        area.resize_start = {event.x, event.y};
        area.resize_initial = {bounds.width, bounds.height};
        context.stop_propagation();
    }
    return true;
}

bool InputComponentHost::dispatch(const input::FileDropEvent& event) {
    return host_->dispatch_file_drop(event);
}

bool InputComponentHost::dispatch(const input::ScrollInputEvent& event) {
    if (!input::is_valid(event) || !host_->focus().state().window_active) {
        return false;
    }
    // The top hit excludes covered editors. Let an editor consume its wheel
    // before an enclosing scroll container or the modal's background shield.
    auto target = host_->hit_test().hit_test({event.x, event.y});
    while (target) {
        const auto& record = host_->interactions().require(*target);
        auto* state = host_->components().state<InputState>(record.component);
        if (state && state->number && read_prop(state->number->config->wheel) && state->number->keyboard &&
            state->focused && !state->disabled && !state->read_only && state->active &&
            host_->interactions().component_active(state->mounted.component) &&
            !editors_.require(state->mounted.editor).composition().active && event.delta_y != 0) {
            const auto direction = event.delta_y > 0 ? InputNumberStepDirection::Up : InputNumberStepDirection::Down;
            if (state->number->model.stepped(direction) != state->number->model.value()) {
                step_number(state->mounted.component, direction, InputNumberStepSource::Wheel);
                return true;
            }
        }
        if (state && state->textarea && !state->disabled && state->active &&
            host_->interactions().component_active(state->mounted.component)) {
            auto& area = *state->textarea;
            const auto& viewport = state->geometry.viewport;
            if (event.x < viewport.x || event.x > viewport.x + viewport.width || event.y < viewport.y ||
                event.y > viewport.y + viewport.height) {
                return host_->dispatch_scroll(event);
            }
            const auto max_y =
                std::ceil(std::max(0.0F, state->geometry.text_height - viewport.height) * display_scale_) /
                display_scale_;
            const auto next_y =
                std::clamp(area.vertical_scroll - event.delta_y * state->typography.line_height * 3, 0.0F, max_y);
            const auto max_x = std::ceil(std::max(0.0F, state->geometry.text_width - viewport.width) * display_scale_) /
                               display_scale_;
            const auto next_x =
                area.wrap
                    ? state->geometry.scroll_offset
                    : std::clamp(state->geometry.scroll_offset - event.delta_x * state->typography.line_height * 3,
                                 0.0F, max_x);
            if (next_y == area.vertical_scroll && next_x == state->geometry.scroll_offset) {
                return host_->dispatch_scroll(event);
            }
            area.vertical_scroll = next_y;
            state->geometry.scroll_offset = next_x;
            area.reveal_caret = false;
            invalidate(state->mounted.component, runtime::DirtyFlags::Geometry);
            return true;
        }
        target = record.parent;
    }
    return host_->dispatch_scroll(event);
}

bool InputComponentHost::dispatch_keyboard(runtime::ComponentId component, const input::KeyboardInputEvent& event) {
    using input::Key;
    using input::KeyModifier;
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->active || state->disabled || !state->focused) {
        return false;
    }
    auto& editor = editors_.require(state->mounted.editor);
    if (editor.composition().active) {
        if (event.key == Key::escape && event.action == input::KeyAction::down && !event.repeat) {
            static_cast<void>(sessions_.cancel_composition());
            update_text(component, false);
        }
        // IME owns navigation, deletion, candidate Tab/Enter and shortcuts until
        // it commits or cancels. Never mutate committed text from these keys.
        return true;
    }
    if (state->otp && state->otp->keyboard) {
        auto callback = state->otp->keyboard;
        if (callback(event)) {
            return true;
        }
        state = host_->components().state<InputState>(component);
        if (!state) {
            return true;
        }
    }
    if (state->number && state->number->keyboard && (event.key == Key::up || event.key == Key::down) &&
        event.modifiers == KeyModifier::none) {
        if (event.action == input::KeyAction::down && !state->read_only) {
            step_number(component, event.key == Key::up ? InputNumberStepDirection::Up : InputNumberStepDirection::Down,
                        InputNumberStepSource::Keyboard);
        }
        return true;
    }
    if (event.key == Key::escape) {
        if (event.action == input::KeyAction::down && !event.repeat && state->on_internal_cancel) {
            auto callback = state->on_internal_cancel;
            callback();
            return true;
        }
        return false;
    }
    if (event.key == Key::tab) {
        return false;
    }
    const bool shift = input::has_modifier(event.modifiers, KeyModifier::shift);
    const auto other = event.primary_modifier == KeyModifier::control ? KeyModifier::meta : KeyModifier::control;
    const bool primary = input::has_modifier(event.modifiers, event.primary_modifier) &&
                         !input::has_modifier(event.modifiers, other) &&
                         !input::has_modifier(event.modifiers, KeyModifier::alt);
    const bool plain = !input::has_modifier(event.modifiers, KeyModifier::control) &&
                       !input::has_modifier(event.modifiers, KeyModifier::meta) &&
                       !input::has_modifier(event.modifiers, KeyModifier::alt);
    const bool shortcut = primary && (event.key == Key::a || event.key == Key::c || event.key == Key::x ||
                                      event.key == Key::v || event.key == Key::z || event.key == Key::y);
    const bool navigation =
        (plain &&
         (event.key == Key::left || event.key == Key::right || event.key == Key::home || event.key == Key::end ||
          (state->textarea && (event.key == Key::up || event.key == Key::down || event.key == Key::page_up ||
                               event.key == Key::page_down)))) ||
        (state->textarea && primary && (event.key == Key::home || event.key == Key::end));
    const bool deletion = plain && (event.key == Key::backspace || event.key == Key::delete_forward);
    if (!shortcut && !navigation && !deletion && event.key != Key::enter && event.key != Key::space) {
        return false;
    }
    if (event.action == input::KeyAction::up) {
        return true;
    }
    update_caret(component, true);
    if (event.key == Key::space) {
        return true; // Only TextCommitted inserts characters.
    }
    if (event.key == Key::enter) {
        if (state->on_internal_commit && plain && !shift) {
            if (!event.repeat) {
                submit(component);
            }
        } else if (state->textarea && plain && !state->read_only) {
            const auto owner = state->mounted.editor;
            editor.break_history_merge();
            const auto result = editor.commit_text("\n");
            if (auto* current = editors_.find(owner)) {
                current->break_history_merge();
            }
            if (result.value_changed) {
                notify_change(owner);
            }
        } else if ((!state->textarea && plain || state->textarea && primary) && !event.repeat) {
            submit(component);
        }
        return true;
    }
    input::TextEditResult result;
    const auto owner = state->mounted.editor;
    if (shortcut) {
        if (event.repeat) {
            return true;
        }
        if (event.key == Key::a) {
            result = editor.select_all();
        } else if (event.key == Key::c) {
            if (!state->password || state->visible) {
                result = clipboard_.copy(owner).edit;
            }
        } else if (!state->read_only) {
            if (event.key == Key::x) {
                if (!state->password || state->visible) {
                    result = clipboard_.cut(owner).edit;
                }
            } else if (event.key == Key::v) {
                result = clipboard_.paste(owner).edit;
            } else if (event.key == Key::y || (event.key == Key::z && shift)) {
                result = editor.redo();
            } else {
                result = editor.undo();
            }
        }
    } else if (navigation) {
        update_text(component, false);
        auto& scene = host_->text().scene_service();
        if (!synchronize_input_carets(scene, *state)) {
            throw std::runtime_error("Input navigation caret mapping failed");
        }
        const auto revision = state->carets.revision();
        const auto current =
            state->carets.at(state->display.committed_to_display(editor.selection().caret), revision, state->affinity)
                .value();
        std::optional<text::TextCaretStop> target;
        if (state->textarea && (event.key == Key::up || event.key == Key::down || event.key == Key::page_up ||
                                event.key == Key::page_down)) {
            auto& area = *state->textarea;
            if (!area.preferred_x) {
                area.preferred_x = current.x;
            }
            const auto page =
                std::max(1, static_cast<int>(state->geometry.viewport.height / state->typography.line_height));
            const auto delta = event.key == Key::up        ? -1
                               : event.key == Key::down    ? 1
                               : event.key == Key::page_up ? -page
                                                           : page;
            target = state->carets.adjacent_line(current, delta, *area.preferred_x, revision);
        } else {
            if (state->textarea) {
                state->textarea->preferred_x.reset();
            }
            if (event.key == Key::home || event.key == Key::end) {
                target = primary ? state->carets.at(state->display.committed_to_display(
                                                        event.key == Key::home ? 0 : editor.value().size()),
                                                    revision)
                                 : state->carets.line_edge(current.line, event.key == Key::end, revision);
            } else if (!shift && !editor.selection().empty()) {
                const auto selected = state->display.snapshot().selection;
                const bool right = event.key == Key::right;
                for (const auto& stop : state->carets.stops()) {
                    if (stop.byte < selected.begin() || stop.byte > selected.end() ||
                        (stop.byte == selected.begin() && stop != state->carets.at(stop.byte, revision).value()) ||
                        (stop.byte == selected.end() &&
                         stop != state->carets.at(stop.byte, revision, text::TextCaretAffinity::Upstream).value())) {
                        continue;
                    }
                    if (!target ||
                        (right ? stop.line > target->line || (stop.line == target->line && stop.x > target->x)
                               : stop.line < target->line || (stop.line == target->line && stop.x < target->x))) {
                        target = stop;
                    }
                }
            } else {
                target = state->carets.adjacent_visual(current, event.key == Key::left ? -1 : 1, revision);
            }
        }
        if (target) {
            result = editor.place(state->display.display_to_committed(target->byte), shift);
            state->affinity = target->affinity;
            if (state->textarea) {
                state->textarea->reveal_caret = true;
            }
            invalidate(component, runtime::DirtyFlags::Geometry);
        }
    } else if (deletion && !state->read_only) {
        result = event.key == Key::backspace ? editor.erase_backward() : editor.erase_forward();
    }
    // Clipboard and onChange callbacks may synchronously destroy/reuse the owner.
    notify_otp_edit(owner, bool(result));
    if (result.value_changed) {
        notify_change(owner);
    } else if (result) {
        update_text(component, false);
    }
    return true;
}

void InputComponentHost::update_theme(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    const auto& theme = host_->components().theme_scope(component)->snapshot();
    const auto tokens = derive_input_tokens(theme);
    const auto& size_tokens = tokens.size(state->size);
    auto model = state->layout;
    model.control_height = size_tokens.control_height;
    if (state->search_control_height && state->size == ControlSize::Small) {
        model.control_height = std::max(
            model.control_height, size_tokens.line_height + 2 * (size_tokens.padding_block + tokens.border_width));
    }
    model.border_width = tokens.border_width;
    model.padding_inline = size_tokens.padding_inline;
    if (state->otp) {
        const auto small_padding = theme.map().size_xs * .5F;
        model.padding_inline = state->size == ControlSize::Small   ? small_padding * .5F
                               : state->size == ControlSize::Large ? theme.map().size_xs
                                                                   : small_padding;
        model.preferred_width = size_tokens.font_size + 2 * (model.padding_inline + tokens.border_width);
    }
    if (state->number) {
        model.preferred_width = theme.input_number().control_width;
        model.flush_suffix = true;
    }
    model.padding_block = size_tokens.padding_block;
    if (state->variant == InputVariant::Borderless && !state->reserve_borderless_frame) {
        model.border_width = 0;
        model.padding_block += tokens.border_width;
    }
    model.padding_inline_start.reset();
    if (state->selection_layout != detail::InputSelectionLayout::Default) {
        const float padding = std::max(0.0F, theme.map().size_xs * 0.5F - model.border_width);
        model.padding_block = padding;
        // Unadorned multi-select editors and custom prefixes start at the base selector inset.
        model.padding_inline_start = state->selection_layout == detail::InputSelectionLayout::MultipleItems
                                         ? padding
                                         : tokens.size(ControlSize::Middle).padding_inline;
    }
    model.gap = tokens.affix_padding;
    runtime::SemanticTypography typography = state->inherited_typography.value_or(runtime::SemanticTypography{
        theme.text().font_family, theme.text().font_weight, false, size_tokens.font_size, size_tokens.line_height});
    if (state->inherited_typography) {
        model.control_height =
            std::max(model.control_height, typography.line_height + 2 * (model.padding_block + model.border_width));
    }
    if (!state->text_scene.valid() || model != state->layout) {
        state->layout = model;
        configure_layout(component);
        invalidate(component, runtime::DirtyFlags::Measure | runtime::DirtyFlags::Layout |
                                  runtime::DirtyFlags::Geometry | runtime::DirtyFlags::HitTest);
    }
    auto& scene = host_->text().scene_service();
    if (!state->text_scene.valid()) {
        state->text_scene = scene.create(state->viewport, String{}, host_->text().resolve_fonts(typography),
                                         static_cast<std::uint32_t>(std::lround(typography.font_size)),
                                         {typography.line_height, std::numeric_limits<float>::infinity()});
        state->typography = typography;
    } else if (state->typography != typography) {
        scene.set_font_chain(state->text_scene, host_->text().resolve_fonts(typography));
        scene.set_pixel_size(state->text_scene, static_cast<std::uint32_t>(std::lround(typography.font_size)));
        scene.set_line_height(state->text_scene, typography.line_height);
        state->typography = typography;
        const auto revisions = scene.revisions(state->text_scene);
        host_->layout().set_intrinsic_revision(state->viewport, revisions.content + revisions.layout);
        invalidate(component, text_dirty);
    }
    const auto slot_typography = state->slot_typography;
    slot_typography.set(typography);
    refresh_number(component);
    invalidate(component, runtime::DirtyFlags::Material);
}

void InputComponentHost::configure_layout(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    if (!state->textarea) {
        host_->layout().set_layout(state->mounted.node, state->layout);
        return;
    }
    const auto suffix = host_->nodes().require(state->mounted.node).children[2];
    host_->layout().set_layout(
        suffix,
        layout::ComponentLayout{
            [this, component](layout::LayoutEngine& engine, runtime::NodeId node, layout::Constraints constraints) {
                auto& state = *host_->components().state<InputState>(component);
                auto& area = *state.textarea;
                area.clear_size = {};
                area.count_size = {};
                for (const auto child : host_->nodes().require(node).children) {
                    const auto size = engine.measure_child(
                        child, {0, constraints.max_width, 0, std::numeric_limits<float>::infinity()});
                    if (child == state.count_node) {
                        area.count_size = size;
                    } else {
                        area.clear_size = size;
                    }
                }
                area.footer_height = area.count_size.height;
                return runtime::Size{std::max(area.clear_size.width, area.count_size.width),
                                     area.clear_size.height + area.footer_height};
            },
            [this, component](layout::LayoutEngine& engine, runtime::NodeId node, runtime::Rect) {
                const auto& state = *host_->components().state<InputState>(component);
                const auto& area = *state.textarea;
                const auto root = host_->nodes().require(state.mounted.node).bounds;
                const auto inline_inset = state.layout.padding_inline + state.layout.border_width;
                const auto block_inset = state.layout.padding_block + state.layout.border_width;
                for (const auto child : host_->nodes().require(node).children) {
                    if (child == state.count_node) {
                        engine.place_child(child, {root.x + root.width - area.count_size.width,
                                                   root.y + root.height - area.footer_height, area.count_size.width,
                                                   area.count_size.height});
                    } else {
                        engine.place_child(child,
                                           {root.x + root.width - inline_inset - area.clear_size.width,
                                            root.y + block_inset, area.clear_size.width, area.clear_size.height});
                    }
                }
            }});
    host_->layout().set_layout(
        state->mounted.node,
        layout::ComponentLayout{
            [this, component](layout::LayoutEngine&, runtime::NodeId, layout::Constraints constraints) {
                return measure_text_area(component, constraints);
            },
            [this, component](layout::LayoutEngine&, runtime::NodeId, runtime::Rect bounds) {
                place_text_area(component, bounds);
            }});
}

runtime::Size InputComponentHost::measure_text_area(runtime::ComponentId component, layout::Constraints constraints) {
    auto& state = *host_->components().state<InputState>(component);
    auto& area = *state.textarea;
    auto& engine = host_->layout();
    auto& root = host_->nodes().require(state.mounted.node);
    const auto frame = 2 * (state.layout.padding_inline + state.layout.border_width);
    const auto block_frame = 2 * (state.layout.padding_block + state.layout.border_width);
    const auto requested =
        area.resized_width.value_or(std::isfinite(constraints.max_width) ? constraints.max_width : 320.0F);
    const auto width = std::clamp(requested, constraints.min_width, constraints.max_width);
    static_cast<void>(engine.measure_child(root.children[0], layout::Constraints::fixed(0, 0)));
    static_cast<void>(engine.measure_child(root.children[2], {0, width, 0, std::numeric_limits<float>::infinity()}));
    const auto clear_inline = area.clear_size.width > 0 ? area.clear_size.width + state.layout.gap : 0;
    const auto inner_width = std::max(0.0F, width - frame - clear_inline);
    static_cast<void>(
        engine.measure_child(state.viewport, {inner_width, inner_width, 0, std::numeric_limits<float>::infinity()}));
    const auto& measurement = host_->text().scene_service().text_state(state.text_scene).measurement();
    auto rows = area.rows;
    if (area.auto_size.enabled) {
        rows = std::max(area.auto_size.min_rows, measurement.lines.size());
        if (area.auto_size.max_rows) {
            rows = std::min(rows, *area.auto_size.max_rows);
        }
    }
    const auto height =
        std::max(state.layout.control_height, static_cast<float>(rows) * state.typography.line_height + block_frame);
    if (!std::isfinite(height)) {
        throw std::overflow_error("TextArea height exceeds logical range");
    }
    const auto body = area.auto_size.enabled ? height : area.resized_height.value_or(height);
    const auto size = constraints.constrain({width, body + area.footer_height});
    root.first_baseline =
        std::min(size.height, state.layout.padding_block + state.layout.border_width + measurement.first_baseline);
    return size;
}

void InputComponentHost::place_text_area(runtime::ComponentId component, runtime::Rect bounds) {
    const auto& state = *host_->components().state<InputState>(component);
    const auto& area = *state.textarea;
    const auto& root = host_->nodes().require(state.mounted.node);
    const auto inset = std::min(bounds.width * .5F, state.layout.padding_inline + state.layout.border_width);
    const auto body_height = std::max(0.0F, bounds.height - area.footer_height);
    const auto top = std::min(body_height * .5F, state.layout.padding_block + state.layout.border_width);
    const auto clear_inline = area.clear_size.width > 0 ? area.clear_size.width + state.layout.gap : 0;
    host_->layout().place_child(root.children[0], {bounds.x, bounds.y, 0, 0});
    host_->layout().place_child(state.viewport,
                                {bounds.x + inset, bounds.y + top,
                                 std::max(0.0F, bounds.width - 2 * inset - clear_inline),
                                 std::max(0.0F, body_height - 2 * top)},
                                true, true);
    host_->layout().place_child(root.children[2], bounds, true, true);
}

void InputComponentHost::update_text(runtime::ComponentId component, bool measure_layout, bool refresh_count) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->text_scene.valid()) {
        return;
    }
    if (refresh_count && !update_count(component)) {
        return;
    }
    state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    const auto& editor = editors_.require(state->mounted.editor);
    // Ref selection, focus cursor, pointer placement and session eligibility can
    // all cancel preedit. Refresh from the editor transition, not its entry point.
    if (state->number && state->number->composition_active != editor.composition().active) {
        refresh_number(component);
    }
    update_clear_visibility(component);
    const auto changed = state->display.update(editor, state->placeholder.view(), state->password && !state->visible,
                                               state->mask_glyph.view());
    if (changed.text_changed) {
        state->affinity = text::TextCaretAffinity::Downstream;
    }
    if (state->textarea && changed.geometry_changed) {
        state->textarea->reveal_caret = true;
        if (changed.text_changed) {
            state->textarea->preferred_x.reset();
        }
    }
    auto& scene = host_->text().scene_service();
    if (changed.text_changed &&
        scene.text_state(state->text_scene).content().bytes() != state->display.snapshot().text) {
        scene.set_content(state->text_scene, String::from_utf8(state->display.snapshot().text).value());
        const auto revisions = scene.revisions(state->text_scene);
        host_->layout().set_intrinsic_revision(state->viewport, revisions.content + revisions.layout);
        invalidate(component, measure_layout ? text_dirty : runtime::DirtyFlags::Geometry);
    }
    if (changed.geometry_changed) {
        invalidate(component, runtime::DirtyFlags::Geometry);
        update_caret(component, true);
    }
    if (measure_layout && state->measured_value_revision != editor.revision()) {
        state->measured_value_revision = editor.revision();
        invalidate(component,
                   runtime::DirtyFlags::Measure | runtime::DirtyFlags::Layout | runtime::DirtyFlags::Geometry);
    }
    const auto properties = input_properties(*state);
    if (state->focused && state->session_properties != properties && !editor.composition().active) {
        state->session_properties = properties;
        static_cast<void>(sessions_.focus(state->mounted.editor, properties));
    }
}

void InputComponentHost::update_clear_visibility(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    const bool visible = state->allow_clear && !state->disabled && !state->read_only &&
                         !editors_.require(state->mounted.editor).value().empty();
    if (state->clear_visible.get() == visible) {
        return;
    }
    state->clear_visible.set(visible);
    update_suffix_layout(component);
}

void InputComponentHost::prepare_auxiliary_layout() {
    std::optional<std::vector<runtime::ComponentId>> pending;
    for (const auto& mounted : mounted_) {
        const auto* state = host_->components().state<InputState>(mounted.component);
        const auto* editor = editors_.find(mounted.editor);
        if (state && editor && state->count_revision != editor->revision()) {
            if (!pending) {
                pending.emplace();
            }
            pending->push_back(mounted.component);
        }
    }
    // Callback-owned snapshots remain valid if a formatter removes any sibling.
    if (pending) {
        for (const auto component : *pending) {
            static_cast<void>(update_count(component));
        }
    }
}

void InputComponentHost::update_suffix_layout(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    const bool suffix =
        state->custom_suffix || state->clear_visible.get() || (state->show_count && !state->count_text.get().empty());
    if (state->layout.suffix != suffix) {
        state->layout.suffix = suffix;
        configure_layout(component);
        invalidate(component, runtime::DirtyFlags::Measure | runtime::DirtyFlags::Layout |
                                  runtime::DirtyFlags::Geometry | runtime::DirtyFlags::HitTest);
    }
}

void InputComponentHost::configure_count_transform(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    input::TextEditorState::EditTransform transform;
    if (state->otp) {
        transform = state->otp->transform;
    } else if (state->exceed_formatter) {
        transform = [this, component](std::string_view candidate) {
            const auto* state = host_->components().state<InputState>(component);
            if (!state) {
                throw std::runtime_error("Retired Input formatter");
            }
            const auto maximum = state->count_options.max ? state->count_options.max : state->hard_max;
            const auto unit = state->count_options.unit;
            auto strategy = state->count_strategy;
            auto formatter = state->exceed_formatter;
            auto value = String::from_utf8(candidate).value();
            if (maximum && detail::count_value(value.view(), unit, strategy) > *maximum) {
                return std::string(formatter(std::move(value), *maximum).bytes());
            }
            return std::string(value.bytes());
        };
    }
    editors_.require(state->mounted.editor).set_edit_transform(std::move(transform));
}

bool InputComponentHost::update_count(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return false;
    }
    if (!state->count_ready) {
        return true;
    }
    auto* editor = editors_.find(state->mounted.editor);
    if (!editor) {
        return false;
    }
    if (state->count_revision == editor->revision()) {
        return true;
    }
    if (state->counting) {
        return false;
    }
    const auto editor_id = editor->id();
    const auto revision = editor->revision();
    const auto generation = state->count_generation;
    const auto options = state->count_options;
    const auto maximum = options.max ? options.max : state->hard_max;
    const bool show = state->show_count;
    auto strategy = state->count_strategy;
    auto formatter = state->count_formatter;
    const bool needed = show || options.max.has_value();
    auto value = needed ? String::from_utf8(editor->value()).value() : String{};
    state->counting = true;
    std::size_t count{};
    String label;
    try {
        count = needed ? detail::count_value(value.view(), options.unit, strategy) : 0;
        if (show) {
            if (formatter) {
                try {
                    label = formatter({std::move(value), count, maximum, maximum && count > *maximum});
                } catch (...) {
                    if (const auto* current = host_->components().state<InputState>(component)) {
                        label = current->count_text.get();
                    }
                }
            } else {
                auto text = std::to_string(count);
                if (maximum) {
                    text += " / " + std::to_string(*maximum);
                }
                label = String::from_utf8(text).value();
            }
        }
    } catch (...) {
        // A display formatter is presentation only. Retain the preceding label
        // and avoid retrying a throwing callback on every frame.
        if (auto* current = host_->components().state<InputState>(component)) {
            current->counting = false;
            if (current->count_generation == generation && editors_.find(editor_id) &&
                editors_.require(editor_id).revision() == revision) {
                current->count_revision = revision;
            }
        }
        return host_->components().state<InputState>(component) != nullptr;
    }
    state = host_->components().state<InputState>(component);
    editor = editors_.find(editor_id);
    if (!state) {
        return false;
    }
    state->counting = false;
    if (!editor || editor->revision() != revision || state->count_generation != generation) {
        invalidate(component, text_dirty);
        return false;
    }
    state->count_revision = revision;
    state->count_value = count;
    const bool exceeded = options.max && count > *options.max;
    if (state->count_exceeded != exceeded) {
        state->count_exceeded = exceeded;
        invalidate(component, runtime::DirtyFlags::Material);
    }
    const bool was_present = !state->count_text.get().empty();
    const bool present = !label.empty();
    if (state->count_node.valid() && was_present != present) {
        auto& node = host_->nodes().require(state->count_node);
        node.external_layout.width = present ? std::nullopt : std::optional{0.0F};
        node.external_layout.height = present ? std::nullopt : std::optional{0.0F};
        layout::BoxLayout box;
        box.padding.left = present ? 4.0F : 0.0F;
        host_->layout().set_layout(state->count_node, box);
        host_->dirty().invalidate(state->count_node, runtime::DirtyFlags::Measure | runtime::DirtyFlags::Layout |
                                                         runtime::DirtyFlags::Geometry);
    }
    state->count_text.set(std::move(label));
    update_suffix_layout(component);
    return host_->components().state<InputState>(component) != nullptr;
}

void InputComponentHost::clear(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->allow_clear || state->clear_disabled || state->disabled || state->read_only) {
        return;
    }
    const auto editor_id = state->mounted.editor;
    auto callback = state->on_clear;
    auto& editor = editors_.require(editor_id);
    if (editor.value().empty()) {
        return;
    }
    if (editor.composition().active) {
        static_cast<void>(sessions_.cancel_composition());
    }
    const auto result = editor.replace_range({0, editor.value().size()}, {});
    check(result);
    if (result.value_changed) {
        notify_change(editor_id);
        if (callback) {
            callback();
        }
    }
}

InputLayoutSnapshot InputComponentHost::layout_snapshot(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->geometry;
}

InputPaintSnapshot InputComponentHost::paint_snapshot(runtime::ComponentId component) const {
    const auto* state = std::as_const(host_->components()).state<InputState>(component);
    if (!state) {
        InputPaintSnapshot result;
        result.owner = component;
        return result;
    }
    if (state->published_paint) {
        auto result = *state->published_paint;
        result.branch_active = state->active && host_->components().branch_active(component);
        return result;
    }
    InputPaintSnapshot result;
    result.owner = component;
    result.editor = state->mounted.editor;
    result.status = InputPaintStatus::unsynchronized;
    result.branch_active = state->active && host_->components().branch_active(component);
    return result;
}

TextSceneId InputComponentHost::text_scene(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->text_scene;
}

InputTextLayers InputComponentHost::text_layers(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return {state->text_scene, state->selected_scene, state->placeholder_scene};
}

InputInputSnapshot InputComponentHost::input_snapshot(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return {state->controlled,  state->disabled, state->read_only,      state->allow_clear,
            state->placeholder, state->hard_max, state->applied_prefix, state->applied_suffix};
}

InputDisplaySnapshot InputComponentHost::display_snapshot(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->display.snapshot();
}

InputStatus InputComponentHost::status(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->status == InputStatus::Default && state->count_exceeded ? InputStatus::Error : state->status;
}

ControlSize InputComponentHost::size(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->size;
}

std::optional<std::array<bool, 4>> InputComponentHost::compact_corners(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->compact ? std::optional{state->compact->corners} : std::nullopt;
}

InputVariant InputComponentHost::variant(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->variant;
}

String InputComponentHost::count_text(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->count_text.get();
}

std::size_t InputComponentHost::count_value(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->count_value;
}

const text::TextCaretMap& InputComponentHost::caret_map(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->carets;
}

bool InputComponentHost::set_caret_deadline(runtime::ComponentId component,
                                            std::optional<animation::AnimationTime> deadline) {
    auto* state = host_->components().state<InputState>(component);
    if (!state ||
        (deadline && (!state->focused || state->disabled || state->read_only || !host_->focus().state().window_active ||
                      !host_->interactions().component_active(component)))) {
        return false;
    }
    return state->caret_blink.override_deadline(deadline);
}

std::optional<animation::AnimationTime> InputComponentHost::caret_deadline(runtime::ComponentId component) const {
    const auto* state = std::as_const(host_->components()).state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input component is stale");
    }
    return state->caret_blink.deadline();
}

std::optional<animation::AnimationTime> InputComponentHost::next_caret_deadline() const {
    std::optional<animation::AnimationTime> next;
    for (const auto& mounted : mounted_) {
        if (!host_->interactions().component_active(mounted.component)) {
            continue;
        }
        const auto* state = host_->components().state<InputState>(mounted.component);
        auto candidate = state ? state->caret_blink.deadline() : std::nullopt;
        if (state && state->number) {
            auto repeat = input_number_actions_deadline(*host_, state->number->actions);
            for (const auto& action : {state->number->spinner_up, state->number->spinner_down}) {
                const auto d = input_number_actions_deadline(*host_, action);
                if (d && (!repeat || *d < *repeat)) {
                    repeat = d;
                }
            }
            if (repeat && (!candidate || *repeat < *candidate)) {
                candidate = repeat;
            }
        }
        if (candidate && (!next || *candidate < *next)) {
            next = candidate;
        }
    }
    return next;
}

void InputComponentHost::set_horizontal_scroll(runtime::ComponentId component, float offset) {
    if (!std::isfinite(offset)) {
        throw std::invalid_argument("Input scroll must be finite");
    }
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        return;
    }
    const auto next =
        std::clamp(offset, 0.0F, std::max(0.0F, state->geometry.text_width - state->geometry.viewport.width));
    if (next == state->geometry.scroll_offset) {
        return;
    }
    state->geometry.scroll_offset = next;
    invalidate(component, runtime::DirtyFlags::Geometry);
}

void InputComponentHost::synchronize_auxiliary_geometry(runtime::Size window, runtime::Rect document_clip) {
    synchronize_input_geometry(window, document_clip, {});
}

void InputComponentHost::synchronize_input_geometry(runtime::Size window, runtime::Rect document_clip,
                                                    std::optional<runtime::ComponentId> only) {
    struct ResizeNotification {
        runtime::ComponentId component;
        TextAreaSize size;
        std::function<void(TextAreaSize)> callback;
    };

    std::optional<std::vector<ResizeNotification>> resize_notifications;
    if (!only && !auto_focus_requests_.empty()) {
        const auto autofocus = std::exchange(auto_focus_requests_, {});
        for (const auto component : autofocus) {
            static_cast<void>(focus(component, {}));
        }
    }
    const auto profile_started =
        sync_profiling_enabled_ ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
    const auto record_phase = [this](auto started, std::uint64_t& total) {
        if (sync_profiling_enabled_) {
            total += static_cast<std::uint64_t>(
                std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - started)
                    .count());
        }
    };
    for (const auto& mounted : mounted_) {
        if (only && mounted.component != *only) {
            continue;
        }
        if (sync_profiling_enabled_) {
            ++sync_profile_.mounted_visited;
        }
        auto* state = host_->components().state<InputState>(mounted.component);
        if (!state || !state->active || !host_->components().branch_active(mounted.component)) {
            continue;
        }
        const auto clip = host_->component_clip(mounted.component, window, document_clip);
        const auto decoration_clip =
            host_->component_clip(mounted.component, window, document_clip, runtime::ClipPurpose::decoration);
        const auto update_started =
            sync_profiling_enabled_ ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
        update_text(mounted.component, false, false);
        record_phase(update_started, sync_profile_.update_text_nanoseconds);
        auto& text_scene = host_->text().scene_service();
        if (!synchronize_input_carets(text_scene, *state)) {
            throw std::runtime_error("Input caret mapping failed");
        }
        auto viewport = translated_bounds(host_->nodes(), state->viewport);
        const auto right = std::min(viewport.x + viewport.width, clip.x + clip.width);
        const auto bottom = std::min(viewport.y + viewport.height, clip.y + clip.height);
        const auto left = std::max(viewport.x, clip.x);
        const auto top = std::max(viewport.y, clip.y);
        const auto& measurement = host_->text().scene_service().text_state(state->text_scene).measurement();
        state->geometry.viewport = viewport;
        state->geometry.clip =
            pixel_clip({left, top, std::max(0.0F, right - left), std::max(0.0F, bottom - top)}, display_scale_);
        state->geometry.baseline = viewport.y + measurement.first_baseline;
        state->geometry.text_width = measurement.width;
        state->geometry.text_height = measurement.height;
        const float thickness = std::max(1.0F, std::round(display_scale_)) / display_scale_;
        const auto caret_clip = pixel_clip(viewport, display_scale_);
        const float usable_width = std::max(0.0F, caret_clip.x + caret_clip.width - viewport.x);
        const auto scroll =
            state->textarea && !state->textarea->reveal_caret
                ? std::clamp(state->geometry.scroll_offset, 0.0F, std::max(0.0F, measurement.width - usable_width))
                : state->display
                      .scroll_for_caret(state->carets, state->carets.revision(), usable_width,
                                        state->geometry.scroll_offset, thickness, state->affinity)
                      .value();
        // Whole physical pixels preserve the cached glyph raster phase.
        state->geometry.scroll_offset = std::ceil(scroll * display_scale_) / display_scale_;
        // A provider sets inline start for a single-line editor. An explicit paragraph
        // direction still controls shaping without moving the editor or its affixes.
        const bool right_aligned = state->layout.right_to_left ||
                                   (state->align_inherited_direction && state->direction == TextDirection::RightToLeft);
        // Resolve inline-end alignment on the line box grid before the glyph
        // atlas chooses a physical phase. Keep the shaped advances unrounded.
        constexpr float line_box_units_per_logical_pixel = 64.0F;
        const float inline_alignment =
            right_aligned
                ? std::floor(std::max(0.0F, viewport.width - measurement.width) * line_box_units_per_logical_pixel) /
                      line_box_units_per_logical_pixel
                : 0.0F;
        if (inline_alignment > 0) {
            state->geometry.scroll_offset = -inline_alignment;
        }
        if (state->otp && measurement.width < usable_width) {
            state->geometry.scroll_offset =
                -std::round((usable_width - measurement.width) * .5F * display_scale_) / display_scale_;
        }
        const auto display = state->display.snapshot();
        const auto caret_stop = state->carets.at(display.caret, state->carets.revision(), state->affinity).value();
        if (state->textarea) {
            auto& area = *state->textarea;
            const auto row_top = static_cast<float>(caret_stop.line) * state->typography.line_height;
            auto scroll_y =
                std::clamp(area.vertical_scroll, 0.0F, std::max(0.0F, measurement.height - viewport.height));
            if (area.reveal_caret) {
                if (row_top < scroll_y) {
                    scroll_y = row_top;
                } else if (row_top + state->typography.line_height > scroll_y + viewport.height) {
                    scroll_y = row_top + state->typography.line_height - viewport.height;
                }
            }
            area.vertical_scroll = std::ceil(std::max(0.0F, scroll_y) * display_scale_) / display_scale_;
            area.reveal_caret = false;
            state->geometry.vertical_scroll = area.vertical_scroll;
            state->geometry.baseline = viewport.y + caret_stop.baseline - area.vertical_scroll;
        }
        const auto line_x = [&](float shaped_x) {
            return right_aligned && display.placeholder ? viewport.x + viewport.width
                                                        : viewport.x + shaped_x - state->geometry.scroll_offset;
        };
        const auto x = [&](std::size_t byte) {
            return line_x(state->carets.at(byte, state->carets.revision()).value().x);
        };
        state->geometry.caret_x = line_x(caret_stop.x);
        const auto range_extents = [&](input::TextSelection range) {
            auto first = x(range.begin());
            auto last = first;
            bool covered{};
            check(state->carets.visit_coverage(
                range.begin(), range.end(), state->carets.revision(), [&](const auto& piece) {
                    const auto left = viewport.x + piece.x - state->geometry.scroll_offset;
                    first = covered ? std::min(first, left) : left;
                    last = covered ? std::max(last, left + piece.width) : left + piece.width;
                    covered = true;
                }));
            return std::pair{first, last};
        };
        const auto selected_extents = range_extents(display.selection);
        const auto composition_extents = range_extents(display.composition);
        state->geometry.selection_start = selected_extents.first;
        state->geometry.selection_end = selected_extents.second;
        state->geometry.composition_start = composition_extents.first;
        state->geometry.composition_end = composition_extents.second;
        const auto snap = [&](float value) {
            return std::round(value * display_scale_) / display_scale_;
        };
        const float caret_origin = state->otp && display.text.empty() ? viewport.x + (viewport.width - thickness) / 2
                                                                      : state->geometry.caret_x;
        const auto caret_left = std::clamp(snap(caret_origin), caret_clip.x,
                                           std::max(caret_clip.x, caret_clip.x + caret_clip.width - thickness));
        const auto caret_top = state->textarea
                                   ? viewport.y + static_cast<float>(caret_stop.line) * state->typography.line_height -
                                         state->textarea->vertical_scroll
                                   : caret_clip.y;
        const auto caret_height = state->textarea ? state->typography.line_height : caret_clip.height;
        state->geometry.caret = {caret_left, caret_top, std::min(thickness, caret_clip.width), caret_height};
        const bool rtl_editor_caret = state->carets.uses_rtl_editor_edges();
        if ((state->embedded_font_box_caret || rtl_editor_caret) && !display.composing) {
            const auto& metrics = text_scene.text_state(state->text_scene).shaped().default_metrics;
            const float font_height =
                std::min(viewport.height, std::round(metrics.ascent) - std::round(metrics.descent));
            if (font_height > 0 && viewport.width > 0) {
                const auto width = std::min(1.0F, viewport.width);
                // The empty Select anchors at inline start. Typed RTL editor
                // text keeps the resolved caret stop and measured baseline.
                const auto stroke_edge = rtl_editor_caret ? state->geometry.caret_x
                                         : right_aligned  ? viewport.x + viewport.width
                                                          : viewport.x;
                // For typed text, the insertion stop is the center of the bar.
                // Round in the local line box before applying the viewport's translation.
                const auto stroke_x =
                    rtl_editor_caret
                        ? viewport.x + std::clamp(std::round(stroke_edge - viewport.x - width * .5F), 0.0F,
                                                  std::floor(viewport.width - width))
                        : std::clamp(std::round(stroke_edge), viewport.x, viewport.x + viewport.width - width);
                const auto stroke_y =
                    rtl_editor_caret ? std::clamp(std::round(state->geometry.baseline) - std::round(metrics.ascent),
                                                  viewport.y, viewport.y + viewport.height - font_height)
                                     : viewport.y + std::round((viewport.height - font_height) * .5F);
                state->geometry.caret_x = stroke_edge;
                state->geometry.caret = {stroke_x, stroke_y, width, font_height};
            }
        }
        const auto underline_left = snap(state->geometry.composition_start);
        state->geometry.underline = {underline_left,
                                     std::max(caret_clip.y, caret_clip.y + caret_clip.height - thickness),
                                     std::max(0.0F, snap(state->geometry.composition_end) - underline_left),
                                     std::min(thickness, caret_clip.height)};
        const auto& theme = host_->components().theme_scope(mounted.component)->snapshot();
        if (state->number) {
            if (state->number->mode == InputNumberMode::Spinner) {
                const auto buttons = state->number->actions.buttons;
                const auto placeholders =
                    std::array{state->number->spinner_up.buttons[0], state->number->spinner_down.buttons[1]};
                for (std::size_t i = 0; i < 2; ++i) {
                    if (host_->components().contains(buttons[i]) && host_->components().contains(placeholders[i])) {
                        const auto bounds = host_->nodes().require(host_->components().root(placeholders[i])).bounds;
                        static_cast<void>(
                            host_->layout().measure_child(host_->components().root(buttons[i]),
                                                          layout::Constraints::fixed(bounds.width, bounds.height)));
                        host_->layout().place_child(host_->components().root(buttons[i]), bounds, true, true);
                    }
                }
            }
            paint_input_number_actions(*host_, state->number->actions, clip);
            paint_input_number_actions(*host_, state->number->spinner_up, clip);
            paint_input_number_actions(*host_, state->number->spinner_down, clip);
        }
        auto root_bounds = translated_bounds(host_->nodes(), mounted.node);
        if (state->textarea) {
            root_bounds.height = std::max(0.0F, root_bounds.height - state->textarea->footer_height);
            const TextAreaSize actual{root_bounds.width, root_bounds.height};
            auto& area = *state->textarea;
            if (area.published_size != actual) {
                area.published_size = actual;
                if (area.on_resize) {
                    if (!resize_notifications) {
                        resize_notifications.emplace();
                    }
                    resize_notifications->push_back({mounted.component, actual, area.on_resize});
                }
            }
        }
        state->next_container_clip = clip;
        const auto theme_started =
            sync_profiling_enabled_ ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
        const auto& tokens = derive_input_tokens(theme);
        const float border = std::min(tokens.border_width, 0.5F * std::min(root_bounds.width, root_bounds.height));
        const float radius = state->variant == InputVariant::Underlined ? 0.0F : tokens.size(state->size).border_radius;
        const auto visual = resolve_visuals(*state, tokens);
        record_phase(theme_started, sync_profile_.theme_nanoseconds);
        const auto& presentation = state->transition->value();
        std::array<Color, input_shadow_layer_capacity> shadow_colors;
        std::copy_n(presentation.colors.begin() + 8, input_shadow_layer_capacity, shadow_colors.begin());
        const InputContainerPresentation next_container{
            root_bounds,
            clip,
            decoration_clip,
            radius,
            border,
            presentation.colors[0],
            presentation.colors[1],
            *visual.shadow,
            shadow_colors,
            presentation.shadow_opacity,
            state->compact ? state->compact->corners : std::array{true, true, true, true},
            state->variant,
            visual.border,
            tokens.focus_width,
            state->focus_visible && !state->disabled,
            host_->nodes().content_opacity(mounted.node) * host_->nodes().paint_opacity(mounted.node)};
        if (state->container_presentation != next_container) {
            const std::size_t stride = state->compact ? 4 : 1;
            const bool outlined = state->variant == InputVariant::Outlined && !state->compact;
            // Meet an opaque rounded border at its centerline. The border
            // still covers the edge, while the fill cannot wash out the shadow
            // through the partially covered exterior pixels.
            const float outlined_background_inset =
                radius > 0 && presentation.colors[1].alpha() == 1 ? border * .5F : 0.0F;
            for (std::size_t layer = 0; layer < input_effect_layer_count; ++layer) {
                const bool outer = layer < input_shadow_layer_capacity;
                const bool inner = layer >= input_inset_shadow_layer && layer < input_focus_layer;
                auto bounds = root_bounds;
                const float inset = layer == input_background_layer ? (outlined ? outlined_background_inset : border)
                                    : inner                         ? border
                                                                    : 0.0F;
                bounds.x += inset;
                bounds.y += inset;
                bounds.width -= 2 * inset;
                bounds.height -= 2 * inset;
                graphics::RoundedEffectInstance effect;
                effect.geometry.shape = {
                    bounds, std::clamp(radius - inset, 0.0F, 0.5F * std::min(bounds.width, bounds.height))};
                effect.geometry.ancestor_clip =
                    graphics::EffectClip{1, outer || layer == input_focus_layer ? decoration_clip : clip};
                effect.material = {layer == input_background_layer ? presentation.colors[0] : presentation.colors[1],
                                   layer == input_border_layer || layer == input_background_layer ? 1.0F : 0.0F, true};
                if (layer == input_border_layer && state->variant == InputVariant::Borderless) {
                    effect.material.opacity = 0;
                }
                if (layer == input_background_layer && state->variant != InputVariant::Outlined) {
                    effect.geometry.shape = {
                        root_bounds, std::clamp(radius, 0.0F, 0.5F * std::min(root_bounds.width, root_bounds.height))};
                }
                if (layer == input_border_layer && state->variant == InputVariant::Outlined) {
                    // Keep a hollow border so a translucent surface retains its own alpha.
                    effect.geometry.shape = {
                        {root_bounds.x + border, root_bounds.y + border, root_bounds.width - 2 * border,
                         root_bounds.height - 2 * border},
                        std::clamp(radius - border, 0.0F,
                                   .5F * std::min(root_bounds.width - 2 * border, root_bounds.height - 2 * border))};
                    effect.geometry.kind = graphics::RoundedEffectKind::outline;
                    effect.geometry.outline_width = std::max(0.001F, border);
                    effect.material.opacity = border > 0 ? 1.0F : 0.0F;
                } else if (layer == input_border_layer && state->variant == InputVariant::Underlined) {
                    if (border > 0) {
                        effect = graphics::make_bottom_border_effect(root_bounds, border, presentation.colors[1],
                                                                     graphics::EffectClip{1, clip});
                    } else {
                        effect.material.opacity = 0;
                    }
                } else if (layer == input_border_layer && state->variant == InputVariant::Filled) {
                    effect.geometry.shape = {
                        {root_bounds.x + border, root_bounds.y + border, root_bounds.width - 2 * border,
                         root_bounds.height - 2 * border},
                        std::clamp(radius - border, 0.0F,
                                   0.5F * std::min(root_bounds.width - 2 * border, root_bounds.height - 2 * border))};
                    effect.geometry.kind = graphics::RoundedEffectKind::outline;
                    effect.geometry.outline_width = std::max(0.001F, border);
                    effect.material.opacity = border > 0 ? 1.0F : 0.0F;
                }
                if (outer || inner) {
                    const auto slot = outer ? layer : layer - input_inset_shadow_layer;
                    const auto source = input_shadow_layer_capacity - 1 - slot;
                    if (source < visual.shadow->size()) {
                        const auto& shadow = (*visual.shadow)[source];
                        if ((shadow.kind == ShadowKind::outer) == outer) {
                            const auto shadow_clip = graphics::EffectClip{1, outer ? decoration_clip : clip};
                            if (outer && outlined && shadow.blur == 0 && shadow.spread > 0) {
                                const bool opaque =
                                    presentation.colors[0].alpha() == 1 && next_container.inherited_opacity == 1;
                                effect = graphics::make_exterior_shadow_effect(
                                    effect.geometry.shape, shadow, {}, shadow_clip, opaque,
                                    graphics::RoundedShadowFilter::device_box);
                            } else {
                                effect = graphics::make_shadow_effect(effect.geometry.shape, shadow, {}, shadow_clip);
                            }
                            effect.material.color = shadow_colors[source];
                            effect.material.opacity = presentation.shadow_opacity;
                        }
                    }
                } else if (layer == input_focus_layer) {
                    // A -lineWidth CSS outline offset is an inset shape whose
                    // positive outline reaches lineWidthFocus outside that shape.
                    const float focus_inset = state->variant == InputVariant::Borderless ? border : 0.0F;
                    effect.geometry.shape = {{root_bounds.x + focus_inset, root_bounds.y + focus_inset,
                                              root_bounds.width - 2 * focus_inset,
                                              root_bounds.height - 2 * focus_inset},
                                             std::clamp(radius - focus_inset, 0.0F,
                                                        0.5F * std::min(root_bounds.width - 2 * focus_inset,
                                                                        root_bounds.height - 2 * focus_inset))};
                    effect.geometry.kind = graphics::RoundedEffectKind::outline;
                    effect.geometry.outline_width = std::max(0.001F, tokens.focus_width);
                    effect.geometry.outline_offset = 0;
                    effect.material.color = visual.border;
                    effect.material.opacity = state->variant == InputVariant::Borderless && state->focus_visible &&
                                                      !state->disabled && tokens.focus_width > 0
                                                  ? 1.0F
                                                  : 0.0F;
                }
                effect.material.opacity *= next_container.inherited_opacity;
                std::array<graphics::RoundedEffectInstance, 4> corners;
                if (state->compact) {
                    if (outer || inner) {
                        const ShadowLayer shadow{effect.geometry.kind == graphics::RoundedEffectKind::inset_shadow
                                                     ? ShadowKind::inset
                                                     : ShadowKind::outer,
                                                 effect.geometry.offset, effect.geometry.blur, effect.geometry.spread,
                                                 effect.material.color};
                        corners = graphics::make_corner_shadow_effects(effect.geometry.shape, state->compact->corners,
                                                                       shadow, {}, effect.geometry.ancestor_clip);
                        for (auto& corner : corners) {
                            corner.material = effect.material;
                        }
                    } else if (effect.geometry.kind == graphics::RoundedEffectKind::outline) {
                        corners = graphics::make_corner_outline_effects(
                            effect.geometry.shape, state->compact->corners, effect.geometry.outline_width,
                            effect.geometry.outline_offset, effect.material.color, effect.material.opacity, {},
                            effect.geometry.ancestor_clip);
                    } else {
                        corners = graphics::make_corner_fill_effects(effect.geometry.shape, state->compact->corners,
                                                                     effect.material.color, effect.material.opacity, {},
                                                                     effect.geometry.ancestor_clip);
                    }
                }
                for (std::size_t corner = 0; corner < stride; ++corner) {
                    const auto& candidate = state->compact ? corners[corner] : effect;
                    const auto id = state->container_effects[layer * stride + corner];
                    static_cast<void>(host_->rounded_effects().update_geometry(id, candidate.geometry));
                    static_cast<void>(host_->rounded_effects().update_material(id, candidate.material));
                }
            }
            state->container_presentation = next_container;
        }
        const auto foreground = channels(presentation.colors[2]);
        const auto selection_color = presentation.colors[6];
        state->selection_quads.clear();
        state->overlay_quads.clear();
        state->selected_clips.clear();
        const auto coverage_rect = [&](const text::TextCoverageSegment& piece) {
            return runtime::Rect{
                viewport.x + piece.x - state->geometry.scroll_offset,
                viewport.y + (state->textarea ? static_cast<float>(piece.line) * state->typography.line_height : 0) -
                    state->geometry.vertical_scroll,
                piece.width, state->textarea ? state->typography.line_height : viewport.height};
        };
        const bool selection_visible = state->focused && !state->disabled && !display.placeholder;
        check(state->carets.visit_coverage(
            display.selection.begin(), display.selection.end(), state->carets.revision(), [&](const auto& piece) {
                const auto selected = graphics::intersect_effect_bounds(state->geometry.clip, coverage_rect(piece));
                state->selected_clips.push_back(
                    {piece.line, display.selection.begin(), display.selection.end(), selected});
                if (selected.width > 0 && selected.height > 0 && selection_visible) {
                    state->selection_quads.push_back(clipped_quad(selected, state->geometry.clip, window,
                                                                  {selection_color.red(), selection_color.green(),
                                                                   selection_color.blue(), selection_color.alpha()},
                                                                  1));
                }
            }));
        // Paragraph separators have no glyph width, but selected blank lines
        // still need visible background coverage.
        if (state->textarea && selection_visible) {
            for (std::size_t line = 0; line + 1 < state->carets.line_count(); ++line) {
                const auto bytes = state->carets.line_bytes(line, state->carets.revision()).value();
                const auto next = state->carets.line_bytes(line + 1, state->carets.revision()).value();
                if (next.first > bytes.second && display.selection.begin() <= bytes.second &&
                    display.selection.end() > bytes.second) {
                    const auto stop =
                        state->carets.at(bytes.second, state->carets.revision(), text::TextCaretAffinity::Upstream)
                            .value();
                    const text::TextCoverageSegment marker{line, stop.x,
                                                           std::max(thickness, state->typography.font_size * .5F)};
                    state->selection_quads.push_back(clipped_quad(coverage_rect(marker), state->geometry.clip, window,
                                                                  {selection_color.red(), selection_color.green(),
                                                                   selection_color.blue(), selection_color.alpha()},
                                                                  1));
                }
            }
        }
        if (display.composing) {
            check(state->carets.visit_coverage(display.composition.begin(), display.composition.end(),
                                               state->carets.revision(), [&](const auto& piece) {
                                                   auto underline = coverage_rect(piece);
                                                   underline.y += std::max(0.0F, underline.height - thickness);
                                                   underline.height = std::min(thickness, underline.height);
                                                   underline = graphics::intersect_effect_bounds(state->geometry.clip,
                                                                                                 underline);
                                                   if (underline.width > 0 && underline.height > 0) {
                                                       state->overlay_quads.push_back(clipped_quad(
                                                           underline, state->geometry.clip, window, foreground, 1));
                                                   }
                                               }));
        }
        if (!state->textarea && state->selection_quads.empty()) {
            state->selection_quads.push_back(clipped_quad({}, state->geometry.clip, window, {}, 0));
        }
        if (!state->textarea && state->overlay_quads.empty()) {
            state->overlay_quads.push_back(
                clipped_quad(state->geometry.underline, state->geometry.clip, window, foreground, 0));
        }
        state->caret_surface_offset = state->overlay_quads.size();
        state->overlay_quads.push_back(
            clipped_quad(state->geometry.caret, state->geometry.clip, window, channels(presentation.colors[4]),
                         state->focused && !state->disabled && !state->read_only &&
                                 host_->focus().state().window_active && state->caret_blink.visible()
                             ? 1.0F
                             : 0.0F));
        if (state->textarea) {
            auto& area = *state->textarea;
            if (area.resize != TextAreaResize::None && !area.auto_size.enabled && !state->disabled) {
                const auto grip_color = channels(tokens.colors.border);
                for (int diagonal = 0; diagonal < 3; ++diagonal) {
                    for (int point = 0; point <= diagonal; ++point) {
                        const auto gx = root_bounds.x + root_bounds.width - 3 - static_cast<float>(point) * 3;
                        const auto gy =
                            root_bounds.y + root_bounds.height - 3 - static_cast<float>(diagonal - point) * 3;
                        state->overlay_quads.push_back(clipped_quad({gx, gy, 1.5F, 1.5F}, clip, window, grip_color, 1));
                    }
                }
            }
        }
        const auto inherited_opacity = host_->nodes().content_opacity(mounted.node);
        for (auto& quad : state->selection_quads) {
            quad.opacity *= inherited_opacity;
        }
        for (auto& quad : state->overlay_quads) {
            quad.opacity *= inherited_opacity;
        }
        static_cast<void>(host_->surfaces().update_content_range(state->selection_surface, state->selection_quads));
        static_cast<void>(host_->surfaces().update_content_range(state->overlay_surface, state->overlay_quads));
        static_cast<void>(text_scene.set_coverage_clips(state->selected_scene, state->selected_clips));
        text_scene.set_color(state->text_scene, foreground);
        text_scene.set_color(state->selected_scene, channels(presentation.colors[7]));
        text_scene.set_color(state->placeholder_scene, channels(presentation.colors[5]));
        const bool glyph_selection_visible = selection_visible && display.selection.begin() != display.selection.end();
        text_scene.set_opacity(state->text_scene, display.placeholder ? 0.0F : 1.0F);
        text_scene.set_opacity(state->selected_scene, glyph_selection_visible ? 1.0F : 0.0F);
        text_scene.set_opacity(state->placeholder_scene, display.placeholder ? 1.0F : 0.0F);
        const auto& viewport_node = host_->nodes().require(state->viewport);
        graphics::GlyphPlacement placement{
            {viewport_node.bounds.x + inline_alignment, viewport_node.bounds.y}, window, state->geometry.clip};
        const auto scene_started =
            sync_profiling_enabled_ ? std::chrono::steady_clock::now() : std::chrono::steady_clock::time_point{};
        for (const auto id : {state->text_scene, state->selected_scene, state->placeholder_scene}) {
            static_cast<void>(
                text_scene.set_content_opacity(id, inherited_opacity * host_->nodes().paint_opacity(mounted.node)));
            const bool visible = id == state->text_scene       ? !display.placeholder
                                 : id == state->selected_scene ? glyph_selection_visible
                                                               : display.placeholder;
            if (!visible || state->geometry.clip.width <= 0.0F || state->geometry.clip.height <= 0.0F) {
                static_cast<void>(text_scene.synchronize_culled(id));
                continue;
            }
            if (sync_profiling_enabled_) {
                ++sync_profile_.text_scene_calls;
            }
            auto layer_placement = placement;
            // Alignment contributes to the glyph origin and its raster phase.
            // Scrolling is a separate whole-pixel translation.
            layer_placement.translation_pixels = text_scene.set_phase_preserving_scroll_translation(
                id, viewport_node.translation,
                {-state->geometry.scroll_offset - inline_alignment, -state->geometry.vertical_scroll});
            if (!text_scene.synchronize(id, layer_placement)) {
                throw std::runtime_error("Input glyph synchronization failed");
            }
        }
        record_phase(scene_started, sync_profile_.text_scene_nanoseconds);
        if (const auto compact = state->compact_context.lock()) {
            compact->publish_seams();
        }
    }
    record_phase(profile_started, sync_profile_.total_nanoseconds);
    if (resize_notifications) {
        for (const auto& notification : *resize_notifications) {
            if (host_->components().contains(notification.component) &&
                host_->components().branch_active(notification.component)) {
                notification.callback(notification.size);
            }
        }
    }
}

bool InputComponentHost::synchronize_auxiliary_fragments() {
    bool changed{};
    for (const auto& mounted : mounted_) {
        auto* state = host_->components().state<InputState>(mounted.component);
        if (!state || !state->active || !host_->components().branch_active(mounted.component)) {
            continue;
        }
        std::array<graphics::SceneDrawCommand, input_effect_layer_count * 4> container;
        std::size_t count{};
        const auto stride = state->compact ? 4U : 1U;
        const bool fill_before_border = state->variant == InputVariant::Filled ||
                                        state->variant == InputVariant::Underlined ||
                                        (state->variant == InputVariant::Outlined && !state->compact);
        for (std::size_t layer = 0; layer < input_effect_layer_count; ++layer) {
            const auto paint_layer = fill_before_border && layer == input_border_layer       ? input_background_layer
                                     : fill_before_border && layer == input_background_layer ? input_border_layer
                                                                                             : layer;
            for (std::size_t corner = 0; corner < stride; ++corner) {
                const auto effect = state->container_effects[paint_layer * stride + corner];
                if (const auto index = host_->rounded_effects().packed_index(effect)) {
                    container[count++] = {graphics::SceneDrawKind::rounded_effect, *index, 1};
                }
            }
        }
        const auto commands = std::span{container}.first(count);
        if (!std::ranges::equal(commands, state->container_commands) ||
            state->container_clip != state->next_container_clip) {
            host_->scene_composer().set_fragment(state->container_fragment, commands, mounted.interaction,
                                                 state->next_container_clip);
            state->container_commands.assign(commands.begin(), commands.end());
            state->container_clip = state->next_container_clip;
            changed = true;
        }
        if (!state->published_paint) {
            state->published_paint.emplace();
        }
        auto& paint = *state->published_paint;
        paint.owner = mounted.component;
        paint.editor = mounted.editor;
        paint.status = InputPaintStatus::published;
        paint.container_fragment = state->container_fragment;
        paint.selection_surface = state->selection_surface;
        paint.overlay_surface = state->overlay_surface;
        paint.caret_surface_offset = state->caret_surface_offset;
        paint.fragment_clip = state->container_clip;
        const auto binding = host_->scene_composer().paint_snapshot(state->container_fragment);
        paint.publication_revision = binding ? binding->publication_revision : 0;
        paint.commands = state->container_commands;
        paint.layers.clear();
        paint.layers.reserve(state->container_effects.size());
        for (std::size_t layer = 0; layer < input_effect_layer_count; ++layer) {
            const auto role = layer < input_shadow_layer_capacity ? InputPaintLayerRole::outer_shadow
                              : layer == input_border_layer       ? InputPaintLayerRole::border
                              : layer == input_background_layer   ? InputPaintLayerRole::background
                              : layer < input_focus_layer         ? InputPaintLayerRole::inset_shadow
                                                                  : InputPaintLayerRole::focus;
            for (std::size_t corner = 0; corner < stride; ++corner) {
                InputPaintLayerSnapshot item;
                item.primitive = state->container_effects[layer * stride + corner];
                item.role = role;
                item.corner = corner;
                item.exists = host_->rounded_effects().contains(item.primitive);
                if (item.exists) {
                    item.retained = host_->rounded_effects().at(item.primitive);
                    item.packed_index = host_->rounded_effects().packed_index(item.primitive);
                    item.in_fragment =
                        item.packed_index && std::ranges::any_of(state->container_commands, [&](const auto& command) {
                            return command.kind == graphics::SceneDrawKind::rounded_effect &&
                                   command.first_instance <= *item.packed_index &&
                                   *item.packed_index - command.first_instance < command.instance_count;
                        });
                    if (item.in_fragment) {
                        for (std::size_t ordinal = 0; ordinal < state->container_commands.size(); ++ordinal) {
                            const auto& command = state->container_commands[ordinal];
                            if (command.kind == graphics::SceneDrawKind::rounded_effect &&
                                command.first_instance <= *item.packed_index &&
                                *item.packed_index - command.first_instance < command.instance_count) {
                                item.command_ordinal = ordinal;
                                break;
                            }
                        }
                    }
                    const auto& material = item.retained->material;
                    item.hidden = !material.visible || material.opacity <= 0 || material.color.alpha() <= 0;
                    // The compacted store excludes off-window and clipped
                    // visuals; hidden and absent remain distinct observations.
                    item.clipped = !item.hidden && !item.packed_index;
                }
                paint.layers.push_back(std::move(item));
            }
        }
        auto& pending = state->pending_text_commands;
        pending.clear();
        for (const auto id : {state->text_scene, state->selected_scene, state->placeholder_scene}) {
            for (const auto& range : host_->text().scene_service().primitive(id).draw_ranges) {
                pending.push_back(
                    {graphics::SceneDrawKind::glyph, range.instances.first, range.instances.count, range.atlas_page});
            }
        }
        if (state->reserve_borderless_frame) {
            host_->scene_composer().set_fragment_opacity_group(state->text_fragment,
                                                               state->embedded_value_opacity.value_or(1.0F));
        }
        if (pending == state->text_commands) {
            continue;
        }
        host_->scene_composer().set_fragment(state->text_fragment, pending);
        state->text_commands.swap(pending);
        changed = true;
    }
    return changed;
}

InputNumberValue InputComponentHost::number_value(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state || !state->number) {
        throw std::out_of_range("InputNumber component is stale");
    }
    return std::get<InputNumberValue>(state->number->model.value());
}

std::array<runtime::ComponentId, 2> InputComponentHost::number_actions(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state || !state->number) {
        throw std::out_of_range("InputNumber component is stale");
    }
    return state->number->actions.buttons;
}

void InputComponentHost::localize_number(runtime::ComponentId component, StatisticLocale locale) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->number || !host_->components().scope(component).active()) {
        return;
    }
    auto& number = *state->number;
    if (number.locale == locale && number.edit_locale == locale) {
        return;
    }
    number.locale = std::move(locale);
    const auto revision = ++number.revision;
    auto& editor = editors_.require(state->mounted.editor);
    const auto selection = editor.selection();
    if (number.format_frozen || number.edited || editor.composition().active ||
        (state->focused && selection.anchor != selection.caret)) {
        number.format_frozen = true;
        return;
    }
    number.edit_locale = number.locale;
    // Locale defaults never invoke an explicit presentation callback.
    if (number.config->formatter && !number.config->separator) {
        return;
    }
    const auto formatted = format_number(number, false, {});
    state = host_->components().state<InputState>(component);
    if (!state || !state->number || state->number->revision != revision) {
        return;
    }
    auto& live_editor = editors_.require(state->mounted.editor);
    const auto result = live_editor.reformat(formatted.bytes());
    check(result);
    if (result.value_changed) {
        update_text(component, false);
    }
}

void InputComponentHost::refresh_number(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->number || !host_->components().scope(component).active()) {
        return;
    }
    auto& number = *state->number;
    const auto* editor = editors_.find(state->mounted.editor);
    number.composition_active = editor && editor->composition().active;
    const bool editable =
        state->active && !state->disabled && !state->read_only && editor && !number.composition_active;
    const auto& theme = host_->components().theme_scope(component)->snapshot();
    const auto& tokens = theme.input_number();
    const auto height = std::max(0.0F, state->layout.control_height - 2 * state->layout.border_width);
    const bool spinner = number.mode == InputNumberMode::Spinner;
    const auto enabled =
        std::array{editable && number.model.stepped(InputNumberStepDirection::Up) != number.model.value(),
                   editable && number.model.stepped(InputNumberStepDirection::Down) != number.model.value()};
    const bool visible = number.controls && !state->disabled && !state->read_only;
    const auto radius =
        state->variant == InputVariant::Underlined ? 0 : derive_input_tokens(theme).size(state->size).border_radius;
    configure_input_number_actions(*host_, number.actions, tokens, height, theme.seed().line_width, radius, visible,
                                   enabled, state->variant, spinner);
    configure_input_number_actions(*host_, number.spinner_up, tokens, height, theme.seed().line_width, radius,
                                   visible && spinner, enabled, state->variant, true);
    configure_input_number_actions(*host_, number.spinner_down, tokens, height, theme.seed().line_width, radius,
                                   visible && spinner, enabled, state->variant, true);
    if (host_->components().contains(number.actions.group)) {
        auto& node = host_->nodes().require(host_->components().root(number.actions.group));
        if (node.out_of_flow != spinner) {
            node.out_of_flow = spinner;
            invalidate(component, text_dirty | runtime::DirtyFlags::HitTest);
        }
    }
    const bool prefix = number.custom_prefix || (visible && spinner);
    if (state->layout.prefix != prefix) {
        state->layout.prefix = prefix;
        invalidate(component, text_dirty | runtime::DirtyFlags::HitTest);
    }
}

void InputComponentHost::publish_number(runtime::ComponentId component, NumberValue candidate) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->number) {
        return;
    }
    auto& number = *state->number;
    if (number.model.value() == candidate) {
        refresh_number(component);
        return;
    }
    number.model.accept(candidate);
    ++number.revision;
    number.emitted = candidate;
    const auto cleanup = number.failure_cleanup;
    auto callback = number.config->on_change;
    auto exact_callback = number.config->string_change;
    refresh_number(component);
    if (const auto* v = std::get_if<InputNumberValue>(&candidate)) {
        if (callback) {
            number_callback(cleanup, [&] { callback(*v); });
        }
    } else if (exact_callback) {
        number_callback(cleanup, [&] { exact_callback(std::get<InputNumberStringValue>(candidate)); });
    }
}

input::TextEditResult InputComponentHost::replace_range(runtime::ComponentId component, input::TextSelection range,
                                                        StringView text) {
    const auto* state = host_->components().state<InputState>(component);
    if (!state || !state->active || !host_->interactions().component_active(component)) {
        return {input::TextEditError::stale_owner};
    }
    const auto owner = state->mounted.editor;
    const auto result = editors_.require(owner).replace_range(range, text.bytes());
    if (result && editors_.find(owner)) {
        update_caret(component, true);
        update_text(component, false);
        if (result.value_changed) {
            notify_change(owner);
        }
    }
    return result;
}

void InputComponentHost::synchronize_editor_geometry(runtime::ComponentId component, runtime::Size window,
                                                     runtime::Rect clip) {
    synchronize_input_geometry(window, clip, component);
}

void InputComponentHost::configure_form_reset(runtime::ComponentId component, std::function<void()> callback) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::invalid_argument("Form reset owner requires a mounted Input");
    }
    state->on_owner_form_reset = std::move(callback);
}

bool InputComponentHost::reset_form_draft(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !host_->components().scope(component).active()) {
        return false;
    }
    const auto editor = state->mounted.editor;
    if (editors_.require(editor).composition().active) {
        static_cast<void>(sessions_.cancel_composition());
    }
    state = host_->components().state<InputState>(component);
    if (!state || state->mounted.editor != editor || !host_->components().scope(component).active()) {
        return false;
    }
    const auto owner_reset = state->on_owner_form_reset;
    if (owner_reset) {
        owner_reset();
    }
    state = host_->components().state<InputState>(component);
    if (!state || state->mounted.editor != editor || !host_->components().scope(component).active()) {
        return false;
    }
    if (state->number) {
        auto& number = *state->number;
        number.edited = false;
        number.format_frozen = false;
        number.edit_locale = number.locale;
        number.emitted.reset();
        if (number.config->value) {
            number.model.reconcile(read_prop(*number.config->value));
        }
        const auto revision = ++number.revision;
        const auto formatted = format_number(number, false, {});
        state = host_->components().state<InputState>(component);
        if (!state || !state->number || state->number->revision != revision) {
            return false;
        }
        check(editors_.require(state->mounted.editor).reconcile(formatted.bytes()).edit);
        refresh_number(component);
    }
    if (!state->number && state->authoritative_value) {
        const auto value = read_prop(*state->authoritative_value);
        check(editors_.require(state->mounted.editor).reconcile(value.bytes()).edit);
    }
    update_text(component);
    return true;
}

bool InputComponentHost::focused(runtime::ComponentId component) const {
    const auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::out_of_range("Input focus owner is stale");
    }
    return state->focused;
}

std::pair<std::function<bool(const FormFocusContext&)>, std::function<void()>>
capture_form_input(const InputRef& reference) {
    if (!reference.state_ || !reference.state_->binding) {
        return {};
    }
    reference.state_->ensure_owner();
    const auto binding = reference.state_->binding;
    const auto generation = reference.state_->generation;
    const auto weak = std::weak_ptr{reference.state_};
    return {[weak, binding, generation](const FormFocusContext& context) {
                const auto state = weak.lock();
                if (!state || state->binding != binding || state->generation != generation) {
                    return false;
                }
                state->ensure_owner();
                const auto callback = state->form_focus;
                return callback && callback(context);
            },
            [weak, binding, generation] {
                const auto state = weak.lock();
                if (state && state->binding == binding && state->generation == generation) {
                    state->ensure_owner();
                    const auto callback = state->reset_form_draft;
                    if (callback) {
                        static_cast<void>(callback());
                    }
                }
            }};
}

std::function<std::optional<FormControlGeometry>(const FormFocusContext&)>
capture_form_input_geometry(const InputRef& reference) {
    if (!reference.state_ || !reference.state_->binding) {
        return {};
    }
    reference.state_->ensure_owner();
    return [weak = std::weak_ptr{reference.state_}, binding = reference.state_->binding,
            generation =
                reference.state_->generation](const FormFocusContext& context) -> std::optional<FormControlGeometry> {
        const auto state = weak.lock();
        if (!state || state->binding != binding || state->generation != generation) {
            return {};
        }
        state->ensure_owner();
        return state->form_geometry ? state->form_geometry(context) : std::nullopt;
    };
}

FormNativeControl capture_form_native_input(const InputRef& reference) {
    if (!reference.state_ || !reference.state_->binding) {
        return {};
    }
    reference.state_->ensure_owner();
    const auto binding = reference.state_->binding;
    const auto generation = reference.state_->generation;
    const auto window = reference.state_->form_window;
    const auto weak = std::weak_ptr{reference.state_};
    const auto current = [weak, binding, generation, window] {
        const auto state = weak.lock();
        return state && state->owner == std::this_thread::get_id() && state->binding == binding &&
               state->generation == generation && window && state->form_window == window;
    };
    auto callbacks = capture_form_input(reference);
    return {window,
            *binding,
            generation,
            reference.state_->form_enter_capable,
            current,
            capture_form_input_geometry(reference),
            std::move(callbacks.first),
            std::move(callbacks.second),
            [weak, current](std::function<void()> cleanup) {
                if (!current()) {
                    return false;
                }
                const auto state = weak.lock();
                if (state->form_connection_cleanup) {
                    return false;
                }
                state->form_connection_cleanup = std::move(cleanup);
                return true;
            }};
}

void InputComponentHost::finish_number(runtime::ComponentId component) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->number || !host_->components().scope(component).active()) {
        return;
    }
    auto& number = *state->number;
    const auto edit_generation = number.edit_generation;
    auto& editor = editors_.require(state->mounted.editor);
    if (editor.composition().active) {
        return;
    }
    if (number.edited && !state->disabled && !state->read_only && state->active) {
        const auto revision = number.revision;
        const auto candidate = parse_number(number, String::from_utf8(editor.value()).value(), true);
        // A complete value already proposed while typing must not emit twice
        // merely because a controlled owner refused it.
        state = host_->components().state<InputState>(component);
        if (!state || !state->number || state->number->revision != revision) {
            return;
        }
        if (candidate && (!state->number->emitted || *state->number->emitted != *candidate)) {
            publish_number(component, *candidate);
        }
    }
    state = host_->components().state<InputState>(component);
    if (!state || !state->number || state->number->edit_generation != edit_generation) {
        return;
    }
    auto& current = *state->number;
    current.edited = false;
    current.format_frozen = false;
    current.edit_locale = current.locale;
    current.emitted.reset();
    const auto revision = ++current.revision;
    const auto formatted = format_number(current, false, {});
    state = host_->components().state<InputState>(component);
    if (!state || !state->number || state->number->revision != revision) {
        return;
    }
    check(editors_.require(state->mounted.editor).reconcile(formatted.bytes()).edit);
    update_text(component);
    refresh_number(component);
}

void InputComponentHost::step_number(runtime::ComponentId component, InputNumberStepDirection direction,
                                     InputNumberStepSource source) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || !state->number || !state->active || state->disabled || state->read_only ||
        !host_->interactions().component_active(component) ||
        editors_.require(state->mounted.editor).composition().active) {
        return;
    }
    if (!focus(component, {})) {
        return;
    }
    state = host_->components().state<InputState>(component);
    if (!state || !state->number || state->disabled || state->read_only || !state->active || !state->focused ||
        editors_.require(state->mounted.editor).composition().active) {
        return;
    }
    const auto candidate = state->number->model.stepped(direction);
    if (candidate == state->number->model.value()) {
        return;
    }
    const auto options = state->number->model.options();
    const auto offset = options.numeric.step;
    auto exact_callback = state->number->config->string_step;
    const auto cleanup = state->number->failure_cleanup;
    auto callback = state->number->config->on_step;
    const auto edit_generation = state->number->edit_generation;
    publish_number(component, candidate);
    state = host_->components().state<InputState>(component);
    if (!state || !state->number || state->number->edit_generation != edit_generation) {
        return;
    }
    state->number->edited = false;
    state->number->format_frozen = false;
    state->number->edit_locale = state->number->locale;
    state->number->emitted.reset();
    const auto revision = ++state->number->revision;
    const auto formatted = format_number(*state->number, false, {});
    state = host_->components().state<InputState>(component);
    if (!state || !state->number || state->number->revision != revision) {
        return;
    }
    check(editors_.require(state->mounted.editor).reconcile(formatted.bytes()).edit);
    update_text(component);
    refresh_number(component);
    if (const auto* v = std::get_if<InputNumberStringValue>(&candidate); v && *v) {
        if (exact_callback) {
            number_callback(cleanup, [&] { exact_callback(**v, {options.step, direction, source}); });
        }
    } else if (callback) {
        number_callback(cleanup,
                        [&] { callback(*std::get<InputNumberValue>(candidate), {offset, direction, source}); });
    }
}

void InputComponentHost::notify_change(input::TextInputOwnerId editor_id) {
    const auto found = std::find_if(mounted_.begin(), mounted_.end(),
                                    [editor_id](const auto& value) { return value.editor == editor_id; });
    if (found == mounted_.end()) {
        return;
    }
    const auto component = found->component;
    auto* state = host_->components().state<InputState>(component);
    auto* editor = editors_.find(editor_id);
    if (!state || !editor) {
        return;
    }
    // Own both callback and value across synchronous Signal echoes or self-unmount.
    auto callback = state->on_change;
    auto value = String::from_utf8(editor->value()).value();
    check(editor->note_emitted_value());
    const auto proposed_revision = editor->revision();
    // A rejected empty edit must leave the existing clear action eligible and focused.
    const bool defer_clear =
        callback && !state->number && state->authoritative_value && value.empty() && state->clear_visible.get();
    if (!defer_clear) {
        update_text(component);
    }
    if (state->number) {
        state->number->edited = true;
        state->number->format_frozen = true;
        const auto edit_generation = ++state->number->edit_generation;
        const auto revision = ++state->number->revision;
        const auto on_input = state->number->config->on_input;
        const auto candidate = parse_number(*state->number, value);
        state = host_->components().state<InputState>(component);
        if (!state || !state->number || state->number->revision != revision) {
            return;
        }
        if (candidate) {
            publish_number(component, *candidate);
        } else {
            refresh_number(component);
        }
        state = host_->components().state<InputState>(component);
        if (state && state->number && state->number->edit_generation != edit_generation) {
            return;
        }
        if (state && state->number && state->number->config->formatter) {
            const auto format_revision = state->number->revision;
            const auto formatted = format_number(*state->number, true, value);
            state = host_->components().state<InputState>(component);
            if (state && state->number && state->number->revision == format_revision) {
                check(editors_.require(state->mounted.editor).reconcile(formatted.bytes()).edit);
                update_text(component);
            }
        }
        if (on_input && host_->components().contains(component)) {
            const auto cleanup = host_->components().state<InputState>(component)->number->failure_cleanup;
            number_callback(cleanup, [&] { on_input(value); });
        }
        return;
    }
    if (callback && host_->components().state<InputState>(component) && editors_.find(editor_id)) {
        try {
            callback(std::move(value));
        } catch (...) {
            if (defer_clear) {
                update_text(component);
            }
            throw;
        }
        state = host_->components().state<InputState>(component);
        editor = editors_.find(editor_id);
        if (!state || !editor || editor->revision() != proposed_revision || !state->authoritative_value) {
            return;
        }
        const auto authority = *state->authoritative_value;
        String accepted;
        run_untracked([&] { accepted = read_prop(authority); });
        editor = editors_.find(editor_id);
        if (!editor || editor->revision() != proposed_revision) {
            return;
        }
        const auto settled = editor->reconcile(accepted.bytes());
        check(settled.edit);
        if (settled.edit.value_changed || defer_clear) {
            update_text(component);
        }
    }
}

void InputComponentHost::notify_otp_edit(input::TextInputOwnerId editor_id, bool succeeded) {
    const auto found = std::ranges::find(mounted_, editor_id, &MountedInputComponent::editor);
    if (found == mounted_.end()) {
        return;
    }
    const auto* state = host_->components().state<InputState>(found->component);
    if (state && state->otp) {
        auto callback = succeeded ? state->otp->committed : state->otp->aborted;
        if (callback) {
            callback();
        }
    }
}

input::TextEditResult InputComponentHost::dispatch(const input::TextCommitted& event) {
    auto result = sessions_.dispatch(event);
    notify_otp_edit(event.session.owner, bool(result));
    if (result) {
        for (const auto& mounted : mounted_) {
            if (mounted.editor == event.session.owner) {
                update_caret(mounted.component, true);
            }
        }
    }
    if (result.value_changed) {
        notify_change(event.session.owner);
    } else if (result) {
        for (const auto& mounted : mounted_) {
            if (mounted.editor == event.session.owner) {
                update_text(mounted.component, false);
            }
        }
    }
    return result;
}

input::TextEditResult InputComponentHost::dispatch(const input::CompositionChanged& event) {
    auto result = sessions_.dispatch(event);
    if (result) {
        for (const auto& mounted : mounted_) {
            if (mounted.editor == event.session.owner) {
                update_caret(mounted.component, true);
                update_text(mounted.component, false);
            }
        }
    }
    return result;
}

input::TextEditResult InputComponentHost::dispatch(const input::CandidatesChanged& event) {
    return sessions_.dispatch(event);
}

void InputComponentHost::set_active(runtime::ComponentId component, bool active) {
    auto* state = host_->components().state<InputState>(component);
    if (!state || state->active == active) {
        return;
    }
    state->active = active;
    // Hiding clears effect visibility; reactivation must republish the shell
    // even when its geometry and presentation are otherwise unchanged.
    state->container_presentation.reset();
    host_->components().set_branch_active(component, active);
    editors_.require(state->mounted.editor).set_eligibility(state->disabled || !active, state->read_only);
    static_cast<void>(host_->interactions().set_eligible(state->mounted.interaction, active && !state->disabled));
    if (!active) {
        if (state->number) {
            cancel_input_number_actions(*host_, state->number->actions);
            cancel_input_number_actions(*host_, state->number->spinner_up);
            cancel_input_number_actions(*host_, state->number->spinner_down);
        }
        host_->pointer().cancel_interaction(state->mounted.interaction);
        host_->focus().cancel_interaction(state->mounted.interaction);
        state = host_->components().state<InputState>(component);
        if (!state) {
            return;
        }
        if (sessions_.active().owner == state->mounted.editor) {
            static_cast<void>(sessions_.blur());
        }
        state->focused = false;
        state->caret_blink.stop();
        state->selecting_pointer.reset();
        state->hovering_pointers = 0;
        for (auto effect : state->container_effects) {
            auto material = host_->rounded_effects().at(effect).material;
            material.visible = false;
            static_cast<void>(host_->rounded_effects().update_material(effect, material));
        }
    }
    host_->mark_scene_structure_dirty();
    invalidate(component, text_dirty | runtime::DirtyFlags::HitTest);
}

void InputComponentHost::configure_typography_editor(runtime::ComponentId component,
                                                     Prop<runtime::SemanticTypography> typography, Prop<bool> active,
                                                     std::function<void(String)> commit, std::function<void()> cancel,
                                                     std::function<void(String)> blur) {
    auto* state = host_->components().state<InputState>(component);
    if (!state) {
        throw std::invalid_argument("typography editor requires a mounted Input");
    }
    state->on_internal_commit = std::move(commit);
    state->on_internal_cancel = std::move(cancel);
    state->on_internal_blur = std::move(blur);
    auto& scope = host_->components().scope(component);
    static_cast<void>(connect_prop(scope, typography, [this, component](runtime::SemanticTypography value) {
        if (auto* state = host_->components().state<InputState>(component)) {
            state->inherited_typography = value;
            update_theme(component);
        }
    }));
    static_cast<void>(connect_prop(scope, active, [this, component](bool value) { set_active(component, value); }));
}

void InputComponentHost::submit(runtime::ComponentId component) {
    const auto* state = host_->components().state<InputState>(component);
    if (!state || !state->active || state->disabled || state->read_only) {
        return;
    }
    auto& editor = editors_.require(state->mounted.editor);
    if (editor.composition().active) {
        return;
    }
    editor.break_history_merge();
    const auto form_submit = state->on_form_submit;
    if (state->number) {
        finish_number(component);
        state = host_->components().state<InputState>(component);
        if (state && state->number) {
            const auto cleanup = state->number->failure_cleanup;
            auto callback = state->number->config->on_submit;
            auto exact_callback = state->number->config->string_submit;
            const auto value = state->number->model.value();
            if (callback) {
                if (const auto* v = std::get_if<InputNumberValue>(&value)) {
                    number_callback(cleanup, [&] { callback(*v); });
                }
            }
            if (const auto* v = std::get_if<InputNumberStringValue>(&value); v && exact_callback) {
                number_callback(cleanup, [&] { exact_callback(*v); });
            }
        }
        if (host_->components().contains(component) && form_submit) {
            form_submit();
        }
        return;
    }
    auto callback = state->on_internal_commit ? state->on_internal_commit : state->on_submit;
    if (callback) {
        auto value = String::from_utf8(editor.value()).value();
        callback(std::move(value));
    }
    if (host_->components().contains(component) && form_submit) {
        form_submit();
    }
}
} // namespace ryn::detail

namespace ryn {
InputRef::InputRef() : state_(std::make_shared<detail::InputRefState>()) {}

bool InputRef::focus(InputFocusOptions options) const {
    if (!state_) {
        return false;
    }
    state_->ensure_owner();
    const auto callback = state_->focus;
    return callback && callback(options);
}

bool InputRef::blur() const {
    if (!state_) {
        return false;
    }
    state_->ensure_owner();
    const auto callback = state_->blur;
    return callback && callback();
}

bool InputRef::select(std::size_t anchor, std::size_t caret) const {
    if (!state_) {
        return false;
    }
    state_->ensure_owner();
    const auto callback = state_->select;
    return callback && callback(anchor, caret);
}

bool InputRef::bound() const {
    if (!state_) {
        return false;
    }
    state_->ensure_owner();
    return state_->binding.has_value();
}

void Input(InputProps props, std::optional<InputPrefix> prefix, std::optional<InputSuffix> suffix) {
    detail::ConfigDefaults::apply(props);
    if (!detail::active_input_host) {
        throw std::logic_error("Input requires an active InputComponentHost");
    }
    const auto attach = detail::FormAutoControlAccess::bind(props);
    detail::InputPropsAccess::mount(*detail::active_input_host, props, prefix, suffix);
    if (attach) {
        attach();
    }
}

void InputNumber(InputNumberProps props, std::optional<InputPrefix> prefix, std::optional<InputSuffix> suffix) {
    detail::ConfigDefaults::apply(props);
    const auto attach = detail::FormAutoControlAccess::bind(props);
    detail::InputNumberPropsAccess::mount(std::move(props), std::move(prefix), std::move(suffix));
    if (attach) {
        attach();
    }
}

void TextArea(TextAreaProps props) {
    detail::ConfigDefaults::apply(props);
    const auto attach = detail::FormAutoControlAccess::bind(props);
    detail::TextAreaPropsAccess::mount(std::move(props));
    if (attach) {
        attach();
    }
}

void Password(PasswordProps props, std::optional<InputPrefix> prefix, std::optional<InputSuffix> suffix) {
    detail::ConfigDefaults::apply(props);
    detail::PasswordPropsAccess::mount(std::move(props), std::move(prefix), std::move(suffix));
}
} // namespace ryn
