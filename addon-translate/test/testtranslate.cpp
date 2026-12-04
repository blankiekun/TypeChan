// Runs the built addon in a private Fcitx 5 instance with its test frontend.
#include <csignal>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iterator>
#include <memory>
#include <string>
#include <utility>
#include <vector>
#include <fcitx-config/rawconfig.h>
#include <fcitx-utils/capabilityflags.h>
#include <fcitx-utils/event.h>
#include <fcitx-utils/key.h>
#include <fcitx-utils/log.h>
#include <fcitx/addonmanager.h>
#include <fcitx/candidatelist.h>
#include <fcitx/inputcontext.h>
#include <fcitx/inputcontextmanager.h>
#include <fcitx/inputpanel.h>
#include <fcitx/instance.h>
#include <fcitx/text.h>
#include <clipboard_public.h>
#include <testfrontend_public.h>

using namespace fcitx;

namespace {

// Everything Fcitx 5 reads or writes goes here, never to the user's files.
const std::filesystem::path configHome = [] {
    char dir[] = "/tmp/testtranslate-XXXXXX";
    FCITX_ASSERT(mkdtemp(dir));
    for (const auto *name :
         {"HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
          "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "FCITX_CONFIG_HOME",
          "FCITX_DATA_HOME"}) {
        setenv(name, dir, 1);
    }
    setenv("FCITX_ADDON_DIRS", ADDON_DIRS, 1);
    setenv("FCITX_DATA_DIRS", DATA_DIRS, 1);
    setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent", 1);
    unsetenv("WAYLAND_DISPLAY");
    unsetenv("DISPLAY");
    return std::filesystem::path(dir);
}();
Instance *instance;
AddonInstance *frontend;
ICUUID app, other;
std::unique_ptr<HandlerTableEntry<EventHandler>> engine;

// The format typechan/translate.py writes. Args are already quoted.
void configure(const std::vector<std::string> &args, int timeout = 10) {
    std::filesystem::create_directories(configHome / "conf");
    std::ofstream file(configHome / "conf/typechantranslate.conf");
    file << "Timeout=" << timeout << "\n\n[Hotkey]\n0=Control+Alt+J\n";
    if (!args.empty()) {
        file << "\n[Command]\n";
    }
    for (size_t i = 0; i < args.size(); i++) {
        file << i << "=" << args[i] << "\n";
    }
}

InputContext *ic(const ICUUID &uuid = app) {
    return instance->inputContextManager().findByUUID(uuid);
}

bool press(const std::string &key, const ICUUID &uuid = app) {
    return frontend->call<ITestFrontend::sendKeyEvent>(uuid, Key(key), false);
}

void expectCommit(const std::string &text) {
    frontend->call<ITestFrontend::pushCommitExpectation>(text);
}

void ask(const std::string &text) {
    FCITX_ASSERT(press("Control+Alt+j"));
    for (char c : text) {
        FCITX_ASSERT(press(std::string(1, c)));
    }
    FCITX_ASSERT(ic()->inputPanel().preedit().toString() == text);
    FCITX_ASSERT(press("Return"));
}

std::string message() { return ic()->inputPanel().auxDown().toString(); }

bool waiting() { return message().starts_with("Translating"); }

std::string candidate() {
    auto list = ic()->inputPanel().candidateList();
    return list && !list->empty() ? list->candidate(0).text().toString() : "";
}

// The command keeps its input in a file and prints answer, a printf format.
const auto promptFile = configHome / "prompt";

void configureRewrite(const std::string &answer, int code = 0) {
    configure({});
    std::ofstream(configHome / "answer") << answer;
    std::ofstream file(configHome / "conf/typechantranslate.conf",
                       std::ios::app);
    file << "\n[RewriteCommand]\n0=sh\n1=-c\n2=\"cat > '" << promptFile.string()
         << "'; cat '" << (configHome / "answer").string() << "'; exit " << code
         << "\"\n";
}

std::string sent() {
    std::ifstream file(promptFile);
    return {std::istreambuf_iterator<char>(file), {}};
}

void type(const std::string &text) {
    ic()->inputPanel().setClientPreedit(Text(text));
}

std::string typed() { return ic()->inputPanel().clientPreedit().toString(); }

// Whether the hotkey takes the text that was selected last.
bool takes(const std::string &selection) {
    instance->addonManager().addon("clipboard")->call<IClipboard::setPrimary>(
        "", selection);
    FCITX_ASSERT(press("Control+Alt+R"));
    const bool taken = candidate() == "More natural";
    FCITX_ASSERT(taken ||
                 message() == "Error: type or select some text first");
    FCITX_ASSERT(press("Escape"));
    return taken;
}

void around(const std::string &text, unsigned int cursor) {
    ic()->setCapabilityFlags(CapabilityFlag::SurroundingText);
    ic()->surroundingText().setText(text, cursor, cursor);
}

// Back to normal typing: nothing shown and keys reach the program.
void assertIdle(const ICUUID &uuid = app) {
    FCITX_ASSERT(ic(uuid)->inputPanel().empty());
    FCITX_ASSERT(!press("a", uuid));
}

const auto pidFile = configHome / "pid";

pid_t commandPid() {
    pid_t pid = 0;
    std::ifstream(pidFile) >> pid;
    return pid;
}

void configureSlow() {
    std::filesystem::remove(pidFile);
    configure({"sh", "-c", "\"echo $$ > '" + pidFile.string() +
                               "'; sleep 100; echo LATE\""});
}

// A step runs every 10 ms until it returns true.
std::vector<std::function<bool()>> steps;

void then(std::function<void()> action) {
    steps.push_back([action = std::move(action)] {
        action();
        return true;
    });
}

void addSteps() {
    then([] {
        // Off by default.
        FCITX_ASSERT(!press("Control+Alt+J"));
        assertIdle();

        configure({"tr", "a-z", "A-Z"});
        ask("hello");
        FCITX_ASSERT(waiting());
    });
    steps.push_back([] { return candidate() == "HELLO"; });
    then([] {
        expectCommit("HELLO");
        FCITX_ASSERT(press("Return"));
        assertIdle();

        // Select with the number key, after fixing the text.
        press("Control+Alt+J");
        for (const auto *key : {"c", "a", "r", "Left", "BackSpace", "u", "Home",
                                "Delete", "b", "End", "space", "1"}) {
            FCITX_ASSERT(press(key));
        }
        FCITX_ASSERT(ic()->inputPanel().preedit().toString() == "bur 1");
        press("Return");
    });
    steps.push_back([] { return candidate() == "BUR 1"; });
    then([] {
        FCITX_ASSERT(ic()->inputPanel().candidateList()->label(0).toString() ==
                     "1. ");
        expectCommit("BUR 1");
        FCITX_ASSERT(press("1"));
        assertIdle();

        // Switched off again, then on from Fcitx 5's own settings.
        configure({});
        FCITX_ASSERT(!press("Control+Alt+j"));
        auto *addon = instance->addonManager().addon("typechantranslate");
        RawConfig config;
        addon->getConfig()->save(config);
        config.setValueByPath("Command/0", "tr");
        config.setValueByPath("Command/1", "a-z");
        config.setValueByPath("Command/2", "A-Z");
        addon->setConfig(config);

        // Click on the candidate.
        ask("click");
    });
    steps.push_back([] { return candidate() == "CLICK"; });
    then([] {
        expectCommit("CLICK");
        auto list = ic()->inputPanel().candidateList();
        list->candidate(0).select(ic());
        assertIdle();

        // Esc while typing, with a result, and while waiting.
        press("Control+Alt+J");
        press("a");
        FCITX_ASSERT(press("Escape"));
        assertIdle();
        ask("no");
    });
    steps.push_back([] { return candidate() == "NO"; });
    then([] {
        FCITX_ASSERT(press("Escape"));
        assertIdle();
        configureSlow();
        ask("slow");
    });
    steps.push_back([] { return commandPid() > 0; });
    then([] {
        FCITX_ASSERT(waiting());
        FCITX_ASSERT(press("Return")); // Does not start a second one.
        FCITX_ASSERT(kill(commandPid(), 0) == 0);
        FCITX_ASSERT(press("Escape"));
        FCITX_ASSERT(kill(commandPid(), 0) == -1);
        assertIdle();

        // Typing while waiting goes back to the input line.
        configureSlow();
        ask("slow");
    });
    steps.push_back([] { return commandPid() > 0; });
    then([] {
        FCITX_ASSERT(press("e"));
        FCITX_ASSERT(!waiting());
        FCITX_ASSERT(ic()->inputPanel().preedit().toString() == "slowe");
        FCITX_ASSERT(kill(commandPid(), 0) == -1);
        press("Escape");

        // Moving to another program cancels.
        configureSlow();
        ask("slow");
    });
    steps.push_back([] { return commandPid() > 0; });
    then([] {
        ic()->focusOut();
        FCITX_ASSERT(kill(commandPid(), 0) == -1);
        assertIdle(other);
        assertIdle();

        // Becoming a password field cancels.
        configureSlow();
        ask("slow");
    });
    steps.push_back([] { return commandPid() > 0; });
    then([] {
        for (auto flag : {CapabilityFlag::Password, CapabilityFlag::Sensitive}) {
            ic()->setCapabilityFlags(flag);
            FCITX_ASSERT(kill(commandPid(), 0) == -1);
            FCITX_ASSERT(!press("Control+Alt+J"));
            assertIdle();
            ic()->setCapabilityFlags(CapabilityFlags());
        }

        // Errors, then another try from the same line.
        configure({"false"});
        ask("x");
    });
    steps.push_back([] {
        return message() == "Error: the command failed with code 1";
    });
    then([] {
        press("Escape");
        configure({"/nonexistent/command"});
        ask("x");
        FCITX_ASSERT(message() == "Error: cannot start the command: No such "
                                  "file or directory");
        press("Escape");
        configure({"true"});
        ask("x");
    });
    steps.push_back(
        [] { return message() == "Error: the command gave no text"; });
    then([] {
        press("Escape");
        configure({"printf", R"("\\377")"});
        ask("x");
    });
    steps.push_back([] {
        return message() == "Error: the command's output is not UTF-8 text";
    });
    then([] {
        press("Escape");
        configure({"sleep", "100"}, 1);
        ask("x");
    });
    steps.push_back([] { return message() == "Error: timed out"; });
    then([] {
        FCITX_ASSERT(press("Return"));
        FCITX_ASSERT(waiting());
        press("Escape");

        // Line breaks and escape codes never reach the program.
        configure({"printf", R"("\\n こん\\r\\n\\033にちは\\302\\205\\n")"});
        ask("x");
    });
    steps.push_back([] { return candidate() == "こん にちは"; });
    then([] {
        press("Escape");

        // Rewriting what is being typed. Nothing is sent before a choice.
        // The input method would take the hotkey.
        engine =
            instance->watchEvent<EventType::InputContextKeyEvent>(
                EventWatcherPhase::InputMethod, [](KeyEvent &event) {
                    FCITX_ASSERT(!event.key().states().test(KeyState::Alt));
                });
        configureRewrite("TEXT: 一つ目\nWHY: first\n\nTEXT: 件名：休み\n\n本文\n"
                         "WHY: second\nignored\n");
        std::filesystem::remove(promptFile);
        type("わたしは行くでした");
        FCITX_ASSERT(press("Control+Alt+R"));
        FCITX_ASSERT(typed() == "わたしは行くでした");
        FCITX_ASSERT(candidate() == "More natural");
        FCITX_ASSERT(ic()->inputPanel().candidateList()->size() == 5);
        FCITX_ASSERT(press("Down"));
        FCITX_ASSERT(press("Up"));
        FCITX_ASSERT(!std::filesystem::exists(promptFile));
        FCITX_ASSERT(press("Return"));
        FCITX_ASSERT(message().starts_with("Rewriting"));
    });
    steps.push_back([] { return candidate().starts_with("一つ目"); });
    then([] {
        FCITX_ASSERT(sent().find("native speaker") != std::string::npos);
        FCITX_ASSERT(sent().ends_with("\n\nわたしは行くでした\n"));
        FCITX_ASSERT(candidate() == "一つ目\n– first");
        FCITX_ASSERT(ic()->inputPanel().candidateList()->size() == 2);
        expectCommit("件名：休み\n\n本文");
        FCITX_ASSERT(press("2"));
        assertIdle();

        // A wish of one's own, after looking at the choices again.
        type("休みます");
        FCITX_ASSERT(press("Control+Alt+R"));
        FCITX_ASSERT(press("1"));
    });
    steps.push_back([] { return candidate().starts_with("一つ目"); });
    then([] {
        FCITX_ASSERT(press("BackSpace"));
        FCITX_ASSERT(candidate() == "More natural");
        for (char c : std::string("email")) {
            FCITX_ASSERT(press(std::string(1, c)));
        }
        FCITX_ASSERT(candidate().empty());
        FCITX_ASSERT(press("Return"));
    });
    steps.push_back([] { return candidate().starts_with("一つ目"); });
    then([] {
        FCITX_ASSERT(sent().find("as they ask: email\n") != std::string::npos);
        // Cancelling leaves what was being typed as it was.
        FCITX_ASSERT(press("Escape"));
        FCITX_ASSERT(typed() == "休みます");
        FCITX_ASSERT(!press("a"));
        ic()->inputPanel().reset();

        // No line breaks in a terminal.
        ic()->setCapabilityFlags(CapabilityFlag::Terminal);
        type("休みます");
        press("Control+Alt+R");
        press("1");
    });
    steps.push_back([] { return candidate().starts_with("一つ目"); });
    then([] {
        expectCommit("件名：休み 本文");
        press("2");
        ic()->setCapabilityFlags(CapabilityFlags());

        // Nothing to rewrite.
        FCITX_ASSERT(press("Control+Alt+R"));
        FCITX_ASSERT(message() == "Error: type or select some text first");
        FCITX_ASSERT(press("Return"));
        FCITX_ASSERT(press("Escape"));
        assertIdle();

        // Selected text. Old selections do not count in a text box.
        FCITX_ASSERT(takes("ページの文章"));
        around("前の文。選んだ文。次の文。", 4);
        FCITX_ASSERT(takes("選んだ文。"));
        around("前の文。選んだ文。次の文。", 9);
        FCITX_ASSERT(takes("選んだ文。"));
        FCITX_ASSERT(!takes("前に選んだ文。"));
        around("前の文。選んだ文。次の文。", 13);
        FCITX_ASSERT(!takes("選んだ文。"));
        around("一行目\n二行目", 0);
        FCITX_ASSERT(takes("一行目\n\n二行目\n"));
        around("", 0); // The message has been sent.
        FCITX_ASSERT(!takes("選んだ文。"));
        around("選んだ文。", 0);
        ic()->surroundingText().setCursor(0, 3); // Tells the selection itself.
        FCITX_ASSERT(takes(""));
        ic()->setCapabilityFlags(CapabilityFlags());
        ic()->surroundingText().invalidate();
        FCITX_ASSERT(!takes(""));

        configureRewrite("ERROR: The key is wrong\n", 1);
        type("x");
        press("Control+Alt+R");
        press("1");
    });
    steps.push_back([] { return message() == "Error: The key is wrong"; });
    then([] {
        press("Escape");
        configureRewrite("Sure! Here it is.");
        press("Control+Alt+R");
        press("1");
    });
    steps.push_back(
        [] { return message() == "Error: the answer was not usable, try again"; });
    then([] {
        press("Escape");
        ic()->inputPanel().reset();
        engine.reset();

        // The program closes while waiting.
        configureSlow();
        ask("slow");
    });
    steps.push_back([] { return commandPid() > 0; });
    then([] {
        frontend->call<ITestFrontend::destroyInputContext>(app);
        FCITX_ASSERT(kill(commandPid(), 0) == -1);
        assertIdle(other);

        // Fcitx 5 exits while waiting.
        app = other;
        configureSlow();
        ask("slow");
    });
    steps.push_back([] { return commandPid() > 0; });
}

} // namespace

