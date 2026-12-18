# Frost Liquid Glass Engine

Optional Rust renderer powered by [`SaMaili/liquid-glass-renderer`](https://github.com/SaMaili/liquid-glass-renderer) (`liquid-glass-core`, MIT), pinned to commit `255d1a1412f5eae789fd0a5bf3444fd57b378b59`.

Uses genuine GLSL 450 Liquid Glass passes over EGL / OpenGL 4.5 (including Mesa `llvmpipe` software rendering):

- Curved-lens SDF displacement refraction
- 7-tap spectral chromatic aberration
- Apple AgX2 frosted blur mip pyramid
- Directional Fresnel specular rim lobes & ring shadow
- Continuous superellipse corners and `sdfUnion` shape merging
- `GlyphField` / `GlyphMaterial` refracting liquid glass clock digits

## Build

Requires Rust (`edition = "2024"`, e.g. 1.99+), `libegl-dev`, and `libgl-dev` (or Arch `mesa` / `libglvnd`).

```sh
cargo build --release --manifest-path liquid-glass/Cargo.toml
```

## Usage

```sh
# Render a full Apple Liquid Glass desktop showcase over Vesper.png
./liquid-glass/target/release/frost-liquid-render showcase \
  --wallpaper theme/backgrounds/Vesper.png \
  --out ../frost-captures/apple-liquid-glass.png \
  --profile mist --theme dark --scale 1

# Render a standalone masked glass dock shelf PNG over a wallpaper
./liquid-glass/target/release/frost-liquid-render panel \
  --wallpaper theme/backgrounds/Vesper.png \
  --out ../frost-captures/apple-liquid-glass-dock.png \
  --role dock --profile frost --width 640 --height 96 --radius 28
```
