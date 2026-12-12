#pragma once

#include "component/window_component_services.hpp"
#include "component/input_display.hpp"
#include <ryn/input.hpp>
#include <ryn/input_number.hpp>
#include <ryn/component_locales.hpp>
#include "component/input_number_value.hpp"

namespace ryn::detail {

inline constexpr std::size_t input_shadow_layer_capacity = ShadowList::capacity;
inline constexpr std::size_t input_border_layer = input_shadow_layer_capacity;
inline constexpr std::size_t input_background_layer = input_border_layer + 1;
inline constexpr std::size_t input_inset_shadow_layer = input_background_layer + 1;
inline constexpr std::size_t input_focus_layer = input_inset_shadow_layer + input_shadow_layer_capacity;
inline constexpr std::size_t input_effect_layer_count = input_focus_layer + 1;

struct MountedInputComponent {
    runtime::ComponentId component;
    runtime::NodeId node;
    input::InteractionId interaction;
    input::TextInputOwnerId editor;
};

struct InputLayoutSnapshot {
    runtime::Rect viewport;
    runtime::Rect clip;
    runtime::Rect caret;
    runtime::Rect underline;
    float baseline{};
    float scroll_offset{};
    float text_width{};
    float caret_x{};
    float selection_start{};
    float selection_end{};
    float composition_start{};
    float composition_end{};
    float vertical_scroll{};
    float text_height{};
};

struct InputTextLayers {
    TextSceneId base;
    TextSceneId selected;
    TextSceneId placeholder;
};

enum class InputPaintStatus { absent, unsynchronized, published };

enum class InputPaintLayerRole { outer_shadow, border, background, inset_shadow, focus };

struct InputPaintLayerSnapshot final {
    graphics::RoundedEffectId primitive;
    InputPaintLayerRole role{};
    std::size_t corner{};
    bool exists{};
    // Membership in the last published retained fragment, independently of
    // hidden material or clipping. This is not a GPU submission receipt.
    bool in_fragment{};
    bool clipped{};
    bool hidden{};
    std::optional<std::uint32_t> packed_index;
    std::optional<std::size_t> command_ordinal;
    std::optional<graphics::RoundedEffectInstance> retained;
};

struct InputPaintSnapshot final {
    runtime::ComponentId owner;
    input::TextInputOwnerId editor;
    InputPaintStatus status{InputPaintStatus::absent};
    // Current owner branch visibility is separate from its last publication.
    bool branch_active{};
    runtime::SceneFragmentId container_fragment;
    component::RetainedSurfaceId selection_surface;
    component::RetainedSurfaceId overlay_surface;
    std::optional<std::size_t> caret_surface_offset;
    std::optional<runtime::Rect> fragment_clip;
    std::uint64_t publication_revision{};
    std::vector<graphics::SceneDrawCommand> commands;
    std::vector<InputPaintLayerSnapshot> layers;
};

// Read-only applied input metadata, queried only by finite acceptance tooling.
struct InputInputSnapshot final {
    bool controlled{};
    bool disabled{};
    bool read_only{};
    bool allow_clear{};
    String placeholder;
    std::optional<std::size_t> max_length;
    runtime::ComponentId prefix;
    runtime::ComponentId suffix;
};

struct InputSyncProfile final {
    std::uint64_t total_nanoseconds{};
    std::uint64_t update_text_nanoseconds{};
    std::uint64_t theme_nanoseconds{};
    std::uint64_t text_scene_nanoseconds{};
    std::uint64_t mounted_visited{};
    std::uint64_t text_scene_calls{};
};

// The containing component host and platform ports must outlive this host.
class InputComponentHost final : private AuxiliaryComponentSynchronizer {
public:
    InputComponentHost(WindowComponentServices&, input::TextInputPlatform&, input::TextClipboard&);
    ~InputComponentHost();
    InputComponentHost(const InputComponentHost&) = delete;
    InputComponentHost& operator=(const InputComponentHost&) = delete;
    void mount(const Content&);
    void dispose() noexcept;
    void set_window_active(bool);
    // Matches the owning window/font resolver's physical-to-logical scale.
    void set_display_scale(float);

    // A window can add fallback faces without changing its scale or editing session.
    void refresh_font_chains();
    // Call after layout/scroll synchronization. The window adapter supplies its
    // coordinate transform independently of glyph raster/display scale.
    bool synchronize_input_area(double logical_to_window_scale, int window_width, int window_height);

    [[nodiscard]] std::span<const MountedInputComponent> mounted_inputs() const noexcept {
        return mounted_;
    }

    void set_sync_profiling_enabled(bool enabled) noexcept {
        sync_profiling_enabled_ = enabled;
    }

    void reset_sync_profile() noexcept {
        sync_profile_ = {};
    }

    [[nodiscard]] InputSyncProfile sync_profile() const noexcept {
        return sync_profile_;
    }

    [[nodiscard]] input::TextEditorStore& editors() noexcept {
        return editors_;
    }

    [[nodiscard]] input::TextInputSessionHost& sessions() noexcept {
        return sessions_;
    }

    [[nodiscard]] input::TextEditResult dispatch(const input::TextCommitted&);
    [[nodiscard]] input::TextEditResult dispatch(const input::CompositionChanged&);
    [[nodiscard]] input::TextEditResult dispatch(const input::CandidatesChanged&);
    [[nodiscard]] bool dispatch(const input::ScrollInputEvent&);
    [[nodiscard]] bool dispatch(const input::FileDropEvent&);
    void submit(runtime::ComponentId);
    [[nodiscard]] input::TextEditResult replace_range(runtime::ComponentId, input::TextSelection, StringView);
    // Refresh caret/scroll geometry before a caret-anchored compound window layer is positioned.
    void synchronize_editor_geometry(runtime::ComponentId, runtime::Size, runtime::Rect);

