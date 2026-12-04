#pragma once

#include <sys/types.h>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>
#include <fcitx-utils/event.h>
#include <fcitx-utils/unixfd.h>

// Runs one command at a time on the event loop: text to stdin, stdout back.
class CommandRunner {
public:
    static constexpr size_t MaxOutput = 32768;

    enum class Status {
        Exited,    // code is the exit code
        Signaled,  // code is the signal
        NotStarted, // code is an errno value
        Failed,    // the exit code could not be read
        TimedOut,
        TooMuchOutput,
    };
    struct Result {
        Status status;
        int code = 0;
        std::string output = {};
    };
    using Callback = std::function<void(const Result &)>;

    CommandRunner() = default;
    CommandRunner(const CommandRunner &) = delete;
    ~CommandRunner() { cancel(); }

    // args must not be empty. Cancels a command that is still running. The
    // callback is called once, before start() returns if the command cannot be
    // started. It may destroy the runner.
    void start(fcitx::EventLoop &loop,
               const std::vector<std::string> &args, std::string input,
               uint64_t timeoutUsec, Callback callback);
    // Kills the command and everything it started. The callback is not called.
    void cancel();
    bool running() const { return pid_ > 0; }

private:
    void writeInput();
    bool readOutput();
    void exited();
    void finish(Result result);

    pid_t pid_ = -1;
    fcitx::UnixFD pidFd_, stdin_, stdout_;
    std::unique_ptr<fcitx::EventSourceIO> exitEvent_, writeEvent_, readEvent_;
    std::unique_ptr<fcitx::EventSourceTime> timeoutEvent_;
    std::string input_, output_;
    size_t written_ = 0;
    Callback callback_;
};
