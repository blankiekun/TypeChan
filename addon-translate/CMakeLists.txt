cmake_minimum_required(VERSION 3.21)
# Configure with -DCMAKE_INSTALL_PREFIX=/usr, or Fcitx 5 will not find the addon.
project(typechan-translate VERSION 0.1.0 LANGUAGES CXX)

# shortcut: needs Fcitx 5.1.25 for TempMode; watch key events directly to support older distros.
find_package(Fcitx5Core 5.1.25 REQUIRED)
include(GNUInstallDirs)
include("${FCITX_INSTALL_CMAKECONFIG_DIR}/Fcitx5Utils/Fcitx5CompilerSettings.cmake")

add_fcitx5_addon(typechantranslate translate.cpp commandrunner.cpp)
target_link_libraries(typechantranslate Fcitx5::Core Fcitx5::Config Fcitx5::Utils)
install(TARGETS typechantranslate DESTINATION "${FCITX_INSTALL_ADDONDIR}")
configure_file(typechantranslate.conf.in addon/typechantranslate.conf @ONLY)
install(FILES "${CMAKE_CURRENT_BINARY_DIR}/addon/typechantranslate.conf"
        DESTINATION "${FCITX_INSTALL_PKGDATADIR}/addon")

include(CTest)
if(BUILD_TESTING)
    add_subdirectory(test)
endif()
