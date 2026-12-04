/*
 * SPDX-FileCopyrightText: 2026 TypeChan contributors
 *
 * SPDX-License-Identifier: LGPL-2.1-or-later
 */
#include "animation.h"
#include <algorithm>
#include <cstring>
#include <utility>
#include <gdk-pixbuf/gdk-pixbuf.h>
#include <gio/gio.h>

namespace typechan {

namespace {

template <typename T>
using GObjectPtr = fcitx::UniqueCPtr<T, g_object_unref>;

class Reader {
public:
    explicit Reader(std::span<const uint8_t> data) : data_(data) {}

    bool atEnd() const { return data_.empty(); }
    bool ok() const { return ok_; }

    std::span<const uint8_t> take(size_t n) {
        if (n > data_.size()) {
            ok_ = false;
            data_ = {};
            return {};
        }
        auto result = data_.first(n);
        data_ = data_.subspan(n);
        return result;
    }

    size_t byte() {
        auto b = take(1);
        return b.empty() ? 0 : b[0];
    }

    size_t word() {
        auto low = byte();
        return low | (byte() << 8);
    }

    void skipColorTable(size_t flags) {
        if (flags & 0x80) {
            take(size_t{3} << ((flags & 7) + 1));
        }
    }

    void skipSubBlocks() {
        while (auto n = byte()) {
            take(n);
        }
    }

private:
    std::span<const uint8_t> data_;
    bool ok_ = true;
};

// Same conversion as pixBufToPixmap() in theme.cpp, so that the first frame
// looks exactly like the still image it replaces.
cairo_surface_t *toSurface(GdkPixbuf *image) {
    const int width = gdk_pixbuf_get_width(image);
    const int height = gdk_pixbuf_get_height(image);
    const int channels = gdk_pixbuf_get_n_channels(image);
    auto *surface = cairo_image_surface_create(
        channels == 3 ? CAIRO_FORMAT_RGB24 : CAIRO_FORMAT_ARGB32, width,
        height);
    if (cairo_surface_status(surface) != CAIRO_STATUS_SUCCESS) {
        return surface;
    }
    const auto multiply = [](uint32_t color, uint32_t alpha) {
        const uint32_t t = (color * alpha) + 0x80;
        return ((t >> 8) + t) >> 8;
    };
    for (int y = 0; y < height; y++) {
        const auto *source =
            gdk_pixbuf_read_pixels(image) +
            (static_cast<size_t>(y) * gdk_pixbuf_get_rowstride(image));
        auto *target =
            cairo_image_surface_get_data(surface) +
            (static_cast<size_t>(y) * cairo_image_surface_get_stride(surface));
        for (int x = 0; x < width; x++, source += channels, target += 4) {
            const uint32_t alpha = channels == 3 ? 0xFF : source[3];
            const uint32_t pixel = (alpha << 24) |
                                   (multiply(source[0], alpha) << 16) |
                                   (multiply(source[1], alpha) << 8) |
                                   multiply(source[2], alpha);
            memcpy(target, &pixel, sizeof(pixel));
        }
    }
    cairo_surface_mark_dirty(surface);
    return surface;
}

} // namespace

std::optional<GifInfo> scanGif(std::span<const uint8_t> data) {
    Reader reader(data);
    auto magic = reader.take(6);
    if (magic.empty() || (memcmp(magic.data(), "GIF87a", 6) != 0 &&
                          memcmp(magic.data(), "GIF89a", 6) != 0)) {
        return std::nullopt;
    }
    GifInfo info;
    info.width = reader.word();
    info.height = reader.word();
    const auto flags = reader.byte();
    reader.take(2);
    reader.skipColorTable(flags);

    // Many files in the wild lack the 0x3B trailer, so the end of the data
    // between two blocks is fine too.
    while (reader.ok() && !reader.atEnd()) {
        const auto block = reader.byte();
        if (block == 0x3B) {
            break;
        }
        if (block == 0x21) {
            reader.byte();
        } else if (block == 0x2C) {
            const auto left = reader.word();
            const auto top = reader.word();
            const auto width = reader.word();
            const auto height = reader.word();
            // A frame larger than the canvas would get around the pixel limit.
            if (left + width > info.width || top + height > info.height) {
                return std::nullopt;
            }
            reader.skipColorTable(reader.byte());
            reader.byte();
            info.frames++;
        } else {
            return std::nullopt;
        }
        reader.skipSubBlocks();
    }
    if (!reader.ok() || !info.width || !info.height || !info.frames) {
        return std::nullopt;
    }
    return info;
}

std::shared_ptr<const Animation>
Animation::decode(std::span<const uint8_t> gif, const std::stop_token &stop,
                  const AnimationLimits &limits) {
    if (gif.size() > limits.fileBytes) {
        return nullptr;
    }
    const auto info = scanGif(gif);
    if (!info || info->frames < 2 || info->frames > limits.frames ||
        info->width * info->height > limits.framePixels ||
        info->width * info->height * 4 * info->frames > limits.decodedBytes) {
        return nullptr;
    }

    GObjectPtr<GInputStream> stream(g_memory_input_stream_new_from_data(
        gif.data(), static_cast<gssize>(gif.size()), nullptr));
    GObjectPtr<GdkPixbufAnimation> source(gdk_pixbuf_animation_new_from_stream(
        stream.get(), nullptr, nullptr));
    if (!source) {
        return nullptr;
    }

    auto animation = std::make_shared<Animation>();
    auto &frames = animation->frames_;
    uint64_t start = 0;
    uint64_t keptStart = 0;

    GTimeVal time{0, 0};
    GObjectPtr<GdkPixbufAnimationIter> iter(
        gdk_pixbuf_animation_get_iter(source.get(), &time));
    for (size_t i = 0; iter && i < info->frames; i++) {
        if (stop.stop_requested()) {
            return nullptr;
        }
        int delay = gdk_pixbuf_animation_iter_get_delay_time(iter.get());
        if (delay <= 0) {
            delay = 100;
        }
        if (frames.empty() || start - keptStart >= limits.intervalUsec) {
            auto *pixbuf = gdk_pixbuf_animation_iter_get_pixbuf(iter.get());
            if (!pixbuf ||
                std::cmp_not_equal(gdk_pixbuf_get_width(pixbuf), info->width) ||
                std::cmp_not_equal(gdk_pixbuf_get_height(pixbuf),
                                   info->height)) {
                return nullptr;
            }
            frames.push_back({.surface = {}, .endUsec = 0});
            frames.back().surface.reset(toSurface(pixbuf));
            if (cairo_surface_status(frames.back().surface.get()) !=
                CAIRO_STATUS_SUCCESS) {
                return nullptr;
            }
            keptStart = start;
        }
        start += static_cast<uint64_t>(delay) * 1000;
        frames.back().endUsec = start;
        g_time_val_add(&time, static_cast<glong>(delay) * 1000);
        gdk_pixbuf_animation_iter_advance(iter.get(), &time);
    }

    // The last frame is followed by the first one, so it has to last as well.
    if (frames.size() > 1 && start - keptStart < limits.intervalUsec) {
        frames.pop_back();
        frames.back().endUsec = start;
    }
    if (frames.size() < 2) {
        return nullptr;
    }
    return animation;
}

Animation::Position Animation::at(uint64_t elapsedUsec) const {
    const auto time = elapsedUsec % frames_.back().endUsec;
    const auto iter = std::ranges::upper_bound(frames_, time, {},
                                               &Animation::Frame::endUsec);
    return {.frame = static_cast<size_t>(iter - frames_.begin()),
            .nextUsec = iter->endUsec - time};
}

} // namespace typechan
