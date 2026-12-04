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
#include <span>
#include <stop_token>
#include <vector>
#include <cairo.h>
#include <fcitx-utils/misc.h>

namespace typechan {

// Skins are untrusted files. One that goes over a limit stays a still image.
struct AnimationLimits {
    size_t fileBytes = 16 << 20;
    size_t frames = 300;
    size_t framePixels = 1 << 20;
    size_t decodedBytes = 64 << 20;
    // Shortest time between two redraws, about 33 per second. Frames that are
    // due sooner are dropped, so the animation keeps its speed.
    uint64_t intervalUsec = 30000;
};

struct GifInfo {
    size_t width = 0;
    size_t height = 0;
    size_t frames = 0;
};

// Walks the block structure without decoding anything. GdkPixbuf cannot say how
// many frames there are, and the limits must hold before it allocates memory.
std::optional<GifInfo> scanGif(std::span<const uint8_t> data);

class Animation {
public:
    struct Position {
        size_t frame;
        uint64_t nextUsec; // Time left until the next frame is due.
    };

    // Returns null if this is not an animated GIF, is damaged, is over a limit,
    // or stop was requested. Safe to call from any thread.
    static std::shared_ptr<const Animation>
    decode(std::span<const uint8_t> gif, const std::stop_token &stop,
           const AnimationLimits &limits = {});

    size_t size() const { return frames_.size(); }
    cairo_surface_t *surface(size_t frame) const {
        return frames_[frame].surface.get();
    }

    // shortcut: always loops, honour the loop count of the file if real skins
    // turn out to depend on it.
    Position at(uint64_t elapsedUsec) const;

private:
    struct Frame {
        fcitx::UniqueCPtr<cairo_surface_t, cairo_surface_destroy> surface;
        uint64_t endUsec;
    };
    std::vector<Frame> frames_;
};

} // namespace typechan
