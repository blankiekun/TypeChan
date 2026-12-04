# Builds TypeChan-x86_64.AppImage, which holds the app, karukan, its models and its dictionary.
# packaging/build.sh runs this.

# karukan insists on a vertical list. Changed to follow Fcitx 5's setting, for horizontal skins.
# Old, so that the result runs on every distribution from 2022 on.
FROM ubuntu:22.04 AS karukan
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git build-essential cmake extra-cmake-modules pkg-config clang libclang-dev \
      fcitx5-modules-dev libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev libssl-dev libxkbcommon-dev
RUN curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain 1.99.1
ENV PATH=/root/.cargo/bin:$PATH
RUN git init -q /karukan && cd /karukan \
 && git fetch -q --depth 1 https://github.com/togatoga/karukan 2f0a00a1802538b668e11b49760d4a97f717b637 \
 && git checkout -q FETCH_HEAD \
 && grep -q 'CandidateLayoutHint::Vertical' karukan-im/fcitx5/fcitx5-addon/src/karukan.cpp \
 && sed -i 's/CandidateLayoutHint::Vertical/CandidateLayoutHint::NotSet/' karukan-im/fcitx5/fcitx5-addon/src/karukan.cpp
# Without AVX2, conversion is several times slower. setup.py refuses processors that lack it.
ENV RUSTFLAGS="-C target-cpu=x86-64-v3"
RUN cd /karukan/karukan-im/fcitx5/fcitx5-addon \
 && cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DKARUKAN_NATIVE=OFF \
 && cmake --build build -j"$(nproc)" \
 && DESTDIR=/out cmake --install build --strip
RUN strip --strip-unneeded "$(find /out -name libkarukan_fcitx5.so)"

# Parts that use what newer Fcitx 5 releases offer.
FROM debian:13 AS addons
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git build-essential cmake extra-cmake-modules pkg-config gettext \
      fcitx5-modules-dev libfcitx5core-dev libfcitx5config-dev libfcitx5utils-dev \
      libxkbcommon-dev libsystemd-dev libdbus-1-dev libuuid1 uuid-dev
COPY --from=karukan /karukan /karukan
# karukan's comments beside candidates need 5.1.9. The Rust library is the one built above.
RUN cd /karukan/karukan-im/fcitx5/fcitx5-addon && rm -rf build \
 && cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DCARGO=/bin/true \
 && cmake --build build \
 && DESTDIR=/out cmake --install build --strip
RUN git clone -q --depth 1 -b 5.1.25 https://github.com/fcitx/fcitx5 /fcitx5 \
 && cmake -S /fcitx5 -B /fcitx5/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/opt/fcitx5 \
      -DENABLE_TEST=Off -DENABLE_TESTING_ADDONS=Off -DENABLE_ENCHANT=Off -DENABLE_X11=Off \
      -DENABLE_WAYLAND=Off -DENABLE_KEYBOARD=Off -DENABLE_DBUS=Off -DENABLE_SERVER=Off -DENABLE_EMOJI=Off -DBUILD_SPELL_DICT=Off \
 && cmake --build /fcitx5/build -j"$(nproc)" && cmake --install /fcitx5/build
COPY addon-translate /translate
RUN cmake -S /translate -B /translate/build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF \
      -DCMAKE_PREFIX_PATH=/opt/fcitx5 -DCMAKE_INSTALL_PREFIX=/opt/fcitx5 \
 && cmake --build /translate/build && DESTDIR=/out cmake --install /translate/build --strip

FROM debian:13 AS engine
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl patchelf
WORKDIR /engine
RUN mkdir small xsmall licenses && cd /tmp \
 && curl -sSfLO https://github.com/togatoga/karukan/releases/download/v0.1.0/dict.tgz \
 && hf=https://huggingface.co/togatogah \
 && small=$hf/jinen-v2-small.gguf/resolve/3461d0573ab447985badde3174165b967d06076c \
 && xsmall=$hf/jinen-v2-xsmall.gguf/resolve/3910fd01bf4ba86eca89617f18db9b0c1c5b2283 \
 && cd /engine \
 && curl -sSfL $small/jinen-v2-small-Q8_0.gguf -o small/model.gguf \
 && curl -sSfL $small/tokenizer.json -o small/tokenizer.json \
 && curl -sSfL $small/README.md -o licenses/jinen-v2-small.md \
 && curl -sSfL $xsmall/jinen-v2-xsmall-Q8_0.gguf -o xsmall/model.gguf \
 && curl -sSfL $xsmall/tokenizer.json -o xsmall/tokenizer.json \
 && curl -sSfL $xsmall/README.md -o licenses/jinen-v2-xsmall.md \
 && printf '%s\n' \
      'f194d2526bf826622bc5baf7c07e7525ad9bde2dc63896cd929045283a4aeccd  /tmp/dict.tgz' \
      '215fe5a513fffdc7c9570a8bf1ad45439d80dc7db2b2f43a1c55f28ffc9fba99  small/model.gguf' \
      '477c91a788bf97e7ed993a4441cfb2c4d60033e505ade17d6c367bc09ed6e6ba  small/tokenizer.json' \
      'bc75a02512bdbb2a4786fec281a57d4d58ac3c2f118c3a29c2a9b41f2a4898b7  xsmall/model.gguf' \
      '477c91a788bf97e7ed993a4441cfb2c4d60033e505ade17d6c367bc09ed6e6ba  xsmall/tokenizer.json' \
    | sha256sum -c \
 && tar xzf /tmp/dict.tgz --no-same-owner dict.bin docs && mv docs licenses/dictionary
