include_guard(GLOBAL)

function(rynui_add_shader_targets shadercross_command shadercross_dependency)
    find_package(Python3 3.10 REQUIRED COMPONENTS Interpreter)
    set(shader_output_directory "${CMAKE_BINARY_DIR}/generated/shaders")
    set(effect_lock "${PROJECT_SOURCE_DIR}/shaders/rounded_effect.lock.yaml")
    set(effect_validator "${PROJECT_SOURCE_DIR}/tools/effect_shader_closure.py")

    set(shader_outputs)
    set(shader_filenames)
    foreach(shader_name IN ITEMS quad glyph rounded_effect rounded_effect_paint image
            quad_composition glyph_composition image_composition rounded_effect_composition rounded_effect_paint_composition masked_group backdrop_filter backdrop_composite)
        set(shader_source "${PROJECT_SOURCE_DIR}/shaders/${shader_name}.hlsl")
        set(shader_dependencies "${shader_source}")
        set(shader_validation ${CMAKE_COMMAND} -E true)
        if(shader_name MATCHES "^rounded_effect|_composition$|^masked_group$|^backdrop_")
            execute_process(COMMAND "${Python3_EXECUTABLE}" -B "${effect_validator}"
                --root "${PROJECT_SOURCE_DIR}" --entry "${shader_name}" --list-dependencies
                OUTPUT_VARIABLE shader_dependencies OUTPUT_STRIP_TRAILING_WHITESPACE
                COMMAND_ERROR_IS_FATAL ANY)
            set(shader_validation "${Python3_EXECUTABLE}" -B "${effect_validator}"
                --root "${PROJECT_SOURCE_DIR}" --lock "${effect_lock}" --entry "${shader_name}")
            foreach(dependency IN LISTS shader_dependencies)
                list(APPEND shader_validation --dependency "${dependency}")
            endforeach()
            list(APPEND shader_dependencies "${effect_lock}" "${effect_validator}")
        else()
            list(APPEND shader_dependencies "${PROJECT_SOURCE_DIR}/shaders/scene_pass.hlsli")
            if(shader_name STREQUAL "quad")
                list(APPEND shader_dependencies "${PROJECT_SOURCE_DIR}/shaders/rect_coverage.hlsli")
            endif()
        endif()
        foreach(shader_stage IN ITEMS vertex fragment)
            if(shader_stage STREQUAL "vertex")
                set(entry_point VSMain)
                set(stage_argument vertex)
                set(stage_define RYNUI_VERTEX_SHADER=1)
            else()
                set(entry_point PSMain)
                set(stage_argument fragment)
                set(stage_define RYNUI_FRAGMENT_SHADER=1)
            endif()
            set(shader_stage_validation ${shader_validation})
            if(shader_name MATCHES "^rounded_effect|_composition$|^masked_group$|^backdrop_")
                list(APPEND shader_stage_validation --stage "${shader_stage}" --define "${stage_define}")
            endif()

            foreach(shader_format IN ITEMS dxil spirv)
                if(shader_format STREQUAL "dxil")
                    set(destination_argument DXIL)
                    set(output_extension dxil)
                else()
                    set(destination_argument SPIRV)
                    set(output_extension spv)
                endif()

                set(shader_output
                    "${shader_output_directory}/${shader_name}.${shader_stage}.${output_extension}")
                add_custom_command(
                    OUTPUT "${shader_output}"
                    COMMAND ${CMAKE_COMMAND} -E make_directory "${shader_output_directory}"
                    COMMAND ${shader_stage_validation}
                    COMMAND "${shadercross_command}"
                        "${shader_source}"
                        -s HLSL
                        -d "${destination_argument}"
                        -t "${stage_argument}"
                        -e "${entry_point}"
                        "-D${stage_define}"
                        -I "${PROJECT_SOURCE_DIR}/shaders"
                        -o "${shader_output}"
                    DEPENDS ${shader_dependencies} ${shadercross_dependency}
                    COMMENT
                        "Compiling ${shader_name} ${shader_stage} shader to ${destination_argument}"
                    VERBATIM
                )
                list(APPEND shader_outputs "${shader_output}")
                list(APPEND shader_filenames "${shader_name}.${shader_stage}.${output_extension}")
            endforeach()
        endforeach()
    endforeach()

    foreach(shader_name IN ITEMS glyph rounded_effect rounded_effect_paint image
            quad_composition glyph_composition image_composition rounded_effect_composition rounded_effect_paint_composition masked_group backdrop_filter backdrop_composite)
        foreach(shader_stage IN ITEMS vertex fragment)
            if(shader_stage STREQUAL "vertex")
                set(entry_point VSMain)
            else()
                set(entry_point PSMain)
            endif()
            set(shader_reflection
                "${shader_output_directory}/${shader_name}.${shader_stage}.json")
            add_custom_command(
                OUTPUT "${shader_reflection}"
                COMMAND "${shadercross_command}"
                    "${shader_output_directory}/${shader_name}.${shader_stage}.spv"
                    -s SPIRV
                    -d JSON
                    -t "${shader_stage}"
                    -e "${entry_point}"
                    -o "${shader_reflection}"
                DEPENDS
                    "${shader_output_directory}/${shader_name}.${shader_stage}.spv"
                    ${shadercross_dependency}
                COMMENT "Reflecting ${shader_name} ${shader_stage} shader resources"
                VERBATIM
            )
            list(APPEND shader_outputs "${shader_reflection}")
        endforeach()
    endforeach()

    add_custom_target(rynui_shaders ALL DEPENDS ${shader_outputs})
    set(RYNUI_GENERATED_SHADER_DIRECTORY "${shader_output_directory}"
        CACHE INTERNAL "RynUI generated shader directory")
    set(RYNUI_BUILTIN_SHADER_FILENAMES "${shader_filenames}" CACHE INTERNAL "RynUI built-in shader files")
