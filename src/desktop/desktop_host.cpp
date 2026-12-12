#include "desktop/desktop_host.hpp"

#include "component/button_component.hpp"
#include "component/input_component.hpp"
#include "component/selection_component.hpp"
#include "platform/default_font_chain.hpp"
#include "platform/sdl/file_services.hpp"
#include "platform/sdl/platform_state.hpp"
#include "renderer/common/scene_resource_deadlines.hpp"
#include "renderer/sdl/scene_renderer.hpp"
#include "runtime/ui_dispatcher.hpp"
#include "text/text_engine.hpp"

#include <SDL3/SDL.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <exception>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <variant>
#include <vector>

namespace ryn::detail {

struct DesktopWindow final {
    DesktopWindow(std::size_t capacity, Uint32 wake_event, WindowSize initial)
        : mailbox(capacity,
                  [wake_event] {
                      SDL_Event event{};
                      event.type = wake_event;
                      // The finite idle timeout also covers a full platform event queue.
                      static_cast<void>(SDL_PushEvent(&event));
                  }),
          size(initial) {}

    void close() {
        quit = true;
        mailbox.close();
    }

    UiMailbox mailbox;
    Signal<WindowSize> size;
    WindowStats stats;
    bool quit{};
};

namespace {

thread_local std::weak_ptr<DesktopWindow> active_window;
std::atomic_flag running = ATOMIC_FLAG_INIT;

struct RunGuard final {
    ~RunGuard() {
        active_window.reset();
        running.clear();
    }
};

WindowSize logical_size(const PlatformWindowMetrics& metrics) {
    if (!(metrics.display_scale > 0) || !std::isfinite(metrics.display_scale) || !(metrics.pixel_density > 0) ||
        !std::isfinite(metrics.pixel_density)) {
        throw std::runtime_error("Invalid display scale");
    }
    return {metrics.logical_width(), metrics.logical_height(), metrics.display_scale};
}

void apply_window_size(PlatformState& platform, const WindowOptions& options, bool initial) {
    auto* window = static_cast<SDL_Window*>(platform.window());
    const auto metrics = platform.window_metrics();
    const double ratio = logical_size(metrics).scale / static_cast<double>(metrics.pixel_density);
    const auto coordinates = [ratio](int size) {
        if (size * ratio > std::numeric_limits<int>::max()) {
            throw std::invalid_argument("Window extent exceeds the supported range");
        }
        return std::max(1, static_cast<int>(std::lround(size * ratio)));
    };
    if ((options.minimumWidth || options.minimumHeight) &&
        !SDL_SetWindowMinimumSize(window, coordinates(options.minimumWidth), coordinates(options.minimumHeight))) {
        throw std::runtime_error(SDL_GetError());
    }
    if (initial) {
        const int width = coordinates(options.width);
        const int height = coordinates(options.height);
        if ((width != metrics.coordinate_width || height != metrics.coordinate_height) &&
            (!SDL_SetWindowSize(window, width, height) || !SDL_SyncWindow(window))) {
            throw std::runtime_error(SDL_GetError());
        }
        if (!options.hidden && !SDL_ShowWindow(window)) {
            throw std::runtime_error(SDL_GetError());
        }
    }
}

template <class Store> std::uint64_t primitive_updates(const Store& store) {
    std::uint64_t result{};
    for (const auto& range : store.material_dirty_ranges()) {
        result += range.count;
    }
    for (const auto& range : store.geometry_dirty_ranges()) {
        result += range.count;
    }
    return result;
}

class DesktopLoop final : public runtime::FrameEventSource, public runtime::FrameSubmitter {
public:
    DesktopLoop(DesktopWindow& window, const WindowOptions& options, PlatformState& platform, ButtonComponentHost& app,
                InputComponentHost& inputs, SdlFileServices& files, font::FontRuntime& fonts,
                DefaultFontChainResult& chain, SdlSceneRenderer& renderer, SceneResources& resources,
                const std::function<void(const DesktopFrame&)>& observe)
        : window_(window), options_(options), platform_(platform), app_(app), inputs_(inputs), files_(files),
          fonts_(fonts), chain_(chain), renderer_(renderer), resources_(resources), observe_(observe) {}

