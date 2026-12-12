add_library(rynui_string STATIC
    text/string.cpp
)

# Exact base-ten values and message/locale data remain usable without Components,
# WindowServices, a renderer, or platform services.
add_library(rynui_decimal STATIC component/exact_decimal.cpp)
rynui_configure_cpp_target(rynui_decimal)
target_include_directories(rynui_decimal PUBLIC "${PROJECT_SOURCE_DIR}/include" PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_decimal PUBLIC rynui_string)

add_library(rynui_i18n STATIC i18n/locales.cpp i18n/messages.cpp i18n/number_format.cpp)
rynui_configure_cpp_target(rynui_i18n)
target_include_directories(rynui_i18n PUBLIC "${PROJECT_SOURCE_DIR}/include" PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_i18n PUBLIC rynui_string rynui_decimal)

add_library(rynui_theme STATIC
    theme/design_token.cpp
    theme/input_tokens.cpp
    theme/theme_runtime.cpp
    theme/theme_snapshot.cpp
    theme/segmented_theme.cpp
    theme/carousel_theme.cpp
    theme/qrcode_theme.cpp
    theme/calendar_theme.cpp
    theme/date_picker_theme.cpp
    theme/form_theme.cpp
    theme/transfer_theme.cpp
    theme/media_theme.cpp
    theme/anchor_theme.cpp
    theme/cascader_theme.cpp
    theme/breadcrumb_theme.cpp
    theme/steps_theme.cpp
    theme/time_picker_theme.cpp
    theme/skeleton_theme.cpp
    theme/descriptions_theme.cpp
    theme/popover_theme.cpp

    theme/notice_theme.cpp

    theme/timeline_theme.cpp
    theme/avatar_theme.cpp
    theme/rate_theme.cpp
    theme/statistic_theme.cpp
    theme/tree_theme.cpp
)
rynui_configure_cpp_target(rynui_theme)
target_include_directories(rynui_theme PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
)
target_include_directories(rynui_theme PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}"
)

add_library(rynui_animation STATIC
    animation/easing.cpp
    animation/runtime.cpp
    animation/time.cpp
    animation/value.cpp
)
rynui_configure_cpp_target(rynui_animation)
target_include_directories(rynui_animation PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}"
)

rynui_configure_cpp_target(rynui_string)
target_include_directories(rynui_string PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
)

