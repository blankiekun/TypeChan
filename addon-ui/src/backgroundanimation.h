/*
 * SPDX-FileCopyrightText: 2026 TypeChan contributors
 *
 * SPDX-License-Identifier: LGPL-2.1-or-later
 */
#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <thread>
#include <fcitx-utils/event.h>
#include <fcitx-utils/eventdispatcher.h>
#include <fcitx-utils/signals.h>
#include "animation.h"

namespace fcitx::classicui {
class Theme;
}

namespace typechan {

// Plays the background image of the input window. Everything except the
// decoding runs in the main thread.
class BackgroundAnimation {
public:
    explicit BackgroundAnimation(fcitx::EventLoop *eventLoop);

    // Forget the current image. Call it whenever the theme was loaded again.
    void reset(bool enabled);

    // Put the frame that is due now into the theme. Returns the time until the
    // next one, or nothing if there is nothing to wait for. The first call
    // after reset() starts decoding, so skins that are never shown cost
    // nothing.
    std::optional<uint64_t> advance(fcitx::classicui::Theme &theme);

    // Emitted when decoding is done.
    fcitx::Signal<void()> &ready() { return ready_; }

private:
    void start(const fcitx::classicui::Theme &theme);

    bool enabled_ = false;
    bool started_ = false;
    std::shared_ptr<const Animation> animation_;
    uint64_t startUsec_ = 0;
    std::optional<size_t> shown_;
    fcitx::Signal<void()> ready_;
    fcitx::EventDispatcher dispatcher_;
    // Last member: it is joined before anything it uses goes away.
    std::jthread worker_;
};

} // namespace typechan