    void start(runtime::FrameRequestState& frames, const Content& content) {
        const auto scale = window_.size.get().scale;
        app_.services().set_display_scale(scale);
        inputs_.set_display_scale(scale);
        static_cast<void>(platform_.set_pointer_display_scale(scale));
        app_.mount(content);
        SceneResourceDeadlines deadlines(app_, resources_);
        runtime::OnDemandFrameLoop loop(frames, *this, *this, deadlines, 500);
        frames.request_frame();
        while (!window_.quit) {
            const auto step = loop.step();
            if (failure_) {
                std::rethrow_exception(failure_);
            }
            if (step == runtime::FrameLoopStep::failed) {
                throw std::runtime_error(renderer_.last_error());
            }
            if (step == runtime::FrameLoopStep::submitted && !window_.quit && options_.onFrame) {
                options_.onFrame(window_.stats);
            }
        }
    }

private:
    animation::AnimationTime now() const noexcept override {
        const auto elapsed = std::chrono::steady_clock::now() - start_;
        return animation::AnimationTime::microseconds(
            std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count());
    }

    bool poll_frame_event() noexcept override {
        return consume(0);
    }

    bool wait_for_frame_event(std::uint32_t timeout) noexcept override {
        return consume(timeout);
    }

    bool consume(std::uint32_t timeout) noexcept {
        if (window_.quit) {
            return false;
        }
        try {
            const auto& events = timeout ? platform_.wait_events(timeout) : platform_.poll_events();
            if (events.quit_requested) {
                window_.close();
                return false;
            }
            app_.set_animation_time(now());
            for (const auto& event : events.input.events()) {
                std::visit([this](const auto& value) { dispatch(value); }, event);
                if (window_.quit) {
                    return false;
                }
            }
            static_cast<void>(files_.drain());
            window_.mailbox.drain(options_.dispatchBudget);
            return events.redraw_requested;
        } catch (...) {
            failure_ = std::current_exception();
            window_.quit = true;
            return false;
        }
    }

    void dispatch(const input::WindowInputEvent& event) {
        if (event.action == input::WindowInputAction::resized) {
            refresh_viewport();
            app_.services().request_frame();
        } else if (event.action == input::WindowInputAction::focus_gained ||
                   event.action == input::WindowInputAction::focus_lost) {
            inputs_.set_window_active(event.action == input::WindowInputAction::focus_gained);
        }
    }

    void dispatch(const input::PointerInputEvent& event) {
        app_.pointer().dispatch(event);
    }

    void dispatch(const input::KeyboardInputEvent& event) {
        app_.focus().dispatch(event);
    }

    void dispatch(const input::ClipboardChanged&) {}

    template <class Event> void dispatch(const Event& event) {
        static_cast<void>(inputs_.dispatch(event));
    }

    void refresh_viewport() {
        const auto metrics = platform_.window_metrics();
        if (metrics.pixel_width <= 0 || metrics.pixel_height <= 0) {
            return;
        }
        const auto next = logical_size(metrics);
        if (window_.size.get().scale != next.scale) {
            apply_window_size(platform_, options_, false);
            app_.services().set_display_scale(next.scale);
            static_cast<void>(app_.text().set_font_resolver(make_default_ui_font_resolver(fonts_, chain_, next.scale)));
            inputs_.set_display_scale(next.scale);
            static_cast<void>(platform_.set_pointer_display_scale(next.scale));
        }
        window_.size.set(next);
    }

    void collect_dirty_nodes() {
        ++submission_;
        const auto append = [this](const auto& ids) {
            for (const auto id : ids) {
                if (id.index >= last_dirty_.size()) {
                    last_dirty_.resize(static_cast<std::size_t>(id.index) + 1);
                }
                if (last_dirty_[id.index] != submission_) {
                    last_dirty_[id.index] = submission_;
                    ++window_.stats.dirtyNodes;
                }
            }
        };
        const auto& queues = app_.dirty();
        append(queues.layout_roots());
        append(queues.placement_roots());
        append(queues.material_nodes());
        append(queues.geometry_nodes());
        append(queues.text_nodes());
        append(queues.transform_nodes());
        append(queues.hit_test_nodes());
        append(queues.animation_nodes());
    }

