/*
 * SPDX-FileCopyrightText: 2026 TypeChan contributors
 *
 * SPDX-License-Identifier: LGPL-2.1-or-later
 */
#include "backgroundanimation.h"
#include <unistd.h>
#include <filesystem>
#include <stop_token>
#include <string_view>
#include <utility>
#include <vector>
#include <fcitx-utils/fs.h>
#include <fcitx-utils/standardpaths.h>
#include <fcitx-utils/unixfd.h>
#include "common.h"
#include "theme.h"

namespace typechan {

namespace {

std::shared_ptr<const Animation> load(const fcitx::UnixFD &file,
                                      const std::stop_token &stop) {
    // One byte more than allowed, so that decode() sees the file is too large.
    std::vector<uint8_t> data(AnimationLimits{}.fileBytes + 1);
    size_t size = 0;
    while (size < data.size()) {
        const auto n = fcitx::fs::safeRead(file.fd(), data.data() + size,
                                           data.size() - size);
        if (n < 0) {
            return nullptr;
        }
        if (n == 0) {
            break;
        }
        size += n;
    }
    data.resize(size);
    return Animation::decode(data, stop);
}

} // namespace

BackgroundAnimation::BackgroundAnimation(fcitx::EventLoop *eventLoop) {
    dispatcher_.attach(eventLoop);
}

void BackgroundAnimation::reset(bool enabled) {
    enabled_ = enabled;
    started_ = false;
    animation_.reset();
    shown_.reset();
    worker_.request_stop();
}

void BackgroundAnimation::start(const fcitx::classicui::Theme &theme) {
    const auto &image = *theme.inputPanel->background->image;
    if (image.empty()) {
        return;
    }
    // The same lookup as in the constructor of ThemeImage.
    auto file = fcitx::StandardPaths::global().open(
        fcitx::StandardPathsType::PkgData,
        std::filesystem::path("themes") / theme.name() / image,
        theme.isSystemTheme() ? fcitx::StandardPathsMode::System
                              : fcitx::StandardPathsMode::Default);
    char magic[4];
    if (!file.isValid() ||
        pread(file.fd(), magic, sizeof(magic), 0) != sizeof(magic) ||
        std::string_view(magic, sizeof(magic)) != "GIF8") {
        return;
    }
    worker_ = std::jthread([this, file = std::move(file)](
                               const std::stop_token &stop) {
        auto animation = load(file, stop);
        dispatcher_.schedule([this, animation = std::move(animation), stop]() {
            worker_.join();
            worker_ = {};
            if (!stop.stop_requested()) {
                animation_ = animation;
                startUsec_ = fcitx::now(CLOCK_MONOTONIC);
                if (animation) {
                    CLASSICUI_INFO() << "Playing background with "
                                     << animation->size() << " frames";
                } else {
                    CLASSICUI_INFO() << "Background stays still: not animated, "
                                        "damaged or over a limit";
                }
            }
            ready_();
        });
    });
}

std::optional<uint64_t>
BackgroundAnimation::advance(fcitx::classicui::Theme &theme) {
    if (!enabled_) {
        return std::nullopt;
    }
    // Still busy with the previous theme: ready() leads back here. Waiting for
    // it instead could block typing.
    if (!started_ && !worker_.joinable()) {
        started_ = true;
        start(theme);
    }
    if (!animation_) {
        return std::nullopt;
    }
    const auto [frame, next] =
        animation_->at(fcitx::now(CLOCK_MONOTONIC) - startUsec_);
    if (shown_ != frame) {
        shown_ = frame;
        theme.setInputPanelFrame(animation_->surface(frame));
    }
    return next;
}

} // namespace typechan
