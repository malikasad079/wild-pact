#!/usr/bin/env bash
# Installs our own picture model (src/scenes.py) into SCENE_HOME: the engine plus about 5.5 GB of
# open weights (all Apache 2.0). Files that are already there are kept.
set -euo pipefail
HOME_DIR="${SCENE_HOME:-$HOME/.cache/wild-pact-scenes}"
RELEASE=master-1300-43c763e          # stable-diffusion.cpp (MIT), pinned
mkdir -p "$HOME_DIR"

if [ ! -x "$HOME_DIR/engine/sd-cli" ]; then
  tmp=$(mktemp -d)
  mkdir -p "$HOME_DIR/engine"
  # the project's own ready-made Linux build: it picks the fastest code for the CPU it runs on
  if curl -sSfL --retry 3 -o "$tmp/sd.zip" "https://github.com/leejet/stable-diffusion.cpp/releases/download/$RELEASE/sd-master-${RELEASE##*-}-bin-Linux-Ubuntu-24.04-x86_64.zip"; then
    unzip -q -o "$tmp/sd.zip" -d "$HOME_DIR/engine"
  else                                                      # old releases get deleted: build the same version (~16 min)
    git clone -q --branch "$RELEASE" --depth 1 --recursive --shallow-submodules https://github.com/leejet/stable-diffusion.cpp "$tmp/src"
    cmake -S "$tmp/src" -B "$tmp/b" -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=OFF -DSD_BUILD_SHARED_LIBS=ON \
      -DSD_BUILD_SHARED_GGML_LIB=ON -DGGML_BACKEND_DL=ON -DGGML_CPU_ALL_VARIANTS=ON \
      -DCMAKE_BUILD_WITH_INSTALL_RPATH=ON -DCMAKE_INSTALL_RPATH='$ORIGIN' > /dev/null
    cmake --build "$tmp/b" -j"$(nproc)" > "$tmp/build.log" 2>&1 || { tail -30 "$tmp/build.log"; exit 1; }
    cp -a "$tmp/b/bin/." "$HOME_DIR/engine/"
  fi
  chmod +x "$HOME_DIR/engine/sd-cli"
  rm -rf "$tmp"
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
for f in engine/sd-cli model.gguf text.gguf vae.safetensors; do [ -s "$HOME_DIR/$f" ] || { echo "missing $f"; exit 1; }; done
ls -la "$HOME_DIR"
"$HOME_DIR/engine/sd-cli" --version || true