    runtime::FrameSubmissionResult submit_frame(animation::AnimationTime time) override {
        using Result = runtime::FrameSubmissionResult;
        if (window_.quit) {
            return Result::deferred;
        }
        refresh_viewport();
        const auto metrics = platform_.window_metrics();
        if (metrics.pixel_width <= 0 || metrics.pixel_height <= 0) {
            return Result::deferred;
        }
        const auto size = window_.size.get();
        const runtime::Rect clip{0, 0, size.width, size.height};
        static_cast<void>(app_.tick_animations(time));
        collect_dirty_nodes();
        if (!app_.layout_and_synchronize({size.width, size.height}, clip)) {
            throw std::runtime_error("Desktop layout or scene synchronization failed");
        }
        if (!inputs_.synchronize_input_area(double(metrics.coordinate_width) / size.width, metrics.coordinate_width,
                                            metrics.coordinate_height) ||
            !platform_.synchronize_pointer_cursor()) {
            throw std::runtime_error("Desktop text input area or pointer synchronization failed");
        }
        static_cast<void>(app_.scene_composer().build_visible_scene(app_.nodes(), clip, visible_));
        auto& scene = app_.text().scene_service();
        auto& quads = app_.services().surfaces().instances();
        auto& glyphs = scene.glyph_scene().instances();
        auto& effects = app_.rounded_effects();
        auto& stats = window_.stats;
        stats.layoutPasses += app_.text().layout_performed_last_sync();
        stats.primitiveUpdates += primitive_updates(quads) + primitive_updates(glyphs) + primitive_updates(effects);
        resources_.set_frame_time(time);
        try {
            if (!resources_.synchronize({&quads,
                                         scene.atlas(),
                                         glyphs,
                                         &effects,
                                         {static_cast<std::uint32_t>(metrics.pixel_width),
                                          static_cast<std::uint32_t>(metrics.pixel_height), size.scale},
                                         &app_.services().images(),
                                         &visible_})) {
                throw std::runtime_error(renderer_.last_error());
            }
        } catch (const std::exception&) {
            if (resources_.waiting_for_composition_fence()) {
                return Result::deferred;
            }
            throw;
        }
        if (!renderer_.attach_scene(resources_.attach(visible_))) {
            throw std::runtime_error("Desktop scene attachment failed");
        }
        if (options_.hidden) {
            SceneRgbaReadback pixels;
            if (!renderer_.read_frame_rgba(pixels)) {
                return Result::failed;
            }
            if (observe_) {
                observe_({app_, inputs_, platform_, pixels});
            }
        } else {
            const auto result = renderer_.submit_frame(time);
            if (result != Result::submitted) {
                return result;
            }
        }
        ++stats.frames;
        stats.signalUpdates = signal_updates - initial_updates_;
        const auto& counters = renderer_.counters();
        stats.uploadedBytes = counters.uploaded_bytes;
        stats.drawCalls = counters.quad_draws + counters.glyph_draws + counters.effect_draws;
        return Result::submitted;
    }

