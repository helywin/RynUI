#include <ryn/browser.hpp>

#include "component/button_component.hpp"
#include "component/input_component.hpp"
#include "component/selection_component.hpp"
#include "renderer/canvas/canvas_renderer.hpp"
#if defined(RYNUI_WEBGPU)
#include "renderer/webgpu/present.hpp"
#endif
#include "renderer/common/scene_resource_deadlines.hpp"
#include "runtime/callback_frame_pump.hpp"
#include "text/text_engine.hpp"

#include <emscripten.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <memory>
#include <stdexcept>
#include <utility>
#include <vector>

// clang-format off
EM_JS(void, ryn_schedule, (double when), { Module['rynHost'].schedule(when); });
EM_JS(void, ryn_cancel, (), { Module['rynHost'].cancel(); });
EM_JS(void, ryn_present, (const void* ptr, int w, int h, int x, int y, int dirtyW, int dirtyH), {
    Module['rynHost'].present(HEAPU8.buffer, ptr, w, h, x, y, dirtyW, dirtyH);
});
EM_JS(void, ryn_input, (int mode), { Module['rynHost'].input(mode); });
EM_JS(void, ryn_cursor, (int x, int y, int h), { Module['rynHost'].cursor(x, y, h); });
EM_JS(void, ryn_write, (const char* ptr, int bytes), {
    Module['rynHost'].clipboard = UTF8ToString(ptr, bytes);
});
EM_JS(void, ryn_failure, (const char* message), { Module['rynHost'].fail(UTF8ToString(message)); });
// clang-format on

namespace ryn {
namespace {
using namespace detail;

// Two primary/fallback pairs are sufficient for a first frame. Optional extra
// coverage for each weight is published together, never replacing a live face.
constexpr std::size_t initialFaces = 4;
std::array<std::vector<std::byte>, initialFaces + 2> faces;
bool supplementaryReady{};

class BrowserPort final : public input::TextInputPlatform, public input::TextClipboard {
public:
    input::TextInputSessionStamp session;
    input::TextPointerQuery query;
    std::optional<String> paste;

    bool start(input::TextInputSessionStamp stamp, const input::TextInputProperties& properties) noexcept override {
        session = stamp;
        ryn_input(static_cast<int>(properties.type));
        return true;
    }

    bool stop() noexcept override {
        session = {};
        ryn_input(-1);
        return true;
    }

    bool cancel() noexcept override {
        ryn_input(-2);
        return true;
    }

    bool set_area(const input::WindowTextInputArea& area) noexcept override {
        ryn_cursor(area.x + area.cursor, area.y, area.height);
        return true;
    }

    void bind_text_pointer_query(input::TextPointerQuery next) noexcept override {
        query = std::move(next);
    }

    input::ClipboardReadResult read_text() override {
        return {paste ? input::ClipboardError::none : input::ClipboardError::no_text, paste};
    }

    input::ClipboardError write_text(StringView text) override {
        if (text.bytes().size() > input::clipboard_max_bytes) {
            return input::ClipboardError::capacity_exceeded;
        }
        ryn_write(text.bytes().data(), static_cast<int>(text.bytes().size()));
        return input::ClipboardError::none;
    }

