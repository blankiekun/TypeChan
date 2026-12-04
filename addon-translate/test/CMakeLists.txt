find_package(Fcitx5Module REQUIRED COMPONENTS Clipboard TestFrontend)

add_executable(testcommandrunner testcommandrunner.cpp ../commandrunner.cpp)
target_include_directories(testcommandrunner PRIVATE ..)
target_link_libraries(testcommandrunner Fcitx5::Utils)
add_test(NAME commandrunner COMMAND testcommandrunner)

add_executable(testtranslate testtranslate.cpp)
target_link_libraries(testtranslate Fcitx5::Core Fcitx5::Module::Clipboard Fcitx5::Module::TestFrontend)
add_dependencies(testtranslate typechantranslate)
add_test(NAME translate COMMAND testtranslate)
# The .conf files that Fcitx 5.1.25 installs for its test addons do not load:
# they still contain "core:@PROJECT_VERSION@".
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/data/addon/testfrontend.conf"
     "[Addon]\nName=testfrontend\nType=SharedLibrary\nLibrary=libtestfrontend\nCategory=Frontend\n")
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/data/addon/testui.conf"
     "[Addon]\nName=testui\nType=SharedLibrary\nLibrary=libtestui\nCategory=UI\n")
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/data/addon/clipboard.conf"
     "[Addon]\nName=clipboard\nType=SharedLibrary\nLibrary=libclipboard\nCategory=Module\n")
target_compile_definitions(testtranslate PRIVATE
    ADDON_DIRS="${PROJECT_BINARY_DIR}:${FCITX_INSTALL_CMAKECONFIG_DIR}/../fcitx5"
    DATA_DIRS="${PROJECT_BINARY_DIR}:${CMAKE_CURRENT_BINARY_DIR}/data")
set_tests_properties(commandrunner translate PROPERTIES TIMEOUT 60)
