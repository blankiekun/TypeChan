#include <sys/wait.h>
#include <cerrno>
#include <csignal>
#include <filesystem>
#include <fstream>
#include <memory>
#include <optional>
#include <string>
#include <unistd.h>
#include <fcitx-utils/event.h>
#include <fcitx-utils/log.h>
#include "commandrunner.h"

using namespace fcitx;
using Status = CommandRunner::Status;
constexpr uint64_t Second = 1000000;

namespace {

CommandRunner::Result run(std::vector<std::string> args, std::string input = "",
                          uint64_t timeout = 10 * Second) {
    EventLoop loop;
    std::optional<CommandRunner::Result> result;
    CommandRunner runner;
    runner.start(loop, args, std::move(input), timeout, [&](const auto &r) {
        FCITX_ASSERT(!result);
        result = r;
        loop.exit();
    });
    if (!result) {
        loop.exec();
    }
    FCITX_ASSERT(result && !runner.running());
    return *result;
}

void sleepOnLoop(EventLoop &loop, uint64_t usec) {
    auto timer = loop.addTimeEvent(CLOCK_MONOTONIC, now(CLOCK_MONOTONIC) + usec,
                                   0, [&](EventSourceTime *, uint64_t) {
                                       loop.exit();
                                       return true;
                                   });
    loop.exec();
}

void assertNoChildren() {
    FCITX_ASSERT(waitpid(-1, nullptr, WNOHANG) == -1 && errno == ECHILD);
}

// Runs a shell that also starts a child, and returns the child's pid once both
// are up. The name must be unique to the caller.
std::vector<std::string> withChild(const std::string &pidFile) {
    std::filesystem::remove(pidFile);
    return {"sh", "-c", "sleep 100 & echo $! > \"$1.tmp\"; mv \"$1.tmp\" \"$1\"; wait",
            "sh", pidFile};
}

void assertDead(const std::string &pidFile) {
    pid_t pid = 0;
    std::ifstream(pidFile) >> pid;
    FCITX_ASSERT(pid > 0) << pidFile;
    // init reaps it, which can take a moment.
    for (int i = 0; i < 200 && kill(pid, 0) == 0; i++) {
        usleep(10000);
    }
    FCITX_ASSERT(kill(pid, 0) == -1 && errno == ESRCH);
}

} // namespace

int main() {
    // No SIGPIPE handling here: a broken pipe would kill this test.
    signal(SIGPIPE, SIG_DFL);

    auto r = run({"cat"}, "hello 世界");
    FCITX_ASSERT(r.status == Status::Exited && r.code == 0);
    FCITX_ASSERT(r.output == "hello 世界");

    // No shell: arguments arrive as they are.
    r = run({"printf", "%s|", "a b", "$HOME", "`id`", ""});
    FCITX_ASSERT(r.output == "a b|$HOME|`id`||") << r.output;

    // Input larger than a pipe, read slowly.
    r = run({"sh", "-c", "sleep 0.2; wc -c"}, std::string(1000000, 'x'));
    FCITX_ASSERT(r.output == "1000000\n") << r.output;

    r = run({"sh", "-c", "echo partial; exit 3"});
    FCITX_ASSERT(r.status == Status::Exited && r.code == 3);

    r = run({"sh", "-c", "kill -TERM $$"});
    FCITX_ASSERT(r.status == Status::Signaled && r.code == SIGTERM);

    r = run({"/nonexistent/command"});
    FCITX_ASSERT(r.status == Status::NotStarted && r.code == ENOENT);

    // Exits without reading stdin, with more input than the pipe holds.
    r = run({"echo", "early"}, std::string(1000000, 'x'));
    FCITX_ASSERT(r.status == Status::Exited && r.output == "early\n");

    // Closes stdin and goes on.
    r = run({"sh", "-c", "exec <&-; sleep 0.2; echo late"},
            std::string(1000000, 'x'));
    FCITX_ASSERT(r.status == Status::Exited && r.output == "late\n");

    // Closes stdout and goes on.
    r = run({"sh", "-c", "echo x; exec >&-; sleep 0.2; exit 4"});
    FCITX_ASSERT(r.status == Status::Exited && r.code == 4);

    // A background process that keeps stdout open does not delay the result.
    auto start = now(CLOCK_MONOTONIC);
    r = run({"sh", "-c", "sleep 3 & echo done"});
    FCITX_ASSERT(r.status == Status::Exited && r.output == "done\n");
    FCITX_ASSERT(now(CLOCK_MONOTONIC) - start < 2 * Second);

    r = run({"head", "-c", std::to_string(CommandRunner::MaxOutput),
             "/dev/zero"});
    FCITX_ASSERT(r.status == Status::Exited &&
                 r.output.size() == CommandRunner::MaxOutput);
    r = run({"cat", "/dev/zero"});
    FCITX_ASSERT(r.status == Status::TooMuchOutput && r.output.empty());

    // The command gets default signals and none of our other files.
    signal(SIGPIPE, SIG_IGN);
    int leak = dup(2);
    r = run({"sh", "-c", "ls /proc/self/fd | wc -l; grep SigIgn /proc/self/status"});
    FCITX_ASSERT(r.output == "4\nSigIgn:\t0000000000000000\n") << r.output;
    close(leak);
    signal(SIGPIPE, SIG_DFL);

    const auto dir = std::filesystem::temp_directory_path() /
                     ("testcommandrunner-" + std::to_string(getpid()));
    std::filesystem::create_directory(dir);

    start = now(CLOCK_MONOTONIC);
    r = run(withChild(dir / "timeout"), "", Second / 2);
    FCITX_ASSERT(r.status == Status::TimedOut);
    FCITX_ASSERT(now(CLOCK_MONOTONIC) - start < 2 * Second);
    assertDead(dir / "timeout");
    assertNoChildren();

    auto never = [](const CommandRunner::Result &) { FCITX_ASSERT(false); };
    {
        EventLoop loop;
        CommandRunner runner;
        runner.start(loop, withChild(dir / "cancel"), "", 10 * Second, never);
        FCITX_ASSERT(runner.running());
        sleepOnLoop(loop, Second / 2);
        runner.cancel();
        FCITX_ASSERT(!runner.running());
        assertDead(dir / "cancel");
        assertNoChildren();
    }
    {
        EventLoop loop;
        auto runner = std::make_unique<CommandRunner>();
        runner->start(loop, withChild(dir / "destroy"), "", 10 * Second, never);
        sleepOnLoop(loop, Second / 2);
        runner.reset();
        assertDead(dir / "destroy");
        assertNoChildren();
    }
    {
        // A second start() replaces the first. The callback may destroy the
        // runner.
        EventLoop loop;
        auto runner = std::make_unique<CommandRunner>();
        runner->start(loop, {"sleep", "100"}, "", 10 * Second, never);
        runner->start(loop, {"true"}, "", 10 * Second, [&](const auto &) {
            runner.reset();
            loop.exit();
        });
        loop.exec();
        FCITX_ASSERT(!runner);
        assertNoChildren();
    }
    std::filesystem::remove_all(dir);
    return 0;
}
