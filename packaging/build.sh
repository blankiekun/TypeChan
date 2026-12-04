#!/bin/sh
# Makes dist/TypeChan-x86_64.AppImage. Arguments go to docker build, such as --cpuset-cpus 0-3.
set -e
cd "$(dirname "$0")/.."
docker build "$@" -f packaging/Dockerfile -t typechan-appimage .
container=$(docker create typechan-appimage none)
trap 'docker rm "$container" >/dev/null' EXIT
mkdir -p dist
docker cp "$container:/TypeChan-x86_64.AppImage" dist/
