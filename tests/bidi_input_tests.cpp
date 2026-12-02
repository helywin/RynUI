#include "support/input_fixture.hpp"

#include <cmath>
#include <iostream>

namespace {
using namespace ryn;
using Fixture = ryn_test::input_component::Fixture;

void check(bool value, const char* message) {
    if (!value) {
        throw std::runtime_error(message);
    }
}

void fonts(Fixture& f) {
    for (const auto size : {14U, 16U, 18U}) {
        auto chain = f.resolve(size);
        const auto arabic = f.fonts->load_font_file(RYNUI_VALIDATION_ARABIC_FONT, 0, size);
        const auto hebrew = f.fonts->load_font_file(RYNUI_VALIDATION_HEBREW_FONT, 0, size);
        check(arabic && hebrew, "bidi input fonts");
        chain.push_back(arabic.font);
        chain.push_back(hebrew.font);
        f.chains[size] = std::move(chain);
    }
}

void key(Fixture& f, input::Key key, input::KeyModifier modifiers = input::KeyModifier::none) {
    f.services.focus().dispatch({key, input::KeyAction::down, modifiers});
    f.services.focus().dispatch({key, input::KeyAction::up, modifiers});
}

void visual_navigation_and_transactions() {
    Fixture f;
    fonts(f);
    InputRef ref;
    f.inputs.mount(Content{[&] { Input(InputProps{}.defaultValue(u8"אבג").ref(ref)); }});
    f.synchronize();
    const auto mounted = f.inputs.mounted_inputs().front();
    auto& editor = f.inputs.editors().require(mounted.editor);
    check(ref.focus({InputFocusCursor::Start}), "RTL focus");
    f.synchronize();
    const auto right_x = f.inputs.layout_snapshot(mounted.component).caret_x;
    key(f, input::Key::left);
    f.synchronize();
    check(editor.selection().caret == 2 && f.inputs.layout_snapshot(mounted.component).caret_x < right_x,
          "Left did not move visually left in RTL");
    key(f, input::Key::home);
    check(editor.selection().caret == 6, "Home is not physical left");
    key(f, input::Key::end);
    check(editor.selection().caret == 0, "End is not physical right");
    key(f, input::Key::left, input::KeyModifier::shift);
    check(editor.selection() == input::TextSelection{0, 2}, "RTL Shift selection lost logical anchor");
    key(f, input::Key::c, input::KeyModifier::control);
    check(f.platform.clipboard == String{u8"א"}, "copy reordered logical UTF-8");
    key(f, input::Key::backspace);
    check(editor.value() == "בג", "logical range deletion");
    key(f, input::Key::z, input::KeyModifier::control);
    check(editor.value() == "אבג", "RTL history restore");
    check(ref.select(2, 2), "RTL caret placement");
    key(f, input::Key::backspace);
    check(editor.value() == "בג", "Backspace must delete logical preceding grapheme");
    key(f, input::Key::z, input::KeyModifier::control);
    const auto stamp = f.inputs.sessions().active();
    check(bool(f.inputs.dispatch(input::CompositionChanged{String{u8"مرحبا 12"}, {}, stamp})), "RTL preedit");
    f.synchronize();
    check(editor.value() == "אבג" && f.inputs.synchronize_input_area(1, 320, 240),
          "preedit changed committed bytes or IME area");
    check(bool(f.inputs.dispatch(input::TextCommitted{String{u8"م"}, stamp})), "RTL commit");
    check(editor.value() == "אمבג", "preedit commit replaced wrong logical range");
    f.inputs.dispose();
    check(!ref.bound() && f.scene.size() == 0 && !f.inputs.dispatch(input::TextCommitted{String{u8"x"}, stamp}),
          "disposed RTL session accepted stale commit");
}

void disjoint_selection_and_affinity() {
    Fixture f;
    fonts(f);
    InputRef ref;
    Signal<String> value{String{u8"A אבג 12 B"}};
    int runs{};
    f.inputs.mount(Content{[&] {
        ++runs;
        Input(InputProps{}.value(value).ref(ref));
    }});
    f.synchronize();
    const auto mounted = f.inputs.mounted_inputs().front();
    const auto layers = f.inputs.text_layers(mounted.component);
    const auto shapes = f.scene.text_state(layers.base).counters().shape_count;
    check(ref.focus() && ref.select(0, 4), "mixed range");
    f.synchronize();
    const auto& map = f.inputs.caret_map(mounted.component);
    std::vector<text::TextCoverageSegment> pieces;
    check(map.visit_coverage(0, 4, map.revision(), [&](auto piece) { pieces.push_back(piece); }), "mixed coverage");
    check(pieces.size() == 2 && pieces[0].x + pieces[0].width < pieces[1].x, "selection filled bidi gap");
    const auto& primitive = f.scene.primitive(layers.selected);
    const auto viewport = f.inputs.layout_snapshot(mounted.component).viewport;
    for (std::size_t i = 0; i < primitive.coverage.size(); ++i) {
        const auto& owner = primitive.coverage[i];
        const auto& clip =
            f.scene.glyph_scene().instances().at(primitive.instances.first + static_cast<std::uint32_t>(i)).clip_bounds;
        const bool visible = clip[2] > clip[0] && clip[3] > clip[1];
        check(visible == (owner.byte_begin < 4), "selected view exposed unselected glyph cluster");
        if (visible) {
            check(clip[2] <= viewport.x + pieces[0].width + .01F || clip[0] >= viewport.x + pieces[1].x - .01F,
                  "selected glyph clip crossed visual gap");
        }
    }
    key(f, input::Key::c, input::KeyModifier::control);
    check(f.platform.clipboard == String{u8"A א"}, "mixed clipboard order");
    check(ref.select(2, 2), "run boundary placement");
    f.synchronize();
    const auto downstream = f.inputs.layout_snapshot(mounted.component).caret_x;
    const auto upstream = map.at(2, map.revision(), text::TextCaretAffinity::Upstream).value();
    const auto mouse = input::PointerIdentity::mouse();
    const auto hit_x = viewport.x + upstream.x;
    f.services.pointer().dispatch(
        {mouse, input::PointerAction::down, input::PointerButton::primary, hit_x, viewport.y + 5});
    f.services.pointer().dispatch(
        {mouse, input::PointerAction::up, input::PointerButton::primary, hit_x, viewport.y + 5});
    f.synchronize();
    check(std::abs(f.inputs.layout_snapshot(mounted.component).caret_x - hit_x) < .01F &&
              std::abs(downstream - hit_x) > 1,
          "same-line pointer discarded run affinity");
    value.set(String{u8"אבג 12"});
    f.synchronize();
    check(runs == 1 && f.inputs.mounted_inputs().front().editor == mounted.editor && ref.bound() &&
              f.scene.text_state(layers.base).counters().shape_count == shapes + 1,
          "controlled bidi update rebuilt owner");
}

void rtl_paragraph_edges_for_ltr_input() {
    Fixture f;
    fonts(f);
    InputRef ref;
    f.inputs.mount(Content{[&] {
        ConfigProvider(ConfigProviderProps{}.direction(TextDirection::RightToLeft),
                       ConfigProviderContent{[&] { Input(InputProps{}.ref(ref)); }});
    }});
    f.synchronize();
    const auto mounted = f.inputs.mounted_inputs().front();
    auto& editor = f.inputs.editors().require(mounted.editor);
    check(ref.focus() && f.inputs.dispatch(input::TextCommitted{String{u8"popup draft"}, f.inputs.sessions().active()}),
          "LTR draft was not committed in the RTL editor");
    f.synchronize();
    const auto view = f.inputs.layout_snapshot(mounted.component);
    const auto& map = f.inputs.caret_map(mounted.component);
    const auto& metrics = f.scene.text_state(f.inputs.text_scene(mounted.component)).shaped().default_metrics;
    check(editor.selection().caret == 11 && map.uses_rtl_editor_edges() &&
              std::abs(view.caret_x - (view.viewport.x + view.viewport.width - view.text_width)) < .02F &&
              view.caret.y == std::round(view.baseline) - std::round(metrics.ascent) &&
              view.caret.height == std::round(metrics.ascent) - std::round(metrics.descent),
          "typed LTR draft caret did not use the RTL paragraph end and font baseline");
    key(f, input::Key::left);
    check(editor.selection().caret == 11, "Left moved beyond the RTL paragraph end");
    key(f, input::Key::right);
    f.synchronize();
    check(f.inputs.layout_snapshot(mounted.component).caret.x > view.caret.x,
          "Right did not follow the measured visual stops");
    key(f, input::Key::end);
    check(editor.selection().caret == 0, "End did not reach the physical right edge");
    key(f, input::Key::home);
    check(editor.selection().caret == 11, "Home did not reach the physical left edge");
    check(ref.select(0, 2), "LTR run selection failed");
    f.synchronize();
    std::vector<text::TextCoverageSegment> selection;
    check(map.visit_coverage(0, 2, map.revision(), [&](auto segment) { selection.push_back(segment); }) &&
              selection.size() == 1 && selection.front().x == 0 && selection.front().width < view.text_width,
          "paragraph caret relocation changed run coverage");
    check(bool(f.inputs.dispatch(input::CompositionChanged{String{u8"test"}, {}, f.inputs.sessions().active()})),
          "RTL input preedit failed");
    f.synchronize();
    check(!map.uses_rtl_editor_edges(), "paragraph edges replaced positions of live preedit");
}

void fractional_inline_end_alignment() {
    Fixture f;
    constexpr float scale = 1.5F;
    f.font_scale = scale;
    f.inputs.set_display_scale(scale);
    fonts(f);
    const String text{u8"popup 内独立草稿"};
    Signal<String> value{String{}};
    InputRef ref;
    f.inputs.mount(Content{[&] {
        ConfigProvider(
            ConfigProviderProps{}.direction(TextDirection::RightToLeft), ConfigProviderContent{[&] {
                Input(InputProps{}.value(value).placeholder(text).ref(ref).layout(LayoutStyle{}.width(dp(176.003F))));
            }});
    }});
    f.synchronize();
    const auto mounted = f.inputs.mounted_inputs().front();
    const auto placeholder = f.inputs.layout_snapshot(mounted.component);
    const float free_space = placeholder.viewport.width - placeholder.text_width;
    const float alignment = std::floor(free_space * 64.0F) / 64.0F;
    check(alignment > 0 && alignment < free_space && placeholder.scroll_offset == -alignment,
          "RTL placeholder did not resolve the line box before physical glyph phases");
    check(ref.focus(), "RTL fractional placeholder focus failed");
    f.synchronize();
    const auto focused = f.inputs.layout_snapshot(mounted.component);
    check(focused.scroll_offset == placeholder.scroll_offset &&
              focused.caret.x + focused.caret.width <= focused.clip.x + focused.clip.width + .001F,
          "RTL placeholder focus changed alignment or clipped the caret");
    value.set(text);
    f.synchronize();
    const auto entered = f.inputs.layout_snapshot(mounted.component);
    check(entered.text_width == placeholder.text_width && entered.scroll_offset == placeholder.scroll_offset,
          "entering the same text altered the RTL alignment or shaping width");
}

void rtl_caret_centers_on_the_measured_edge() {
    for (const auto scale : {1.0F, 1.5F}) {
        bool fractional_regression{};
        for (const auto width : {176.0F, 176.25F, 176.5F, 176.75F}) {
            Fixture f;
            f.font_scale = scale;
            f.inputs.set_display_scale(scale);
            InputRef ref;
            f.inputs.mount(Content{[&] {
                ConfigProvider(
                    ConfigProviderProps{}.direction(TextDirection::RightToLeft), ConfigProviderContent{[&] {
                        Input(
                            InputProps{}.defaultValue(u8"popup draft").ref(ref).layout(LayoutStyle{}.width(dp(width))));
                    }});
            }});
            f.synchronize();
            check(ref.focus({InputFocusCursor::End}), "fractional RTL draft focus failed");
            f.synchronize();
            const auto mounted = f.inputs.mounted_inputs().front();
            const auto& view = f.inputs.layout_snapshot(mounted.component);
            const auto inline_stop = view.caret_x - view.viewport.x;
            const auto centered_left = view.viewport.x + std::floor(inline_stop);
            check(f.inputs.caret_map(mounted.component).uses_rtl_editor_edges() && inline_stop > 1.0F &&
                      inline_stop < view.viewport.width - 2.0F && view.caret.width == 1.0F &&
                      view.caret.x == centered_left,
                  "RTL caret rounded the insertion stop as the left edge of the bar");
            fractional_regression |= std::round(view.caret_x) != centered_left;
        }
        check(fractional_regression, "RTL draft test did not exercise the fractional caret boundary");
    }
}

void wrapped_and_masked() {
    Fixture f;
    fonts(f);
    TextAreaRef ref;
    f.inputs.mount(
        Content{[&] { TextArea(TextAreaProps{}.defaultValue(u8"אבג 12 דהו 34\nمرحبا\n\nאבג").rows(2).ref(ref)); }});
    f.synchronize(100);
    const auto mounted = f.inputs.mounted_inputs().front();
    check(ref.focus({InputFocusCursor::Start}), "multiline focus");
    f.synchronize(100);
    key(f, input::Key::down);
    f.synchronize(100);
    key(f, input::Key::end, input::KeyModifier::control);
    f.synchronize(100);
    check(f.inputs.layout_snapshot(mounted.component).vertical_scroll > 0 &&
              f.inputs.synchronize_input_area(1.25F, 125, 300),
          "RTL vertical scroll/IME area");
    check(ref.select(0, 8), "wrapped mixed selection");
    f.synchronize(100);
    key(f, input::Key::c, input::KeyModifier::control);
    check(f.platform.clipboard == String{u8"אבג 1"}, "wrapped logical clipboard");
    InputRef password;
    Fixture masked_fixture;
    fonts(masked_fixture);
    masked_fixture.inputs.mount(
        Content{[&] { Password(PasswordProps{}.defaultValue(u8"א👩‍💻ب").ref(password)); }});
    masked_fixture.synchronize();
    const auto masked = masked_fixture.inputs.mounted_inputs().front();
    auto& editor = masked_fixture.inputs.editors().require(masked.editor);
    check(password.focus({InputFocusCursor::End}), "masked focus");
    masked_fixture.synchronize();
    key(masked_fixture, input::Key::left);
    check(editor.selection().caret == editor.boundaries().grapheme_bytes()[2],
          "mask visual caret did not map grapheme to committed bytes");
}

void reactive_direction_and_invalid_configuration() {
    Fixture f;
    fonts(f);
    Signal<TextDirection> direction{TextDirection::RightToLeft};
    InputRef ref;
    int runs{};
    int affixes{};
    f.inputs.mount(Content{[&] {
        ++runs;
        Text(TextProps{}.content(u8"A אבג 12").direction(direction));
        Paragraph(TypographyProps{}.content(u8"A אבג 12").direction(direction));
        Title(TitleProps{}.content(u8"A אבג 12").direction(direction));
        Input(InputProps{}.defaultValue(u8"A אבג 12").direction(direction).ref(ref), InputPrefix{[&] {
                  ++affixes;
                  Text(u8"prefix");
              }});
    }});
    f.synchronize();
    const auto mounted = f.inputs.mounted_inputs().front();
    const auto id = f.inputs.text_scene(mounted.component);
    const auto layers = f.inputs.text_layers(mounted.component);
    const auto texts = f.buttons.text().mounted_texts();
    check(f.scene.text_state(id).direction() == TextDirection::RightToLeft &&
              f.scene.text_state(texts[0].scene).direction() == TextDirection::RightToLeft &&
              f.scene.text_state(texts[1].scene).direction() == TextDirection::RightToLeft &&
              f.scene.text_state(texts[2].scene).direction() == TextDirection::RightToLeft,
          "initial direction ignored");
    check(ref.focus() && ref.select(0, 4), "direction ref");
    const auto stamp = f.inputs.sessions().active();
    const auto shapes = f.scene.text_state(id).counters().shape_count;
    direction.set(TextDirection::LeftToRight);
    f.synchronize();
    check(f.scene.text_state(id).direction() == TextDirection::LeftToRight &&
              f.scene.text_state(id).counters().shape_count == shapes + 1 &&
              f.inputs.text_layers(mounted.component).selected == layers.selected && runs == 1 && affixes == 1 &&
              f.inputs.editors().require(mounted.editor).selection() == input::TextSelection{0, 4} &&
              f.inputs.sessions().active() == stamp,
          "reactive direction replaced identities, selection or session");
    bool rejected{};
    try {
        direction.set(static_cast<TextDirection>(99));
    } catch (const std::invalid_argument&) {
        rejected = true;
    }
    f.synchronize();
    check(rejected && f.scene.text_state(id).direction() == TextDirection::LeftToRight,
          "invalid reactive direction published partial state");
    direction.set(TextDirection::Auto);
    f.synchronize();
    check(f.scene.text_state(id).direction() == TextDirection::Auto && ref.bound() && runs == 1,
          "valid direction did not recover");
    Fixture invalid;
    try {
        invalid.inputs.mount(Content{[] { Input(InputProps{}.direction(static_cast<TextDirection>(99))); }});
        check(false, "invalid initial direction accepted");
    } catch (const std::invalid_argument&) {
    }
    check(invalid.inputs.editors().size() == 0 && invalid.scene.size() == 0 && invalid.nodes.size() == 0,
          "invalid initial direction leaked resources");
}
} // namespace

int main() {
    try {
        visual_navigation_and_transactions();
        disjoint_selection_and_affinity();
        rtl_paragraph_edges_for_ltr_input();
        fractional_inline_end_alignment();
        rtl_caret_centers_on_the_measured_edge();
        wrapped_and_masked();
        reactive_direction_and_invalid_configuration();
        std::cout << "Bidi input navigation, selection, session, clipboard and mask contracts passed\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
