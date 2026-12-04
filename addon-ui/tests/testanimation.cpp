/*
 * SPDX-FileCopyrightText: 2026 TypeChan contributors
 *
 * SPDX-License-Identifier: LGPL-2.1-or-later
 */
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <stop_token>
#include <thread>
#include <vector>
#include "animation.h"

using namespace typechan;

namespace {

#define CHECK(...)                                                             \
    do {                                                                       \
        if (!(__VA_ARGS__)) {                                                  \
            std::cerr << __FILE__ << ":" << __LINE__ << ": " #__VA_ARGS__      \
                      << "\n";                                                 \
            std::exit(1);                                                      \
        }                                                                      \
    } while (0)

using Bytes = std::vector<uint8_t>;

void append(Bytes &out, std::initializer_list<int> bytes) {
    for (int byte : bytes) {
        out.push_back(static_cast<uint8_t>(byte));
    }
}

// Palette: 0 red, 1 green, 2 blue, 3 white.
constexpr uint32_t Colors[] = {0xFFFF0000, 0xFF00FF00, 0xFF0000FF, 0xFFFFFFFF};

Bytes gifHeader(int width, int height) {
    Bytes gif{'G', 'I', 'F', '8', '9', 'a'};
    append(gif, {width & 255, width >> 8, height & 255, height >> 8, 0x91, 0, 0});
    append(gif, {255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 255});
    return gif;
}

// One frame filled with a single color. A clear code before every pixel keeps
// all LZW codes 3 bits wide, so no real compressor is needed.
void addFrame(Bytes &gif, int width, int height, int color, int centiseconds) {
    append(gif, {0x21, 0xF9, 4, 0, centiseconds & 255, centiseconds >> 8, 0, 0});
    append(gif, {0x2C, 0, 0, 0, 0, width & 255, width >> 8, height & 255,
                 height >> 8, 0, 2});
    Bytes codes;
    uint32_t bits = 0;
    int count = 0;
    const auto put = [&](int code) {
        bits |= static_cast<uint32_t>(code) << count;
        for (count += 3; count >= 8; count -= 8, bits >>= 8) {
            codes.push_back(bits & 255);
        }
    };
    for (int i = 0; i < width * height; i++) {
        put(4);
        put(color);
    }
    put(5);
    codes.push_back(bits & 255);
    for (size_t i = 0; i < codes.size(); i += 255) {
        const auto n = std::min<size_t>(255, codes.size() - i);
        gif.push_back(n);
        gif.insert(gif.end(), codes.begin() + i, codes.begin() + i + n);
    }
    gif.push_back(0);
}

Bytes makeGif(const std::vector<int> &centiseconds, int width = 8,
              int height = 6) {
    auto gif = gifHeader(width, height);
    for (size_t i = 0; i < centiseconds.size(); i++) {
        addFrame(gif, width, height, i % 4, centiseconds[i]);
    }
    gif.push_back(0x3B);
    return gif;
}

auto decode(const Bytes &gif, const AnimationLimits &limits = {}) {
    return Animation::decode(gif, std::stop_token{}, limits);
}

uint32_t firstPixel(const Animation &animation, size_t frame) {
    return *reinterpret_cast<uint32_t *>(
        cairo_image_surface_get_data(animation.surface(frame)));
}

void testSchedule() {
    auto animation = decode(makeGif({10, 20, 5}));
    CHECK(animation && animation->size() == 3);
    for (size_t i = 0; i < 3; i++) {
        CHECK(firstPixel(*animation, i) == Colors[i]);
    }
    const auto expect = [&](uint64_t ms, size_t frame, uint64_t nextMs) {
        const auto position = animation->at(ms * 1000);
        CHECK(position.frame == frame);
        CHECK(position.nextUsec == nextMs * 1000);
    };
    expect(0, 0, 100);
    expect(99, 0, 1);
    expect(100, 1, 200);
    expect(250, 1, 50);
    expect(300, 2, 50);
    // Loops, and a late redraw lands on the frame that is due by then.
    expect(350, 0, 100);
    expect(350 * 1000 + 120, 1, 180);
}

void testRateLimit() {
    // 10 ms per frame: only the frames at 0, 30 and 60 ms are kept, the speed
    // stays the same.
    auto animation = decode(makeGif({1, 1, 1, 1, 1, 1, 1, 1, 1}));
    CHECK(animation && animation->size() == 3);
    CHECK(firstPixel(*animation, 1) == Colors[3]);
    CHECK(firstPixel(*animation, 2) == Colors[6 % 4]);
    CHECK(animation->at(90000).frame == 0);
    for (uint64_t t = 0; t < 90000;) {
        const auto next = animation->at(t).nextUsec;
        CHECK(next >= AnimationLimits{}.intervalUsec);
        t += next;
    }

    // The last frame would be gone after 10 ms, so it joins the one before.
    animation = decode(makeGif({10, 10, 1}));
    CHECK(animation && animation->size() == 2);
    CHECK(animation->at(205000).frame == 1);
    CHECK(animation->at(210000).frame == 0);

    // Too fast to show anything but one frame.
    CHECK(!decode(makeGif({1, 1})));
}

void testLimits() {
    const auto gif = makeGif({10, 10, 10});
    CHECK(decode(gif, {.frames = 3}));
    CHECK(!decode(gif, {.frames = 2}));
    CHECK(decode(gif, {.framePixels = 48}));
    CHECK(!decode(gif, {.framePixels = 47}));
    CHECK(decode(gif, {.decodedBytes = 48 * 4 * 3}));
    CHECK(!decode(gif, {.decodedBytes = (48 * 4 * 3) - 1}));
    CHECK(decode(gif, {.fileBytes = gif.size()}));
    CHECK(!decode(gif, {.fileBytes = gif.size() - 1}));

    // A small file that claims to be huge is refused before it is decoded.
    auto bomb = gifHeader(65535, 65535);
    addFrame(bomb, 1, 1, 0, 10);
    addFrame(bomb, 1, 1, 1, 10);
    CHECK(scanGif(bomb)->width == 65535);
    CHECK(!decode(bomb));

    // Small canvas, huge frame.
    auto oversized = gifHeader(8, 6);
    addFrame(oversized, 8, 6, 0, 10);
    append(oversized, {0x2C, 0, 0, 0, 0, 255, 255, 255, 255, 0, 2, 0, 0x3B});
    CHECK(!scanGif(oversized));
}

void testDamaged() {
    CHECK(!decode({}));
    CHECK(!decode({'G', 'I', 'F', '8', '9', 'a'}));
    CHECK(!decode({0x89, 'P', 'N', 'G', 13, 10, 26, 10}));
    CHECK(!decode(makeGif({10}))); // A still GIF.

    const auto gif = makeGif({10, 10, 10});
    for (size_t size = 0; size < gif.size(); size++) {
        // Must not crash. Cut between two blocks it is still a valid file.
        decode(Bytes(gif.begin(), gif.begin() + size));
    }
    for (size_t i = 0; i < gif.size(); i++) {
        auto changed = gif;
        changed[i] ^= 0xFF;
        decode(changed);
    }
}

void testThread() {
    const auto gif = makeGif({10, 10});
    std::shared_ptr<const Animation> animation;
    std::jthread([&]() { animation = decode(gif); }).join();
    CHECK(animation && animation->size() == 2);

    std::stop_source stop;
    stop.request_stop();
    CHECK(!Animation::decode(gif, stop.get_token()));
}

} // namespace

int main() {
    testSchedule();
    testRateLimit();
    testLimits();
    testDamaged();
    testThread();
}