COPY --from=karukan /out /old
COPY --from=addons /out /new
COPY --from=karukan /usr/lib/x86_64-linux-gnu/libgomp.so.1 ./
COPY --from=karukan /karukan/LICENSE-MIT /karukan/LICENSE-APACHE /karukan/THIRD_PARTY_LICENSES licenses/karukan/
# The name of a folder is the first Fcitx 5 release its addon works with.
RUN mkdir 5.0.14 5.1.12 5.1.25 \
 && cp "$(find /old -name karukan.so)" 5.0.14/ && cp "$(find /new -name karukan.so)" 5.1.12/ \
 && cp "$(find /old -name libkarukan_fcitx5.so)" . \
 && cp "$(find /new -name 'libtypechantranslate.so')" 5.1.25/ \
 && patchelf --set-rpath '$ORIGIN/..' 5.0.14/karukan.so 5.1.12/karukan.so \
 && patchelf --set-rpath '$ORIGIN' libkarukan_fcitx5.so \
 && patchelf --remove-rpath 5.1.25/libtypechantranslate.so \
 && mkdir -p share/addon share/inputmethod \
 && cp "$(find /new -path '*/addon/karukan.conf')" "$(find /new -name typechantranslate.conf)" share/addon/ \
 && cp "$(find /new -path '*/inputmethod/karukan.conf')" share/inputmethod/ \
 && cp "$(find /new -path '*128x128*' -name fcitx-karukan.png)" share/ \
 && find . -type f -not -name VERSION -exec sha256sum {} + | sort | sha256sum | cut -c1-16 > VERSION \
 && chmod -R a+rX .

FROM ubuntu:22.04 AS appimage
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl file binutils desktop-file-utils
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
RUN uv python install --install-dir /py 3.13 && mkdir /AppDir && mv /py/cpython-3.13.*/ /AppDir/python \
 && rm -f /AppDir/python/lib/python3.13/EXTERNALLY-MANAGED
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY typechan typechan
RUN uv pip install --python /AppDir/python/bin/python3 --no-cache --compile-bytecode \
      PySide6-Essentials numpy pillow pycryptodome tomlkit hatchling \
 && uv pip install --python /AppDir/python/bin/python3 --no-cache --no-deps --no-build-isolation --compile-bytecode . \
 && uv pip uninstall --python /AppDir/python/bin/python3 hatchling pathspec pluggy trove-classifiers
# The app uses QtCore, QtGui and QtWidgets only.
RUN cd /AppDir/python && rm -rf include share lib/python3.13/test lib/python3.13/idlelib lib/python3.13/ensurepip \
      lib/tcl* lib/tk* lib/itcl* lib/thread* lib/libtcl* lib/libtk* \
 && cd lib/python3.13/site-packages/PySide6 \
 && rm -rf Qt/qml Qt/libexec Qt/translations Qt/metatypes include typesystems glue scripts \
      assistant designer linguist lupdate lrelease qml* svgtoqml \
      Qt/plugins/qmltooling Qt/plugins/qmllint Qt/plugins/designer Qt/plugins/sqldrivers Qt/plugins/assetimporters \
 && find . -name '*Qml*' -delete && find . -name '*Quick*' -delete && find . -name '*Designer*' -delete \
 && find . -name '*ShaderTools*' -delete
COPY --from=engine /engine /AppDir/engine
COPY packaging/AppRun packaging/typechan.desktop /AppDir/
COPY packaging/typechan.svg /AppDir/
RUN chmod 755 /AppDir/AppRun && ln -s typechan.svg /AppDir/.DirIcon
RUN curl -sSfL https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage -o /tmp/tool \
 && chmod +x /tmp/tool && mkdir /out \
 && ARCH=x86_64 /tmp/tool --appimage-extract-and-run --no-appstream /AppDir /out/TypeChan-x86_64.AppImage

FROM scratch
COPY --from=appimage /out/ /