    DesktopWindow& window_;
    const WindowOptions& options_;
    PlatformState& platform_;
    ButtonComponentHost& app_;
    InputComponentHost& inputs_;
    SdlFileServices& files_;
    font::FontRuntime& fonts_;
    DefaultFontChainResult& chain_;
    SdlSceneRenderer& renderer_;
    SceneResources& resources_;
    const std::function<void(const DesktopFrame&)>& observe_;
    graphics::OrderedScene visible_;
    std::exception_ptr failure_;
    std::uint64_t submission_{};
    std::vector<std::uint64_t> last_dirty_;
    const std::uint64_t initial_updates_{signal_updates};
    const std::chrono::steady_clock::time_point start_{std::chrono::steady_clock::now()};
};

void run_window(const WindowOptions& options, const Content& content,
                const std::function<void(const DesktopFrame&)>& observe) {
    if (options.width <= 0 || options.height <= 0 || options.minimumWidth < 0 || options.minimumHeight < 0 ||
        options.minimumWidth > options.width || options.minimumHeight > options.height || !options.dispatchBudget ||
        !options.queueCapacity || options.title.bytes().find('\0') != std::string_view::npos) {
        throw std::invalid_argument("Invalid desktop window options");
    }
    auto result =
        PlatformState::create({std::string(options.title.bytes()), options.width, options.height, true, true});
    if (!result) {
        throw std::runtime_error(result.error->message);
    }
    auto& platform = *result.state;
    apply_window_size(platform, options, true);
    const auto event = SDL_RegisterEvents(1);
    if (!event) {
        throw std::runtime_error(SDL_GetError());
    }
    const auto size = logical_size(platform.window_metrics());
    auto window = std::make_shared<DesktopWindow>(options.queueCapacity, event, size);
    active_window = window;
    auto font_runtime = font::FontRuntime::create();
    if (!font_runtime) {
        throw std::runtime_error(font_runtime.error.diagnostic);
    }
    auto& fonts = *font_runtime.runtime;
    DefaultFontChainRequest request;
    request.raster = {14, size.scale};
    auto chain = load_default_ui_font_chain(fonts, request);
    if (!chain) {
        throw std::runtime_error(chain.diagnostic);
    }
    runtime::NodeStore nodes;
    layout::LayoutEngine layout(nodes);
    runtime::FrameRequestState frames;
    runtime::DirtyQueues dirty(nodes, &frames);
    text::TextEngine engine(fonts);
    TextSceneService scene(fonts, engine, frames);
    SdlFileServices files(platform);
    WindowComponentServices services(nodes, layout, dirty, scene,
                                     make_default_ui_font_resolver(fonts, chain, size.scale), frames);
    services.bind_file_services(&files, SDL_GetWindowID(static_cast<SDL_Window*>(platform.window())));
    ButtonComponentHost app(services);
    InputComponentHost inputs(services, platform, platform);
    SelectionComponentHost selections(services);
    SdlSceneRenderer renderer(platform);
    renderer.set_clear_color(options.background.value_or(Color::rgba8(255, 255, 255)));
    SceneResources resources(renderer);
    window->stats.backend = String::from_utf8(renderer.gpu_driver()).value();
    window->stats.shader = String::from_utf8(renderer.shader_format()).value();
    window->stats.device = String::from_utf8_lossy(renderer.device_description().name).value;
    window->stats.systemFonts = chain.uses_system_fonts;

    struct Shutdown final {
        DesktopWindow& window;
        SceneResources& resources;
        WindowComponentServices& services;

        ~Shutdown() {
            window.close();
            resources.retire();
            services.dispose();
        }
    } shutdown{*window, resources, services};

    DesktopLoop loop(*window, options, platform, app, inputs, files, fonts, chain, renderer, resources, observe);
    loop.start(frames, content);
}

} // namespace

int run_desktop(const WindowOptions& options, const Content& content,
                const std::function<void(const DesktopFrame&)>& observe) {
    if (running.test_and_set()) {
        std::cerr << "RynUI supports one active desktop window\n";
        return 1;
    }
    RunGuard guard;
    try {
        run_window(options, content, observe);
        return 0;
    } catch (const std::exception& failure) {
        std::cerr << "RynUI desktop: " << failure.what() << '\n';
        return 1;
    }
}

} // namespace ryn::detail

namespace ryn {

WindowRef currentWindow() {
    WindowRef ref;
    ref.window_ = detail::active_window;
    if (ref.window_.expired()) {
        throw std::logic_error("No active window on this thread");
    }
    return ref;
}

std::shared_ptr<detail::DesktopWindow> WindowRef::window() const {
    auto current = detail::active_window.lock();
    if (!current || current != window_.lock()) {
        throw std::logic_error("Window is closed or belongs to another thread");
    }
    return current;
}

UiDispatcher WindowRef::dispatcher() const {
    return window()->mailbox.dispatcher();
}

WindowSize WindowRef::size() const {
    return window()->size.get();
}

WindowStats WindowRef::stats() const {
    return window()->stats;
}

void WindowRef::close() const {
    window()->close();
}

int run(const WindowOptions& options, Content content) {
    return detail::run_desktop(options, content);
}

} // namespace ryn