    input::ClipboardAvailability has_text() const noexcept override {
        return {input::ClipboardError::none, paste.has_value()};
    }
};

std::unique_ptr<font::FontRuntime> make_fonts() {
    auto result = font::FontRuntime::create();
    if (!result) {
        throw std::runtime_error(result.error.diagnostic);
    }
    return std::move(result.runtime);
}

void validate_size(WindowSize size) {
    if (!(size.width >= 1 && size.height >= 1 && size.scale > 0 && size.scale <= 8 && size.width <= 8192 &&
          size.height <= 8192 && size.width * size.scale <= 8192 && size.height * size.scale <= 8192)) {
        throw std::invalid_argument("Invalid browser surface size");
    }
}

class BrowserWindow final : public runtime::FrameEventSource,
                            public runtime::FrameSubmitter,
                            public runtime::FrameCallbackHost {
public:
    explicit BrowserWindow(WindowSize initial) : size(initial) {}

    ~BrowserWindow() override {
        pump.stop();
        resources.retire();
        services.dispose();
    }

    void mount(const BrowserOptions& options, std::function<void(Binding<WindowSize>)> content) {
        const auto byte = [](float value) {
            return static_cast<std::uint8_t>(std::lround(255 * std::clamp(value, 0.0F, 1.0F)));
        };
        const auto color = options.background;
        renderer.clear_color({byte(color.red()), byte(color.green()), byte(color.blue()), 255});
        services.set_display_scale(options.size.scale);
        inputs.set_display_scale(options.size.scale);
        if (options.reducedMotion) {
            app.set_motion_preference(animation::MotionPreference::reduced);
        }
        app.mount([this, content = std::move(content)] { content(ryn::bind([this] { return size.get(); })); });
        frames.request_frame();
    }

    void resize(WindowSize next) {
        validate_size(next);
        const auto prior = size.get();
        if (prior == next) {
            return;
        }
        size.set(next);
        if (prior.scale != next.scale) {
            services.set_display_scale(next.scale);
            static_cast<void>(app.text().set_font_resolver(resolver()));
            inputs.set_display_scale(next.scale);
        }
        frames.request_frame();
    }

    ThemeFontResolver resolver() {
        const auto scale = size.get().scale;
        return [this, scale](SystemFontFamily, std::uint32_t weight, bool, std::uint32_t pixels) {
            const std::size_t offset = weight >= 600 && !faces[2].empty() ? 2 : 0;
            std::vector<font::FontIdentity> chain;
            for (const auto slot : {offset, offset + 1, initialFaces + offset / 2}) {
                if ((slot >= initialFaces && !supplementaryReady) || faces[slot].empty()) {
                    continue;
                }
                const auto key = std::tuple{pixels, scale, slot};
                auto found = instances.find(key);
                if (found == instances.end()) {
                    const auto result = fonts->load_font_bytes(faces[slot], 0, font::FontRasterConfig{pixels, scale});
                    if (!result) {
                        throw std::runtime_error("Failed to load browser font");
                    }
                    found = instances.emplace(key, result.font).first;
                }
                chain.push_back(found->second);
            }
            if (chain.empty()) {
                throw std::logic_error("No browser font installed");
            }
            return chain;
        };
    }

    animation::AnimationTime now() const noexcept override {
        return animation::AnimationTime::microseconds(static_cast<std::int64_t>(emscripten_get_now() * 1000));
    }

    bool poll_frame_event() noexcept override {
        return false;
    }

    bool wait_for_frame_event(std::uint32_t) noexcept override {
        return false;
    }

    void replace_callback(std::optional<animation::AnimationTime> deadline,
                          runtime::FrameCallback next) noexcept override {
        callback = next;
        ryn_schedule(deadline ? deadline->count_microseconds() / 1000.0 : -1.0);
    }

    void cancel_callback() noexcept override {
        callback = {};
        ryn_cancel();
    }

    runtime::FrameSubmissionResult submit_frame(animation::AnimationTime time) override {
        using Result = runtime::FrameSubmissionResult;
        const auto viewport = size.get();
        const runtime::Rect clip{0, 0, viewport.width, viewport.height};
        const auto width = static_cast<std::uint32_t>(std::ceil(viewport.width * viewport.scale));
        const auto height = static_cast<std::uint32_t>(std::ceil(viewport.height * viewport.scale));
        static_cast<void>(app.tick_animations(time));
        if (!app.layout_and_synchronize({viewport.width, viewport.height}, clip) ||
            !inputs.synchronize_input_area(1, static_cast<int>(viewport.width), static_cast<int>(viewport.height))) {
            throw std::runtime_error("Browser layout or input synchronization failed");
        }
        static_cast<void>(app.scene_composer().build_visible_scene(nodes, clip, visible));
        auto& text = app.text().scene_service();
        resources.set_frame_time(time);
        if (!resources.synchronize({&services.surfaces().instances(),
                                    text.atlas(),
                                    text.glyph_scene().instances(),
                                    &app.rounded_effects(),
                                    {width, height, viewport.scale},
                                    &services.images(),
                                    &visible}) ||
            !renderer.attach_scene(resources.attach(visible)) || renderer.submit_frame(time) != Result::submitted) {
            throw std::runtime_error(renderer.last_error());
        }
        const auto dirty = renderer.damage();
        if (dirty.width && dirty.height) {
            ryn_present(renderer.pixels().data(), width, height, dirty.x, dirty.y, dirty.width, dirty.height);
        }
        return Result::submitted;
    }

    Signal<WindowSize> size;
    runtime::NodeStore nodes;
    runtime::FrameRequestState frames;
    runtime::DirtyQueues dirty{nodes, &frames};
    layout::LayoutEngine layout{nodes};
    std::unique_ptr<font::FontRuntime> fonts{make_fonts()};
    std::map<std::tuple<std::uint32_t, float, std::size_t>, font::FontIdentity> instances;
    text::TextEngine engine{*fonts};
    TextSceneService scene{*fonts, engine, frames};
    WindowComponentServices services{nodes, layout, dirty, scene, resolver(), frames};
    ButtonComponentHost app{services};
    BrowserPort port;
    InputComponentHost inputs{services, port, port};
    SelectionComponentHost selections{services};
#if defined(RYNUI_WEBGPU)
    CanvasRenderer renderer{webgpu::present};
#else
    CanvasRenderer renderer;
#endif
    SceneResources resources{renderer};
    graphics::OrderedScene visible;
    SceneResourceDeadlines deadlines{app, resources};
    runtime::OnDemandFrameLoop loop{frames, *this, *this, deadlines};
    runtime::FrameCallback callback;
    runtime::CallbackFramePump pump{frames, loop, *this};
};

std::unique_ptr<BrowserWindow> window;

template <class Action> int dispatch(Action action) {
    if (!window) {
        return 0;
    }
    try {
        return action(*window);
    } catch (const std::exception& error) {
        ryn_failure(error.what());
        return 0;
    }
}
} // namespace

void mountBrowser(const BrowserOptions& options, std::function<void(Binding<WindowSize>)> content) {
    unmountBrowser();
    validate_size(options.size);
    auto next = std::make_unique<BrowserWindow>(options.size);
    next->mount(options, std::move(content));
    window = std::move(next);
}

void unmountBrowser() noexcept {
    window.reset();
}

extern "C" {

EMSCRIPTEN_KEEPALIVE void* ryn_font(unsigned index, unsigned bytes) {
    const auto inUse = index < initialFaces ? window != nullptr : supplementaryReady;
    if (inUse || index >= faces.size() || !bytes || bytes > 32U * 1024U * 1024U) {
        return nullptr;
    }
    faces[index].resize(bytes);
    return faces[index].data();
}

EMSCRIPTEN_KEEPALIVE int ryn_enable_fallbacks() {
    if (faces[initialFaces].empty() || faces[initialFaces + 1].empty()) {
        return 0;
    }
    supplementaryReady = true;
    if (!window) {
        return 1;
    }
    return dispatch([](BrowserWindow& host) {
        // Reuse the font-change invalidation path. Preserve input sessions,
        // focus, model and component lifetimes even while editing.
        static_cast<void>(host.app.text().set_font_resolver(host.resolver()));
        host.inputs.refresh_font_chains();
        host.frames.request_frame();
        return 1;
    });
}

EMSCRIPTEN_KEEPALIVE void ryn_unmount() {
    unmountBrowser();
}

EMSCRIPTEN_KEEPALIVE void ryn_redraw() {
    if (window) {
        window->renderer.invalidate_surface();
        window->frames.request_frame();
    }
}

EMSCRIPTEN_KEEPALIVE void ryn_frame() {
    dispatch([](BrowserWindow& host) {
        const auto ticket = host.callback;
        if (ticket.run(host.now()) == runtime::FrameLoopStep::failed) {
            throw std::runtime_error("Browser frame failed");
        }
        return 1;
    });
}

EMSCRIPTEN_KEEPALIVE void ryn_resize(float width, float height, float scale) {
    dispatch([=](BrowserWindow& host) {
        host.resize({width, height, scale});
        return 1;
    });
}

EMSCRIPTEN_KEEPALIVE void ryn_active(bool active) {
    dispatch([=](BrowserWindow& host) {
        host.inputs.set_window_active(active);
        return 1;
    });
}

EMSCRIPTEN_KEEPALIVE int ryn_pointer(int action, int button, float x, float y, int clicks, int flags, unsigned touch) {
    return dispatch([=](BrowserWindow& host) {
        const auto id = touch ? input::PointerIdentity::touch(1, touch) : input::PointerIdentity::mouse();
        const input::PointerInputEvent event{id,
                                             static_cast<input::PointerAction>(action),
                                             static_cast<input::PointerButton>(button),
                                             x,
                                             y,
                                             static_cast<std::uint8_t>(clicks),
                                             bool(flags & 1),
                                             bool(flags & 2),
                                             bool(flags & 8)};
        if (input::is_valid(event)) {
            host.app.pointer().dispatch(event);
        }
        return host.port.query && host.port.query({x, y});
    });
}

EMSCRIPTEN_KEEPALIVE int ryn_scroll(float dx, float dy, float x, float y) {
    return dispatch([=](BrowserWindow& host) {
        const input::ScrollInputEvent event{dx, dy, x, y};
        return input::is_valid(event) && host.inputs.dispatch(event);
    });
}

EMSCRIPTEN_KEEPALIVE void ryn_key(int key, bool down, int flags, bool repeat, bool command) {
    dispatch([=](BrowserWindow& host) {
        const input::KeyboardInputEvent event{static_cast<input::Key>(key),
                                              down ? input::KeyAction::down : input::KeyAction::up,
                                              static_cast<input::KeyModifier>(flags), repeat,
                                              command ? input::KeyModifier::meta : input::KeyModifier::control};
        if (input::is_valid(event)) {
            host.app.focus().dispatch(event);
        }
        return 1;
    });
}

EMSCRIPTEN_KEEPALIVE void ryn_text(const char* data, bool composition) {
    dispatch([=](BrowserWindow& host) {
        const auto stamp = host.port.session;
        if (!stamp.valid() || !data) {
            return 0;
        }
        auto text = String::from_utf8(data);
        if (!text || text.value().size_bytes() > input::text_event_max_bytes) {
            return 0;
        }
        if (composition) {
            static_cast<void>(host.inputs.dispatch(input::CompositionChanged{text.value(), {0, 0, false}, stamp}));
        } else if (!text.value().empty()) {
            static_cast<void>(host.inputs.dispatch(input::TextCommitted{text.value(), stamp}));
        }
        return 1;
    });
}

EMSCRIPTEN_KEEPALIVE void ryn_paste(const char* data) {
    dispatch([=](BrowserWindow& host) {
        if (!data || !host.port.session.valid() || std::string_view(data).size() > input::clipboard_max_bytes) {
            return 0;
        }
        host.port.paste = String::from_utf8(data).value();
        host.app.focus().dispatch({input::Key::v, input::KeyAction::down, input::KeyModifier::control});
        host.port.paste.reset();
        return 1;
    });
}

} // extern "C"
} // namespace ryn
