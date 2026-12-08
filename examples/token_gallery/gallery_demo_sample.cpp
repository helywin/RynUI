#include "gallery_demo_sample.hpp"

#include <algorithm>
#include <array>
#include <stdexcept>
#include <utility>

namespace rynui::example {
namespace {
thread_local std::shared_ptr<GalleryDemoSampleContext> active;

enum class ThemeFault { none, padding, color, radius, opacity, font_size };

struct FaultBinding final {
    std::string_view id;
    std::string_view scenario;
    std::string_view target{};
    ThemeFault theme{};
    std::optional<GalleryDemoSceneFault::Kind> scene{};
};

constexpr std::string_view button_case = "antd665.button.basic-states.v1";
constexpr std::string_view input_case = "antd665.input.controlled-edit.v1";
constexpr std::array fault_bindings{
    FaultBinding{"button-padding-plus-one", button_case, "gallery.state.default", ThemeFault::padding},
    FaultBinding{"button-color-shift", button_case, "gallery.state.default", ThemeFault::color},
    FaultBinding{"button-radius-plus-two", button_case, "gallery.state.disabled", ThemeFault::radius},
    FaultBinding{"button-alpha-reduced", button_case, "gallery.state.primary", ThemeFault::opacity},
    FaultBinding{"input-font-size-plus-one", input_case, "gallery.input.controlled", ThemeFault::font_size},
    FaultBinding{"input-reject-commit", input_case},
    FaultBinding{"duplicate-callback", input_case},
    FaultBinding{"input-clip-last-glyph", input_case, "gallery.input.controlled", ThemeFault::none,
                 GalleryDemoSceneFault::Kind::clip_last_glyph},
    FaultBinding{"input-omit-formal-icon", input_case, "gallery.input.uncontrolled", ThemeFault::none,
                 GalleryDemoSceneFault::Kind::omit_icon},
};

const FaultBinding* find_fault(std::string_view id) {
    const auto found = std::ranges::find(fault_bindings, id, &FaultBinding::id);
    return found == fault_bindings.end() ? nullptr : &*found;
}
} // namespace

bool gallery_demo_fault_allowed(std::string_view fault, std::string_view scenario) {
    const auto* binding = find_fault(fault);
    return fault == "none" || (binding && binding->scenario == scenario);
}

std::optional<GalleryDemoSceneFault> gallery_demo_scene_fault(std::string_view fault) {
    const auto* binding = find_fault(fault);
    if (!binding || !binding->scene) {
        return std::nullopt;
    }
    return GalleryDemoSceneFault{*binding->scene, binding->target};
}

std::unique_ptr<ryn::ThemeProps> gallery_demo_theme_props(const GalleryDemoSampleContext* context,
                                                          std::string_view target, const ryn::ThemeConfig& config) {
    // Keep the ThemeConfig-bearing props and the injected copy off the Gallery stack.
    auto props = std::make_unique<ryn::ThemeProps>();
    const auto* binding = context ? find_fault(context->fault) : nullptr;
    if (!binding || binding->target != target || binding->theme == ThemeFault::none) {
        props->config(config);
        return props;
    }
    auto injected = std::make_unique<ryn::ThemeConfig>(config);
    const auto normal = ryn::resolve_theme(config);
    auto& button = injected->button.tokens;
    switch (binding->theme) {
    case ThemeFault::padding:
        button.padding_inline_small = ryn::dp(normal.button().padding_inline_small + 1);
        break;
    case ThemeFault::color:
        button.default_background = ryn::Color::rgba8(221, 221, 221);
        break;
    case ThemeFault::radius:
        button.border_radius = ryn::dp(normal.button().border_radius + 2);
        break;
    case ThemeFault::opacity: {
        const auto color = normal.button().primary_background;
        button.primary_background = ryn::Color{color.red(), color.green(), color.blue(), color.alpha() / 2};
        break;
    }
    case ThemeFault::font_size:
        injected->input.tokens.input_font_size = ryn::dp(normal.map().font_size + 1);
        break;
    case ThemeFault::none:
        break;
    }
    props->config(std::move(*injected));
    return props;
}

void GalleryDemoSampleContext::callback(std::string_view target, std::string_view event, GalleryDemoJson payload) {
    callbacks.emplace_back(GalleryDemoJson::Object{{"seq", static_cast<std::int64_t>(callbacks.size())},
                                                   {"step", step},
                                                   {"time_us", time_us},
                                                   {"target", target},
                                                   {"key", ""},
                                                   {"event", event},
                                                   {"payload", std::move(payload)},
                                                   {"owner_generation", owner_generation},
                                                   {"layer", "native-core-dispatch"}});
}

bool GalleryDemoSampleContext::accept(std::string_view target) const {
    return parent_policy != "reject" || (fault == "input-reject-commit" && target == "gallery.input.controlled");
}

void GalleryDemoSampleContext::consume(std::string_view target, GalleryDemoJson props) {
    consumed_props.insert_or_assign(std::string{target}, std::move(props));
}

void GalleryDemoSampleContext::invoke(std::string_view target, std::string_view event, GalleryDemoJson payload,
                                      const std::function<void()>& original) {
    const auto invoke_once = [&] {
        if (original) {
            original();
        }
        if (event == "change") {
            proposed.insert_or_assign(std::string{target}, payload);
        }
        const bool opening = event == "open-change";
        const auto& getters = opening ? opens : values;
        const auto getter = getters.find(std::string{target});
        const bool controlled = (opening ? controlled_opens : controlled_values).contains(std::string{target});
        callback(target, event,
                 GalleryDemoJson::Object{{"proposed", payload},
                                         {"committed", getter == getters.end() ? payload : getter->second()},
                                         {"accepted", event == "activate" || !controlled || accept(target)}});
    };
    invoke_once();
    if (fault == "duplicate-callback") {
        // Duplicate the actual application callback, including its state update.
        // The observer records each real invocation; it does not edit a trace.
        invoke_once();
    }
}

GalleryDemoSampleScope::GalleryDemoSampleScope(std::shared_ptr<GalleryDemoSampleContext> context)
    : previous_(std::exchange(active, std::move(context))) {}

GalleryDemoSampleScope::~GalleryDemoSampleScope() {
    active = std::move(previous_);
}

std::shared_ptr<GalleryDemoSampleContext> gallery_demo_sample_context() {
    return active;
}

} // namespace rynui::example
