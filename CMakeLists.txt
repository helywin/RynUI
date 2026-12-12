cmake_minimum_required(VERSION 3.25)

project(RynUI VERSION 0.1.0 LANGUAGES C CXX)

list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/cmake")

include(RynUIMsvcDependencies)
include(RynUIArchitecture)
include(RynUIDependencies)
include(cmake/dependencies/RynUIUtf8proc.cmake)
include(cmake/dependencies/RynUIStbImage.cmake)
include(cmake/dependencies/RynUIQrCodeGen.cmake)
include(cmake/dependencies/RynUISheenBidi.cmake)
include(cmake/dependencies/RynUIPinnedLinuxFontRaster.cmake)
include(RynUIShaders)
include(CTest)

option(RYNUI_BUILD_EXAMPLES "Build RynUI examples" ON)
include(RynUIBackends)
if(RYNUI_HAS_BROWSER)
    # The C dependencies (including FreeType) and C++ code must agree
    # on the exception mechanism used for setjmp/longjmp.
    add_compile_options("$<$<COMPILE_LANGUAGE:C>:-sSUPPORT_LONGJMP=wasm>"
                        "$<$<COMPILE_LANGUAGE:CXX>:-fwasm-exceptions>")
    add_link_options(-fwasm-exceptions)
endif()
set(RYNUI_EXPECTED_TOOLCHAIN "" CACHE STRING "Expected compiler family for preset validation")
set_property(CACHE RYNUI_EXPECTED_TOOLCHAIN PROPERTY STRINGS "" msvc gcc clang emscripten)

if(PROJECT_IS_TOP_LEVEL)
    rynui_verify_build_contract()
endif()

if(RYNUI_HAS_SDL_HOST)
    rynui_resolve_sdl3()
    rynui_resolve_platform_font_service()
endif()
if(RYNUI_HAS_SDL_GPU)
    if(WIN32)
        enable_language(RC)
    endif()
    rynui_resolve_shadercross_host_tool(
        RYNUI_SHADERCROSS_COMMAND
        RYNUI_SHADERCROSS_DEPENDENCY)
    rynui_add_shader_targets(
        "${RYNUI_SHADERCROSS_COMMAND}"
        "${RYNUI_SHADERCROSS_DEPENDENCY}")
endif()
rynui_resolve_text_dependencies()
rynui_resolve_utf8proc()
rynui_resolve_stb_image()
rynui_resolve_qrcodegen()
rynui_resolve_sheenbidi()
rynui_resolve_pinned_linux_font_raster()
if((RYNUI_BUILD_EXAMPLES AND NOT RYNUI_HAS_BROWSER) OR BUILD_TESTING)
    rynui_resolve_validation_fonts(
        RYNUI_VALIDATION_LATIN_FONT_FILE
        RYNUI_VALIDATION_CJK_FONT_FILE
    )
endif()

add_subdirectory(src)

rynui_verify_public_api("${CMAKE_CURRENT_SOURCE_DIR}/include/ryn")
rynui_verify_core_includes("${CMAKE_CURRENT_SOURCE_DIR}/src")

if((RYNUI_BUILD_EXAMPLES OR BUILD_TESTING) AND NOT RYNUI_HAS_BROWSER)
    include(RynUIGallerySupport)
endif()
if(RYNUI_BUILD_EXAMPLES OR BUILD_TESTING)
    add_library(rynui_desktop_workflows STATIC
        examples/desktop/devices.cpp
        examples/desktop/devices_page.cpp
        examples/desktop/monitor.cpp
        examples/desktop/monitor_page.cpp
        examples/desktop/pages.cpp
    )
    rynui_configure_cpp_target(rynui_desktop_workflows)
    target_link_libraries(rynui_desktop_workflows PRIVATE RynUI::RynUI)
    target_include_directories(rynui_desktop_workflows PUBLIC "${PROJECT_SOURCE_DIR}/examples/desktop")
endif()

if(RYNUI_BUILD_EXAMPLES AND RYNUI_HAS_BROWSER)
    add_subdirectory(web)
elseif(RYNUI_BUILD_EXAMPLES)
    add_subdirectory(examples)
endif()

if(BUILD_TESTING)
    rynui_resolve_bidi_validation_fonts()
    add_subdirectory(tests)
endif()