int main() {
    {
        char arg0[] = "testtranslate";
        char arg1[] = "--disable=all";
        char arg2[] = "--enable=testfrontend,testui,clipboard,typechantranslate";
        char *argv[] = {arg0, arg1, arg2};
        Instance theInstance(3, argv);
        instance = &theInstance;
        instance->addonManager().registerDefaultLoader(nullptr);

        addSteps();
        size_t step = 0;
        int ticks = 0;
        auto timer = instance->eventLoop().addTimeEvent(
            CLOCK_MONOTONIC, now(CLOCK_MONOTONIC), 1000,
            [&](EventSourceTime *source, uint64_t) {
                if (!frontend) {
                    frontend = instance->addonManager().addon("testfrontend");
                    FCITX_ASSERT(frontend);
                    FCITX_ASSERT(
                        instance->addonManager().addon("typechantranslate"));
                    app = frontend->call<ITestFrontend::createInputContext>(
                        "app");
                    other = frontend->call<ITestFrontend::createInputContext>(
                        "other");
                    // Any commit that is not expected is now an error.
                    expectCommit("ready");
                    ic()->commitString("ready");
                }
                if (steps[step]()) {
                    step++;
                    ticks = 0;
                }
                FCITX_ASSERT(++ticks < 1000) << "stuck in step " << step;
                if (step == steps.size()) {
                    instance->exit();
                } else {
                    source->setNextInterval(10000);
                    source->setOneShot();
                }
                return true;
            });
        instance->exec();
        FCITX_ASSERT(step == steps.size());
    }
    FCITX_ASSERT(kill(commandPid(), 0) == -1);
    std::filesystem::remove_all(configHome);
    return 0;
}