endfunction()

# Public entry for the final executable. Resource compilation belongs to its directory.
function(rynui_target_desktop target)
    if(NOT TARGET RynUI::Desktop)
        message(FATAL_ERROR "Desktop applications require the SDL and SDL_GPU backends")
    endif()
    if(WIN32 AND NOT CMAKE_RC_COMPILER_LOADED)
        message(FATAL_ERROR "Call enable_language(RC) in the application project before adding RynUI")
    endif()
    target_link_libraries("${target}" PRIVATE RynUI::Desktop)
    if(MSVC)
        target_compile_options("${target}" PRIVATE "$<$<COMPILE_LANGUAGE:CXX>:/utf-8>")
    endif()
    rynui_embed_target_shaders("${target}")
endfunction()

# Keep build-tree paths out of the runtime package. Installing is opt-in for consumers.
function(rynui_install_desktop)
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND TARGET RynUI::LibDecor)
        set_target_properties(${ARGN} PROPERTIES INSTALL_RPATH "$ORIGIN/../lib")
        file(REAL_PATH "${RYNUI_LIBDECOR_STAGE_PREFIX}/lib" libdecor_dir)
        install(DIRECTORY "${libdecor_dir}/" DESTINATION lib COMPONENT RynUIDesktop
            FILES_MATCHING PATTERN "libdecor-0.so.0*" PATTERN "pkgconfig" EXCLUDE PATTERN "libdecor" EXCLUDE)
        install(FILES "${RYNUI_LIBDECOR_PLUGIN_DIR}/libdecor-cairo.so"
            DESTINATION lib/libdecor/plugins-1 COMPONENT RynUIDesktop)
        set(launcher "${CMAKE_CURRENT_BINARY_DIR}/rynui-desktop-launcher")
        configure_file("${CMAKE_CURRENT_FUNCTION_LIST_DIR}/desktop-launcher.sh.in" "${launcher}" @ONLY NEWLINE_STYLE LF)
        foreach(target IN LISTS ARGN)
            install(PROGRAMS "${launcher}" DESTINATION . RENAME "$<TARGET_FILE_NAME:${target}>" COMPONENT RynUIDesktop)
        endforeach()
    endif()
    install(TARGETS ${ARGN} RUNTIME DESTINATION bin COMPONENT RynUIDesktop)
endfunction()

function(rynui_embed_target_shaders target)
    if(NOT TARGET "${target}")
        message(FATAL_ERROR "Cannot embed shaders for unknown target: ${target}")
    endif()
    get_target_property(target_type "${target}" TYPE)
    if(NOT target_type STREQUAL "EXECUTABLE")
        message(FATAL_ERROR "Built-in shader resources must be linked into the final executable")
    endif()
    get_target_property(already_embedded "${target}" RYNUI_EMBEDDED_SHADERS)
    if(already_embedded)
        message(FATAL_ERROR "Shaders are already embedded for ${target}")
    endif()
    set_target_properties("${target}" PROPERTIES RYNUI_EMBEDDED_SHADERS TRUE)
    set(shader_inputs)
    foreach(filename IN LISTS RYNUI_BUILTIN_SHADER_FILENAMES)
        list(APPEND shader_inputs "${RYNUI_GENERATED_SHADER_DIRECTORY}/${filename}")
    endforeach()
    set(resource_directory "${CMAKE_CURRENT_BINARY_DIR}/embedded_shaders/${target}")
    if(WIN32)
        set(resource_file "${resource_directory}/shaders.rc")
        configure_file("${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/renderer/sdl/shaders.rc.in"
            "${resource_file}" @ONLY)
        set_source_files_properties("${resource_file}" PROPERTIES OBJECT_DEPENDS "${shader_inputs}")
        target_sources("${target}" PRIVATE "${resource_file}")
    else()
        set(resource_file "${resource_directory}/shaders.cpp")
        set(resource_stamp "${resource_directory}/shaders.stamp")
        set(generator "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/EmbedBuiltinShaders.cmake")
        add_custom_command(
            OUTPUT "${resource_stamp}"
            BYPRODUCTS "${resource_file}"
            COMMAND "${CMAKE_COMMAND}" "-DSHADER_DIRECTORY=${RYNUI_GENERATED_SHADER_DIRECTORY}"
                "-DSHADER_FILES=${RYNUI_BUILTIN_SHADER_FILENAMES}" "-DOUTPUT=${resource_file}" -P "${generator}"
            COMMAND "${CMAKE_COMMAND}" -E touch "${resource_stamp}"
            DEPENDS ${shader_inputs} "${generator}"
            VERBATIM
        )
        set_source_files_properties("${resource_stamp}" PROPERTIES HEADER_FILE_ONLY TRUE)
        # Only the generated translation unit implements the private renderer contract.
        set_property(SOURCE "${resource_file}" APPEND PROPERTY INCLUDE_DIRECTORIES
            "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src")
        target_sources("${target}" PRIVATE "${resource_file}" "${resource_stamp}")
    endif()
    add_dependencies("${target}" rynui_shaders)
endfunction()
