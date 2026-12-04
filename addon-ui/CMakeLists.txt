cmake_minimum_required(VERSION 3.20)
project(typechan-ui VERSION 0.1.0)

if (NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE RelWithDebInfo)
endif()

find_package(ECM REQUIRED)
set(CMAKE_MODULE_PATH ${ECM_MODULE_PATH})
include(GNUInstallDirs)

# The copied code uses private headers and the memory layout of classes inside
# other addons, so it only works with the release it was copied from.
find_package(Fcitx5Core 5.1.25 EXACT REQUIRED)
find_package(Fcitx5Module REQUIRED COMPONENTS DBus NotificationItem Wayland XCB)
include("${FCITX_INSTALL_CMAKECONFIG_DIR}/Fcitx5Utils/Fcitx5CompilerSettings.cmake")

find_package(PkgConfig REQUIRED)
find_package(Threads REQUIRED)
find_package(Wayland 1.22 REQUIRED COMPONENTS Client Cursor)
find_package(WaylandScanner REQUIRED)
find_package(WaylandProtocols 1.46 REQUIRED)
find_package(XCB REQUIRED COMPONENTS XCB AUX ICCCM XINERAMA RANDR EWMH)
find_package(yoga REQUIRED)
pkg_get_variable(WAYLAND_PROTOCOLS_PKGDATADIR wayland-protocols pkgdatadir)
pkg_check_modules(UI REQUIRED IMPORTED_TARGET cairo cairo-xcb pango pangocairo
    gdk-pixbuf-2.0 librsvg-2.0 gio-2.0 gio-unix-2.0)

add_definitions(-DFCITX_GETTEXT_DOMAIN="fcitx5")
add_compile_options(-Wno-unused-parameter) # in the upstream Wayland code
include_directories(src upstream/src/lib upstream/src/frontend/waylandim)

foreach(dir core input-method input-method-v2 ext-background-effect
        fractional-scale-v1 viewporter tablet-v2 cursor-shape)
    add_subdirectory(upstream/src/lib/fcitx-wayland/${dir})
endforeach()

file(GLOB CLASSIC_SRCS CONFIGURE_DEPENDS upstream/src/ui/classic/*.cpp)
add_library(typechan-ui MODULE ${CLASSIC_SRCS} src/animation.cpp
    src/backgroundanimation.cpp)
# shortcut: GdkPixbuf deprecated its animation API in 2.44 but has no
# replacement, switch to libglycin if a release removes it.
set_source_files_properties(src/animation.cpp PROPERTIES
    COMPILE_OPTIONS -Wno-deprecated-declarations)
target_include_directories(typechan-ui PRIVATE upstream/src/ui/classic)
target_compile_definitions(typechan-ui PRIVATE FCITX_XCB_EWMH
    FCITX_VERSION_STRING="${Fcitx5Core_VERSION}")
target_link_libraries(typechan-ui PRIVATE
    Fcitx5::Core Fcitx5::Module::DBus Fcitx5::Module::NotificationItem
    Fcitx5::Module::Wayland Fcitx5::Module::XCB
    Fcitx5::Wayland::Core Fcitx5::Wayland::InputMethod
    Fcitx5::Wayland::InputMethodV2 Fcitx5::Wayland::ExtBackgroundEffect
    Fcitx5::Wayland::FractionalScale Fcitx5::Wayland::Viewporter
    Fcitx5::Wayland::CursorShape Wayland::Client Wayland::Cursor
    XCB::AUX XCB::ICCCM XCB::XINERAMA XCB::RANDR XCB::EWMH
    PkgConfig::UI yoga::yogacore Threads::Threads)

configure_file(typechan-ui.conf.in typechan-ui.conf @ONLY)
install(TARGETS typechan-ui DESTINATION "${CMAKE_INSTALL_LIBDIR}/fcitx5")
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/typechan-ui.conf"
        DESTINATION "${CMAKE_INSTALL_DATADIR}/fcitx5/addon")

include(CTest)
if (BUILD_TESTING)
    add_executable(testanimation tests/testanimation.cpp src/animation.cpp)
    target_link_libraries(testanimation PRIVATE Fcitx5::Utils PkgConfig::UI)
    add_test(NAME animation COMMAND testanimation)

    # A module can be linked and still miss symbols at run time.
    add_test(NAME loads COMMAND ldd -r $<TARGET_FILE:typechan-ui>)
    set_tests_properties(loads PROPERTIES
        FAIL_REGULAR_EXPRESSION "undefined symbol;not found")

    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    add_library(fakeversion MODULE tests/fakeversion.cpp)
    target_link_libraries(fakeversion PRIVATE Fcitx5::Core)
    add_test(NAME e2e COMMAND Python3::Interpreter
        ${CMAKE_CURRENT_SOURCE_DIR}/tests/e2e.py ${CMAKE_CURRENT_BINARY_DIR})
    set_tests_properties(e2e PROPERTIES SKIP_RETURN_CODE 77 TIMEOUT 180)
endif()
