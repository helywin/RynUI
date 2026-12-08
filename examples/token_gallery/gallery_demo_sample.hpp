#pragma once

#include "gallery_demo_protocol.hpp"

#include <ryn/theme.hpp>

#include <functional>
#include <memory>
#include <optional>
#include <string>
#include <set>

namespace rynui::example {

// CORE-only source counterexamples; no scenario/CLI mapping or cache publication.
enum class GalleryDemoInputFault { none, popup_placeholder, popup_label, popup_theme, popup_order, popup_owner };

struct GalleryDemoSampleContext final {
    GalleryDemoJson fixture;
    std::string sample_identity;
    std::function<void(std::string_view, bool)> factory_boundary;
    GalleryDemoJson::Array callbacks;
    GalleryDemoJson::Object consumed_props;
    std::string step{"setup"};
    std::string parent_policy{"accept"};
    std::string fault{"none"};
    GalleryDemoInputFault input_fault{};
    std::size_t popup_body_runs{};
    std::map<std::string, std::function<GalleryDemoJson()>> values;
    std::map<std::string, std::function<GalleryDemoJson()>> opens;
    std::set<std::string> controlled_values;
    std::set<std::string> controlled_opens;
    GalleryDemoJson::Object proposed;
    std::int64_t time_us{};
    std::int64_t owner_generation{};

    void callback(std::string_view target, std::string_view event, GalleryDemoJson payload);
    [[nodiscard]] bool accept(std::string_view target) const;
    void consume(std::string_view target, GalleryDemoJson props);
    void invoke(std::string_view target, std::string_view event, GalleryDemoJson payload,
                const std::function<void()>& original);
};

struct GalleryDemoSceneFault final {
    enum class Kind { clip_last_glyph, omit_icon };
    Kind kind;
    std::string_view target;
};

class GalleryDemoSampleScope final {
public:
    explicit GalleryDemoSampleScope(std::shared_ptr<GalleryDemoSampleContext> context);
    ~GalleryDemoSampleScope();
    GalleryDemoSampleScope(const GalleryDemoSampleScope&) = delete;
    GalleryDemoSampleScope& operator=(const GalleryDemoSampleScope&) = delete;

private:
    std::shared_ptr<GalleryDemoSampleContext> previous_;
};

[[nodiscard]] std::shared_ptr<GalleryDemoSampleContext> gallery_demo_sample_context();
[[nodiscard]] bool gallery_demo_fault_allowed(std::string_view fault, std::string_view scenario);
[[nodiscard]] std::optional<GalleryDemoSceneFault> gallery_demo_scene_fault(std::string_view fault);
[[nodiscard]] std::unique_ptr<ryn::ThemeProps> gallery_demo_theme_props(const GalleryDemoSampleContext* context,
                                                                        std::string_view target,
                                                                        const ryn::ThemeConfig& config);

} // namespace rynui::example
