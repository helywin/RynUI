add_executable(rynui_showcase showcase.cpp orders.cpp board.cpp onboarding.cpp)
rynui_configure_cpp_target(rynui_showcase)
target_link_libraries(rynui_showcase PRIVATE RynUI::Browser rynui_desktop_workflows)
set_target_properties(rynui_showcase PROPERTIES SUFFIX ".mjs")
