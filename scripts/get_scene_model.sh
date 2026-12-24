#!/usr/bin/env bash
# Installs our own picture model (src/scenes.py) into SCENE_HOME: the engine built for this CPU, plus about 5.5 GB of
# open weights (all Apache 2.0). Files that are already there are kept.
set -euo pipefail
HOME_DIR="${SCENE_HOME:-$HOME/.cache/wild-pact-scenes}"
ENGINE=43c763e8e1ea88b6fa50a0fa32d420c58ae027ff          # stable-diffusion.cpp (MIT), pinned
mkdir -p "$HOME_DIR"

if [ ! -x "$HOME_DIR/sd-cli" ]; then
  src=$(mktemp -d)
  git clone -q --filter=blob:none https://github.com/leejet/stable-diffusion.cpp "$src"
  git -C "$src" checkout -q "$ENGINE"
  git -C "$src" submodule update -q --init --recursive --depth 1
  cmake -S "$src" -B "$src/build" -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON -DBUILD_SHARED_LIBS=OFF > /dev/null
  cmake --build "$src/build" -j"$(nproc)" --target sd-cli > "$src/build.log" 2>&1 || { tail -30 "$src/build.log"; exit 1; }
  cp "$src/build/bin/sd-cli" "$HOME_DIR/sd-cli"
  rm -rf "$src"
fi

get() {
  [ -s "$HOME_DIR/$1" ] && return
  curl -sSfL --retry 4 --retry-delay 5 -o "$HOME_DIR/$1.part" "https://huggingface.co/$2"
  mv "$HOME_DIR/$1.part" "$HOME_DIR/$1"
}
get model.gguf unsloth/FLUX.2-klein-4B-GGUF/resolve/main/flux-2-klein-4b-Q4_K_M.gguf &
get text.gguf unsloth/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf &
get vae.safetensors Comfy-Org/vae-text-encorder-for-flux-klein-4b/resolve/main/split_files/vae/flux2-vae.safetensors &
wait
for f in sd-cli model.gguf text.gguf vae.safetensors; do [ -s "$HOME_DIR/$f" ] || { echo "missing $f"; exit 1; }; done
ls -la "$HOME_DIR"