add_library(rynui_font STATIC
    font/font_runtime.cpp
    font/icon_vector_font.cpp
)
rynui_configure_cpp_target(rynui_font)
target_include_directories(rynui_font PUBLIC
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_include_directories(rynui_font PRIVATE "${PROJECT_SOURCE_DIR}/include")
target_link_libraries(rynui_font PRIVATE RynUI::FreeType RynUI::HarfBuzz)

if(RYNUI_HAS_SDL_HOST)
add_library(rynui_default_fonts STATIC
    platform/default_font_chain.cpp
)
if(WIN32)
    target_sources(rynui_default_fonts PRIVATE platform/directwrite_grayscale.cpp)
endif()
if(TARGET rynui_platform_font_raster)
    target_sources(rynui_default_fonts PRIVATE platform/fontations_grayscale.cpp)
    target_link_libraries(rynui_default_fonts PRIVATE rynui_platform_font_raster)
    target_compile_definitions(rynui_default_fonts PUBLIC RYNUI_HAS_FONTATIONS_GRAYSCALE=1)
endif()
if(RYNUI_ENABLE_PINNED_SVG_ICON_RASTER)
    target_sources(rynui_default_fonts PRIVATE platform/skia_icon_rasterizer.cpp)
    target_link_libraries(rynui_default_fonts PRIVATE rynui_skia_raster_lib)
    target_compile_definitions(rynui_default_fonts PUBLIC RYNUI_HAS_PINNED_SVG_ICON_RASTER=1)
endif()
rynui_configure_cpp_target(rynui_default_fonts)
target_include_directories(rynui_default_fonts PUBLIC
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_link_libraries(
    rynui_default_fonts
    PUBLIC rynui_theme
    PRIVATE RynUI::PlatformFonts rynui_font)
endif()

add_library(rynui_text STATIC
    text/bidi_analysis.cpp
    text/text_engine.cpp
    text/text_caret_map.cpp
)
rynui_configure_cpp_target(rynui_text)
target_include_directories(rynui_text PUBLIC
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_link_libraries(rynui_text PUBLIC rynui_font rynui_string)
target_link_libraries(rynui_text PRIVATE rynui_text_boundary RynUI::SheenBidi)

add_library(rynui_reactive STATIC
    reactive/reactive.cpp
)
rynui_configure_cpp_target(rynui_reactive)
target_include_directories(rynui_reactive PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_compile_definitions(rynui_reactive PRIVATE
    RYNUI_VERSION_MAJOR=${PROJECT_VERSION_MAJOR}
    RYNUI_VERSION_MINOR=${PROJECT_VERSION_MINOR}
    RYNUI_VERSION_PATCH=${PROJECT_VERSION_PATCH}
)

add_library(rynui_input STATIC
    input/platform_input.cpp
    input/text_input_events.cpp
)
rynui_configure_cpp_target(rynui_input)
target_include_directories(rynui_input PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_input PUBLIC rynui_string)

add_library(rynui_text_boundary STATIC input/text_boundary.cpp)
rynui_configure_cpp_target(rynui_text_boundary)
target_include_directories(rynui_text_boundary PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_text_boundary PRIVATE RynUI::Utf8proc)
rynui_assert_direct_dependencies(rynui_text_boundary RynUI::Utf8proc)

add_library(rynui_text_editor STATIC input/text_editor.cpp input/text_history.cpp)
rynui_configure_cpp_target(rynui_text_editor)
target_include_directories(rynui_text_editor PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_text_editor PRIVATE rynui_text_boundary PUBLIC rynui_input)
rynui_assert_direct_dependencies(rynui_text_editor rynui_text_boundary rynui_input)

add_library(rynui_text_input_session STATIC input/text_input_session.cpp)
rynui_configure_cpp_target(rynui_text_input_session)
target_link_libraries(rynui_text_input_session PUBLIC rynui_text_editor)
rynui_assert_direct_dependencies(rynui_text_input_session rynui_text_editor)

add_library(rynui_text_clipboard_commands STATIC input/text_clipboard_commands.cpp)
rynui_configure_cpp_target(rynui_text_clipboard_commands)
target_link_libraries(rynui_text_clipboard_commands PUBLIC rynui_text_editor)
rynui_assert_direct_dependencies(rynui_text_clipboard_commands rynui_text_editor)

add_library(rynui_runtime STATIC
    runtime/ui_dispatcher.cpp
    runtime/component_host.cpp
    runtime/config_context.cpp
    runtime/component_mount.cpp
    runtime/frame_scheduler.cpp
    runtime/callback_frame_pump.cpp
    runtime/invalidation.cpp
    runtime/layout_style_adapter.cpp
    runtime/node_store.cpp
    runtime/runtime.cpp
)
rynui_configure_cpp_target(rynui_runtime)
target_include_directories(rynui_runtime PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_runtime
    PUBLIC rynui_theme
    PRIVATE rynui_animation rynui_reactive rynui_i18n
)

add_library(rynui_motion STATIC
    animation/motion_policy.cpp
)
rynui_configure_cpp_target(rynui_motion)
target_include_directories(rynui_motion PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_link_libraries(rynui_motion PRIVATE
    rynui_animation
    rynui_runtime
    rynui_theme
)

add_library(rynui_interaction STATIC
    input/focus_manager.cpp
    input/interaction_registry.cpp
    input/input_constraints.cpp
    input/pointer_router.cpp
)
rynui_configure_cpp_target(rynui_interaction)
target_include_directories(rynui_interaction PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_link_libraries(rynui_interaction PRIVATE rynui_input rynui_runtime)

add_library(rynui_layout STATIC
    layout/layout_engine.cpp
    layout/layout.cpp
)
rynui_configure_cpp_target(rynui_layout)
target_include_directories(rynui_layout PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_layout PRIVATE rynui_runtime)

add_library(rynui_image STATIC image/image_source.cpp)
rynui_configure_cpp_target(rynui_image)
target_include_directories(rynui_image PUBLIC "${PROJECT_SOURCE_DIR}/include" "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_image PRIVATE RynUI::StbImage)
rynui_assert_direct_dependencies(rynui_image RynUI::StbImage)
rynui_assert_core_link_closure(rynui_image)

add_library(rynui_graphics STATIC
    graphics/arc_cap.cpp
    graphics/image_scene.cpp
    graphics/glyph_atlas.cpp
    graphics/glyph_scene.cpp
    graphics/graphics.cpp
    graphics/color_field.cpp
    graphics/effect_paint.cpp
    graphics/quad_primitive.cpp
    graphics/quad_scene.cpp
    graphics/rounded_effect.cpp
)
rynui_configure_cpp_target(rynui_graphics)
target_include_directories(rynui_graphics PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_graphics PRIVATE rynui_font rynui_layout rynui_text)

add_library(rynui_text_scene STATIC
    text/text_scene_service.cpp
)
rynui_configure_cpp_target(rynui_text_scene)
target_include_directories(rynui_text_scene PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_text_scene PRIVATE
    rynui_graphics
    rynui_runtime
    rynui_text
)

add_library(rynui_qrcode_model STATIC component/qrcode_model.cpp)
rynui_configure_cpp_target(rynui_qrcode_model)
target_include_directories(rynui_qrcode_model PUBLIC "${PROJECT_SOURCE_DIR}/include" "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_qrcode_model PRIVATE RynUI::QrCodeGen PUBLIC rynui_string rynui_image)
rynui_assert_direct_dependencies(rynui_qrcode_model RynUI::QrCodeGen rynui_string rynui_image)
rynui_assert_core_link_closure(rynui_qrcode_model)

add_library(rynui_upload_model STATIC component/upload_model.cpp)
rynui_configure_cpp_target(rynui_upload_model)
target_include_directories(rynui_upload_model PUBLIC "${PROJECT_SOURCE_DIR}/include" "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_upload_model PUBLIC rynui_string)
rynui_assert_direct_dependencies(rynui_upload_model rynui_string)
rynui_assert_core_link_closure(rynui_upload_model)

add_library(rynui_components STATIC
    component/config_provider_component.cpp
    component/config_defaults.cpp
    component/i18n_context.cpp
    component/carousel_component.cpp
    component/decoration_component.cpp
    component/qrcode_component.cpp
    component/tour_component.cpp
    component/calendar_component.cpp
    component/date_picker_model.cpp
    component/date_picker_component.cpp
    component/form_validation.cpp
    component/form_values.cpp
    component/form_model.cpp
    component/descriptions_model.cpp
    component/descriptions_component.cpp
    component/timeline_model.cpp
    component/rate_model.cpp
    component/rate_component.cpp
    component/statistic_model.cpp
    component/statistic_component.cpp
    component/timeline_component.cpp
    component/avatar_component.cpp
    component/upload_component.cpp
    component/image_component.cpp
    component/image_model.cpp
    component/tree_model.cpp
    component/tree_component.cpp
    component/transfer_component.cpp
    component/cascader_component.cpp
    component/tree_select_component.cpp
    component/form_component.cpp
    component/feedback_component.cpp
    component/tag_badge_component.cpp
    component/button_component.cpp
    component/window_component_services.cpp
    component/window_overlay_stack.cpp
    component/input_component.cpp
    component/input_number_value.cpp
    component/input_number_model.cpp
    component/input_number_actions.cpp
    component/input_affix_action.cpp
    component/input_material_transition.cpp
    component/input_display.cpp
    component/otp_model.cpp
    component/select_model.cpp
    component/auto_complete_model.cpp
    component/auto_complete_component.cpp
    component/mentions_model.cpp
    component/mentions_component.cpp
    component/select_component.cpp
    component/picker_format.cpp
    component/time_picker_model.cpp
    component/time_picker_component.cpp
    component/menu_component.cpp
    component/dropdown_component.cpp
    component/card_component.cpp
    component/listy_component.cpp
    component/empty_result_component.cpp
    component/skeleton_model.cpp
    component/skeleton_component.cpp
    component/notice_model.cpp
    component/notice_component.cpp
    component/app_component.cpp
    component/app_panel_service.cpp
    component/confirm_action.cpp
    component/tabs_model.cpp
    component/modal_model.cpp
    component/drawer_model.cpp
    component/modal_component.cpp
    component/tabs_component.cpp
    component/pagination_component.cpp
    component/table_component.cpp
    component/collapse_component.cpp
    component/segmented_component.cpp
    component/anchor_component.cpp
    component/breadcrumb_component.cpp
    component/steps_component.cpp
    component/otp_component.cpp
    component/icon_vector.cpp
    component/selection_component.cpp
    component/color_picker_component.cpp
    component/color_picker_value.cpp
    component/slider_component.cpp
    component/tooltip_component.cpp
    component/popconfirm_model.cpp
    component/popconfirm_component.cpp
    component/popover_model.cpp
    component/popover_component.cpp
    component/search_component.cpp
    component/retained_surface_service.cpp
    component/component_scene.cpp
    component/default_theme.cpp
    component/float_button_component.cpp
    component/responsive_layout.cpp
    component/splitter_model.cpp
    component/splitter_component.cpp
    component/shell_layout_component.cpp
    component/flex_component.cpp
    component/grid_component.cpp
    component/masonry_component.cpp
    component/layout_component_context.cpp
    component/space_component.cpp
    component/space_compact.cpp
    component/space_addon.cpp
    component/text_component.cpp
    component/typography_component.cpp
    component/divider_component.cpp
    component/theme_component.cpp
)
rynui_configure_cpp_target(rynui_components)
target_include_directories(rynui_components PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_link_libraries(rynui_components PRIVATE
    rynui_text_boundary
    rynui_text_input_session
    rynui_text_clipboard_commands
    rynui_graphics
    rynui_image
    rynui_upload_model
    rynui_qrcode_model
    rynui_interaction
    rynui_layout
    rynui_motion
    rynui_reactive
    rynui_runtime
    rynui_text_scene
    rynui_theme
    rynui_i18n
    rynui_decimal
)

add_library(rynui_renderer_common STATIC
    renderer/common/composition_packing.cpp
    renderer/common/composition_resources.cpp
    renderer/common/cap_geometry_packing.cpp
    renderer/common/effect_paint_packing.cpp
    renderer/common/image_gpu_resources.cpp
    renderer/common/scene_capabilities.cpp
    renderer/common/scene_metrics.cpp
    renderer/common/scene_packing.cpp
    renderer/common/rounded_effect_packing.cpp
    renderer/common/quad_gpu_resources.cpp
    renderer/common/scene_resources.cpp
    renderer/common/glyph_gpu_resources.cpp
    renderer/common/rounded_effect_gpu_resources.cpp
    renderer/common/text_render_controller.cpp
)
rynui_configure_cpp_target(rynui_renderer_common)
target_include_directories(rynui_renderer_common PUBLIC
    "${PROJECT_SOURCE_DIR}/include" "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_renderer_common PUBLIC rynui_graphics rynui_text_scene)

if(RYNUI_HAS_BROWSER OR (BUILD_TESTING AND RYNUI_PLATFORM_BACKEND STREQUAL "HEADLESS"))
    add_library(rynui_renderer_canvas STATIC
        renderer/canvas/canvas_renderer.cpp
        renderer/canvas/composition.cpp
        renderer/canvas/frame.cpp
        renderer/canvas/storage.cpp
        renderer/canvas/textures.cpp
    )
    rynui_configure_cpp_target(rynui_renderer_canvas)
    target_link_libraries(rynui_renderer_canvas PUBLIC rynui_renderer_common)
    rynui_assert_portable_link_closure(rynui_renderer_canvas)
endif()

if("RECORDING" IN_LIST RYNUI_RENDER_BACKENDS)
    add_library(rynui_renderer_recording STATIC renderer/recording/recording_renderer.cpp)
    rynui_configure_cpp_target(rynui_renderer_recording)
    target_link_libraries(rynui_renderer_recording PUBLIC rynui_renderer_common)
    rynui_assert_portable_link_closure(rynui_renderer_recording)
endif()

if(RYNUI_HAS_SDL_HOST)
add_library(rynui_platform_sdl STATIC
    platform/sdl/file_services.cpp
    platform/sdl/sdl_event_adapter.cpp
    platform/sdl/platform_state.cpp
)
rynui_configure_cpp_target(rynui_platform_sdl)
target_include_directories(rynui_platform_sdl PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(rynui_platform_sdl PRIVATE SDL3::SDL3 PUBLIC rynui_input)
if(WIN32)
    # The locked SDL Windows clipboard backend does not publish HTML formats.
    target_link_libraries(rynui_platform_sdl PRIVATE user32)
endif()
endif()

if(RYNUI_HAS_SDL_GPU)
add_library(rynui_renderer_sdl STATIC
    renderer/sdl/gpu_binding.cpp
    renderer/sdl/frame_renderer.cpp
    renderer/sdl/quad_renderer.cpp
    renderer/sdl/scene_renderer.cpp
    renderer/sdl/scene_shape_coverage.cpp
)
rynui_configure_cpp_target(rynui_renderer_sdl)
if(BUILD_TESTING)
    target_compile_definitions(rynui_renderer_sdl PUBLIC RYNUI_SDL_TEST_HOOKS=1)
endif()
target_include_directories(rynui_renderer_sdl PUBLIC
    "${PROJECT_SOURCE_DIR}/include"
    "${CMAKE_CURRENT_SOURCE_DIR}"
)
target_link_libraries(rynui_renderer_sdl PRIVATE
    rynui_renderer_common
    rynui_graphics
    rynui_platform_sdl
    rynui_runtime
    rynui_text
    rynui_text_scene
    SDL3::SDL3
)
if(RYNUI_ENABLE_PINNED_SVG_ICON_RASTER)
    target_sources(rynui_renderer_sdl PRIVATE renderer/sdl/locked_shape_coverage.cpp)
    target_compile_definitions(rynui_renderer_sdl PRIVATE RYNUI_HAS_PINNED_SHAPE_COVERAGE=1)
    target_link_libraries(rynui_renderer_sdl PRIVATE rynui_skia_raster_lib)
endif()
if(WIN32)
    target_sources(rynui_renderer_sdl PRIVATE renderer/sdl/shader_resources_win32.cpp)
    target_link_libraries(rynui_renderer_sdl PRIVATE kernel32)
endif()
endif()

add_library(rynui INTERFACE)
add_library(RynUI::RynUI ALIAS rynui)
target_compile_features(rynui INTERFACE cxx_std_20)
target_include_directories(rynui INTERFACE
    "$<BUILD_INTERFACE:${PROJECT_SOURCE_DIR}/include>"
)
target_link_libraries(
    rynui
    INTERFACE
        rynui_components
        rynui_graphics
        rynui_reactive
        rynui_string
        rynui_theme
)

if(RYNUI_HAS_BROWSER)
    add_library(rynui_browser STATIC platform/browser/browser_host.cpp)
    add_library(RynUI::Browser ALIAS rynui_browser)
    rynui_configure_cpp_target(rynui_browser)
    target_link_libraries(rynui_browser PUBLIC RynUI::RynUI PRIVATE rynui_renderer_canvas)
    if("WEBGPU" IN_LIST RYNUI_RENDER_BACKENDS)
        add_library(rynui_renderer_webgpu STATIC renderer/webgpu/present.cpp)
        rynui_configure_cpp_target(rynui_renderer_webgpu)
        target_link_libraries(rynui_renderer_webgpu PRIVATE rynui_renderer_canvas)
        target_link_libraries(rynui_browser PRIVATE rynui_renderer_webgpu)
        target_compile_definitions(rynui_browser PRIVATE RYNUI_WEBGPU=1)
    endif()
    target_link_options(rynui_browser INTERFACE
        --no-entry -fwasm-exceptions -sMODULARIZE=1 -sEXPORT_ES6=1 -sENVIRONMENT=web
        -sALLOW_MEMORY_GROWTH=1 -sSTACK_SIZE=2097152 -sINITIAL_MEMORY=33554432
        -sEXPORTED_FUNCTIONS=_free -sEXPORTED_RUNTIME_METHODS=HEAPU8,stringToNewUTF8
    )
endif()

if(RYNUI_HAS_SDL_GPU)
    add_library(rynui_desktop STATIC desktop/desktop_host.cpp)
    add_library(RynUI::Desktop ALIAS rynui_desktop)
    rynui_configure_cpp_target(rynui_desktop)
    target_include_directories(rynui_desktop PUBLIC "$<BUILD_INTERFACE:${PROJECT_SOURCE_DIR}/include>")
    target_compile_definitions(rynui_desktop INTERFACE RYNUI_HAS_DESKTOP=1)
    target_link_libraries(rynui_desktop PRIVATE RynUI::RynUI rynui_default_fonts rynui_renderer_sdl SDL3::SDL3)
    rynui_assert_direct_dependencies(rynui_desktop RynUI::RynUI rynui_default_fonts rynui_renderer_sdl SDL3::SDL3)
endif()

rynui_assert_direct_dependencies(rynui_string)
rynui_assert_direct_dependencies(rynui_decimal rynui_string)
rynui_assert_direct_dependencies(rynui_i18n rynui_string rynui_decimal)
rynui_assert_direct_dependencies(rynui_theme)
rynui_assert_direct_dependencies(rynui_animation)
rynui_assert_direct_dependencies(rynui_font RynUI::FreeType RynUI::HarfBuzz)
if(TARGET rynui_default_fonts)
    set(rynui_default_font_dependencies RynUI::PlatformFonts rynui_font rynui_theme)
    if(TARGET rynui_platform_font_raster)
        list(APPEND rynui_default_font_dependencies rynui_platform_font_raster)
    endif()
    if(RYNUI_ENABLE_PINNED_SVG_ICON_RASTER)
        list(APPEND rynui_default_font_dependencies rynui_skia_raster_lib)
    endif()
    rynui_assert_direct_dependencies(rynui_default_fonts ${rynui_default_font_dependencies})
endif()
rynui_assert_direct_dependencies(rynui_text rynui_font rynui_string rynui_text_boundary RynUI::SheenBidi)
rynui_assert_direct_dependencies(rynui_reactive)
rynui_assert_direct_dependencies(rynui_input rynui_string)
rynui_assert_direct_dependencies(
    rynui_runtime rynui_animation rynui_reactive rynui_theme rynui_i18n)
rynui_assert_direct_dependencies(
    rynui_motion rynui_animation rynui_runtime rynui_theme)
rynui_assert_direct_dependencies(rynui_interaction rynui_input rynui_runtime)
rynui_assert_direct_dependencies(rynui_layout rynui_runtime)
rynui_assert_direct_dependencies(rynui_graphics rynui_font rynui_layout rynui_text)
rynui_assert_direct_dependencies(
    rynui_text_scene
    rynui_graphics
    rynui_runtime
    rynui_text
)
rynui_assert_direct_dependencies(
    rynui_components
    rynui_i18n
    rynui_decimal
    rynui_text_boundary
    rynui_text_input_session
    rynui_text_clipboard_commands
    rynui_graphics
    rynui_image
    rynui_upload_model
    rynui_qrcode_model
    rynui_interaction
    rynui_layout
    rynui_motion
    rynui_reactive
    rynui_runtime
    rynui_text_scene
    rynui_theme
)
rynui_assert_direct_dependencies(rynui_renderer_common rynui_graphics rynui_text_scene)
if(RYNUI_HAS_SDL_HOST)
    if(WIN32)
        rynui_assert_direct_dependencies(rynui_platform_sdl SDL3::SDL3 rynui_input user32)
    else()
        rynui_assert_direct_dependencies(rynui_platform_sdl SDL3::SDL3 rynui_input)
    endif()
endif()
if(RYNUI_HAS_SDL_GPU)
set(sdl_renderer_dependencies
    rynui_renderer_sdl
    rynui_renderer_common
    SDL3::SDL3
    rynui_graphics
    rynui_platform_sdl
    rynui_runtime
    rynui_text
    rynui_text_scene
)
if(WIN32)
    list(APPEND sdl_renderer_dependencies kernel32)
endif()
if(RYNUI_ENABLE_PINNED_SVG_ICON_RASTER)
    list(APPEND sdl_renderer_dependencies rynui_skia_raster_lib)
endif()
rynui_assert_direct_dependencies(${sdl_renderer_dependencies})
endif()
rynui_assert_direct_dependencies(
    rynui
    rynui_components
    rynui_graphics
    rynui_reactive
    rynui_string
    rynui_theme
)

foreach(core_target IN ITEMS rynui rynui_string rynui_decimal rynui_i18n rynui_theme rynui_animation rynui_font
        rynui_text rynui_reactive rynui_input rynui_text_boundary rynui_text_editor
        rynui_text_input_session rynui_text_clipboard_commands rynui_runtime rynui_motion
        rynui_interaction rynui_layout rynui_graphics rynui_text_scene rynui_components)
    rynui_assert_core_link_closure(${core_target})
endforeach()
rynui_assert_portable_link_closure(rynui_renderer_common)
