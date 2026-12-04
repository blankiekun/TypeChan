#include "commandrunner.h"

#include <fcntl.h>
#include <poll.h>
#include <spawn.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#include <cerrno>
#include <csignal>
#include <ctime>
#include <utility>

using namespace fcitx;

namespace {

bool makePipe(UnixFD &readEnd, UnixFD &writeEnd) {
    int fds[2];
    if (pipe2(fds, O_CLOEXEC) < 0) {
        return false;
    }
    readEnd = UnixFD::own(fds[0]);
    writeEnd = UnixFD::own(fds[1]);
    return true;
}

// Returns 0 or an errno value.
int spawn(const std::vector<std::string> &args, int in, int out, pid_t *pid) {
    std::vector<char *> argv;
    for (const auto &arg : args) {
        argv.push_back(const_cast<char *>(arg.c_str()));
    }
    argv.push_back(nullptr);

    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    posix_spawn_file_actions_adddup2(&actions, in, STDIN_FILENO);
    posix_spawn_file_actions_adddup2(&actions, out, STDOUT_FILENO);
    posix_spawn_file_actions_addclosefrom_np(&actions, STDERR_FILENO + 1);

    // A new session is also a new process group, which cancel() kills. Fcitx 5
    // ignores SIGPIPE, and a command would inherit that.
    posix_spawnattr_t attr;
    posix_spawnattr_init(&attr);
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSID |
                                        POSIX_SPAWN_SETSIGDEF |
                                        POSIX_SPAWN_SETSIGMASK);
    sigset_t set;
    sigfillset(&set);
    posix_spawnattr_setsigdefault(&attr, &set);
    sigemptyset(&set);
    posix_spawnattr_setsigmask(&attr, &set);

    int err = posix_spawnp(pid, argv[0], &actions, &attr, argv.data(), environ);
    posix_spawnattr_destroy(&attr);
    posix_spawn_file_actions_destroy(&actions);
    return err;
}

// write() that fails with EPIPE without raising SIGPIPE in this process.
ssize_t writeNoSignal(int fd, const char *data, size_t size) {
    sigset_t pipeSet, old;
    sigemptyset(&pipeSet);
    sigaddset(&pipeSet, SIGPIPE);
    pthread_sigmask(SIG_BLOCK, &pipeSet, &old);
    ssize_t n = write(fd, data, size);
    int err = errno;
    if (n < 0 && err == EPIPE) {
        timespec zero{};
        sigtimedwait(&pipeSet, nullptr, &zero);
    }
    pthread_sigmask(SIG_SETMASK, &old, nullptr);
    errno = err;
    return n;
}

} // namespace

void CommandRunner::start(EventLoop &loop,
                          const std::vector<std::string> &args,
                          std::string input, uint64_t timeoutUsec,
                          Callback callback) {
    cancel();
    callback_ = std::move(callback);
    input_ = std::move(input);
    written_ = 0;
    output_.clear();

    UnixFD childIn, childOut;
    if (!makePipe(childIn, stdin_) || !makePipe(stdout_, childOut)) {
        return finish({Status::NotStarted, errno});
    }
    fcntl(stdin_.fd(), F_SETFL, O_NONBLOCK);
    fcntl(stdout_.fd(), F_SETFL, O_NONBLOCK);
    pid_t pid;
    if (int err = spawn(args, childIn.fd(), childOut.fd(), &pid)) {
        return finish({Status::NotStarted, err});
    }
    pid_ = pid;
    pidFd_ = UnixFD::own(syscall(SYS_pidfd_open, pid_, 0));
    if (!pidFd_.isValid()) {
        return finish({Status::NotStarted, errno});
    }

    exitEvent_ = loop.addIOEvent(pidFd_.fd(), IOEventFlag::In,
                                 [this](EventSourceIO *, int, IOEventFlags) {
                                     exited();
                                     return true;
                                 });
    writeEvent_ = loop.addIOEvent(stdin_.fd(), IOEventFlag::Out,
                                  [this](EventSourceIO *, int, IOEventFlags) {
                                      writeInput();
                                      return true;
                                  });
    readEvent_ = loop.addIOEvent(stdout_.fd(), IOEventFlag::In,
                                 [this](EventSourceIO *, int, IOEventFlags) {
                                     if (!readOutput()) {
                                         finish({Status::TooMuchOutput});
                                     }
                                     return true;
                                 });
    timeoutEvent_ = loop.addTimeEvent(
        CLOCK_MONOTONIC, now(CLOCK_MONOTONIC) + timeoutUsec, 0,
        [this](EventSourceTime *, uint64_t) {
            finish({Status::TimedOut});
            return true;
        });
}

void CommandRunner::cancel() {
    callback_ = nullptr;
    exitEvent_.reset();
    writeEvent_.reset();
    readEvent_.reset();
    timeoutEvent_.reset();
    stdin_.reset();
    stdout_.reset();
    if (pid_ > 0) {
        // shortcut: a command that starts its own session escapes this; use a
        // cgroup if that ever matters.
        kill(-pid_, SIGKILL);
        // Dies at once as a rule. If not, typing must not wait for it: Fcitx 5
        // itself reaps leftover children two seconds after SIGCHLD.
        pollfd fd{pidFd_.fd(), POLLIN, 0};
        if (pidFd_.isValid()) {
            poll(&fd, 1, 20);
        }
        waitpid(pid_, nullptr, WNOHANG);
        pid_ = -1;
    }
    pidFd_.reset();
}

void CommandRunner::writeInput() {
    while (written_ < input_.size()) {
        ssize_t n = writeNoSignal(stdin_.fd(), input_.data() + written_,
                                  input_.size() - written_);
        if (n >= 0) {
            written_ += n;
        } else if (errno == EAGAIN) {
            return;
        } else if (errno != EINTR) {
            break; // It stopped reading, which is not an error in itself.
        }
    }
    writeEvent_.reset();
    stdin_.reset();
}

// Returns false if there is more output than allowed.
bool CommandRunner::readOutput() {
    char buffer[MaxOutput];
    while (true) {
        ssize_t n = read(stdout_.fd(), buffer, sizeof(buffer));
        if (n > 0) {
            output_.append(buffer, n);
            if (output_.size() > MaxOutput) {
                return false;
            }
        } else if (n == 0) {
            readEvent_.reset(); // Closed, but the command may still run.
            return true;
        } else if (errno != EINTR) {
            return true;
        }
    }
}

// Ends on exit and not on end of output, so a helper left in the background
// with stdout open does not hold up the result.
void CommandRunner::exited() {
    if (!readOutput()) {
        return finish({Status::TooMuchOutput});
    }
    int status;
    pid_t pid = waitpid(pid_, &status, WNOHANG);
    if (pid == 0) {
        return;
    }
    pid_ = -1;
    if (pid < 0) {
        // Fcitx 5's own waitpid(-1) got there first.
        finish({Status::Failed});
    } else if (WIFEXITED(status)) {
        finish({Status::Exited, WEXITSTATUS(status), std::move(output_)});
    } else {
        finish({Status::Signaled, WTERMSIG(status)});
    }
}

void CommandRunner::finish(Result result) {
    auto callback = std::move(callback_);
    cancel();
    callback(result);
}