    void configure_typography_editor(runtime::ComponentId, Prop<runtime::SemanticTypography>, Prop<bool> active,
                                     std::function<void(String)> commit, std::function<void()> cancel,
                                     std::function<void(String)> blur);
    // Compound controls restore their accepted display before the editor rereads it on Form reset.
    void configure_form_reset(runtime::ComponentId, std::function<void()>);
    void set_active(runtime::ComponentId, bool);
    [[nodiscard]] InputLayoutSnapshot layout_snapshot(runtime::ComponentId) const;
    // Pure observation of the last retained publication. Never synchronizes,
    // refreshes, requests a frame, or derives paint from a Theme recipe.
    [[nodiscard]] InputPaintSnapshot paint_snapshot(runtime::ComponentId) const;
    void set_horizontal_scroll(runtime::ComponentId, float offset);
    [[nodiscard]] TextSceneId text_scene(runtime::ComponentId) const;
    [[nodiscard]] InputTextLayers text_layers(runtime::ComponentId) const;
    [[nodiscard]] InputDisplaySnapshot display_snapshot(runtime::ComponentId) const;
    [[nodiscard]] InputInputSnapshot input_snapshot(runtime::ComponentId) const;
    [[nodiscard]] InputStatus status(runtime::ComponentId) const;
    [[nodiscard]] bool focused(runtime::ComponentId) const;
    [[nodiscard]] ControlSize size(runtime::ComponentId) const;
    [[nodiscard]] InputVariant variant(runtime::ComponentId) const;
    [[nodiscard]] InputNumberValue number_value(runtime::ComponentId) const;
    [[nodiscard]] std::array<runtime::ComponentId, 2> number_actions(runtime::ComponentId) const;
    [[nodiscard]] String count_text(runtime::ComponentId) const;
    [[nodiscard]] std::size_t count_value(runtime::ComponentId) const;
    [[nodiscard]] std::optional<std::array<bool, 4>> compact_corners(runtime::ComponentId) const;
    [[nodiscard]] const text::TextCaretMap& caret_map(runtime::ComponentId) const;
    // Internal deadline injection seam for controlled-clock/lifecycle tests.
    bool set_caret_deadline(runtime::ComponentId, std::optional<animation::AnimationTime>);
    [[nodiscard]] std::optional<animation::AnimationTime> next_caret_deadline() const;
    [[nodiscard]] std::optional<animation::AnimationTime> caret_deadline(runtime::ComponentId) const;

private:
    friend struct InputPropsAccess;
    friend struct PasswordPropsAccess;
    bool reset_form_draft(runtime::ComponentId);
    void notify_change(input::TextInputOwnerId);
    void refresh_number(runtime::ComponentId);
    void localize_number(runtime::ComponentId, StatisticLocale);
    void finish_number(runtime::ComponentId);
    void publish_number(runtime::ComponentId, NumberValue);
    void step_number(runtime::ComponentId, InputNumberStepDirection, InputNumberStepSource);
    void notify_otp_edit(input::TextInputOwnerId, bool succeeded);
    void clear(runtime::ComponentId);
    void update_clear_visibility(runtime::ComponentId);
    bool update_count(runtime::ComponentId);
    void update_suffix_layout(runtime::ComponentId);
    void configure_count_transform(runtime::ComponentId);
    bool focus(runtime::ComponentId, InputFocusOptions);
    bool blur(runtime::ComponentId);
    bool select(runtime::ComponentId, std::size_t anchor, std::size_t caret);
    void invalidate(runtime::ComponentId, runtime::DirtyFlags);
    void update_text(runtime::ComponentId, bool measure_layout = true, bool refresh_count = true);
    void update_theme(runtime::ComponentId);
    void configure_layout(runtime::ComponentId);
    runtime::Size measure_text_area(runtime::ComponentId, layout::Constraints);
    void place_text_area(runtime::ComponentId, runtime::Rect);
    void apply_material_transition(runtime::ComponentId);
    void dispatch_pointer(runtime::ComponentId, input::PointerDispatchContext&);
    bool dispatch_text_area_resize(runtime::ComponentId, input::PointerDispatchContext&);
    bool dispatch_keyboard(runtime::ComponentId, const input::KeyboardInputEvent&);
    void* begin_mount() noexcept override;
    void end_mount(void* previous) noexcept override;
    void on_destroy() noexcept override;
    void on_dispose() noexcept override;
    void synchronize_auxiliary_motion() override;
    void prepare_auxiliary_layout() override;
    void update_caret(runtime::ComponentId, bool reset = false);
    std::size_t tick_auxiliary(animation::AnimationTime) override;

    std::optional<animation::AnimationTime> next_auxiliary_deadline() const override {
        return next_caret_deadline();
    }

    void synchronize_auxiliary_geometry(runtime::Size, runtime::Rect) override;
    void synchronize_input_geometry(runtime::Size, runtime::Rect, std::optional<runtime::ComponentId>);
    bool synchronize_auxiliary_fragments() override;
    WindowComponentServices* host_;
    WindowTextEditServices* edit_services_;
    input::TextEditorStore& editors_;
    input::TextInputSessionHost& sessions_;
    input::TextClipboardCommands& clipboard_;
    std::vector<MountedInputComponent> mounted_;
    std::vector<runtime::ComponentId> auto_focus_requests_;
    float display_scale_{1.0F};
    bool sync_profiling_enabled_{};
    InputSyncProfile sync_profile_{};
};

} // namespace ryn::detail
