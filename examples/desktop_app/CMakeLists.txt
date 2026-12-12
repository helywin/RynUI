cmake_minimum_required(VERSION 3.25)
project(Desk LANGUAGES C CXX)

if(WIN32)
    enable_language(RC)
endif()

set(RYNUI_SOURCE_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../.." CACHE PATH "Path to RynUI sources")
set(RYNUI_BUILD_EXAMPLES OFF)
set(BUILD_TESTING OFF)
add_subdirectory("${RYNUI_SOURCE_DIR}" rynui)

add_executable(desk main.cpp)
rynui_target_desktop(desk)
rynui_install_desktop(desk)
