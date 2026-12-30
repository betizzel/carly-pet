#!/bin/sh
set -eu
cd "$(dirname "$0")"
output=${1:-dist}
mkdir -p "$output"
app="$output/CarlyPet.app"
mkdir "$app"
contents="$app/Contents"
resources="$contents/Resources"
mkdir -p "$contents/MacOS" "$resources/Artwork"
cp CarlyPet/Info.plist "$contents/"
cp Artwork/Pippin.png Artwork/Luma.png Artwork/Clover.png "$resources/Artwork/"
icons=$(mktemp -d "$output/icons.XXXXXX")
mkdir "$icons/CarlyPet.iconset"
for size in 16 32 128 256 512; do
    base="$icons/CarlyPet.iconset/icon_${size}x${size}"
    sips -z "$size" "$size" Artwork/CarlyPet.png --out "$base.png" >/dev/null
    big=$((size*2))
    sips -z "$big" "$big" Artwork/CarlyPet.png --out "$base@2x.png" >/dev/null
done
iconutil -c icns "$icons/CarlyPet.iconset" -o "$resources/CarlyPet.icns"
rm -r "$icons"
mkdir "$resources/plugin"
cp plugin/plugin.toml plugin/window.luau "$resources/plugin/"
cp LICENSE "$resources/"
plutil -lint "$contents/Info.plist"
for arch in arm64 x86_64; do
    swiftc -parse-as-library -swift-version 5 -warnings-as-errors -O -target "$arch-apple-macos14.0" \
        CarlyPet/*.swift -o "$output/CarlyPet-$arch"
done
lipo -create "$output/CarlyPet-arm64" "$output/CarlyPet-x86_64" -output "$contents/MacOS/CarlyPet"
rm "$output/CarlyPet-arm64" "$output/CarlyPet-x86_64"
codesign -s - --force "$app"
codesign --verify --strict "$app"
ditto -c -k --norsrc --noextattr --keepParent "$app" "$output/CarlyPet-macOS.zip"
