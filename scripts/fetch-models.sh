#!/bin/bash
# Download the models Hodor runs on this machine, and check them.
#
#   scripts/fetch-models.sh                 the ear: wake word and voiceprint (55 MB)
#   scripts/fetch-models.sh silero          a local voice: Silero v5 Russian (139 MB, CC BY-NC-SA 4.0)
#   scripts/fetch-models.sh piper [voice]   a local voice: Piper; dmitri, denis, ruslan, irina (60 MB)
#
# A file that is already there and whole is left alone.
set -euo pipefail

MODELS="${HODOR_HOME:-$HOME/.config/hodor}/models"
TTS="${HODOR_TTS_DIR:-$HOME/.local/share/hodor/tts}"
SHERPA=https://github.com/k2-fsa/sherpa-onnx/releases/download
PIPER=https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU

whole() { [ -f "$1" ] && [ "$(shasum -a 256 "$1" | cut -d' ' -f1)" = "$2" ]; }

fetch() { # url, path, sha256
  if whole "$2" "$3"; then echo "have   $2"; return; fi
  mkdir -p "$(dirname "$2")"
  echo "fetch  $2"
  curl -fL --progress-bar -o "$2.part" "$1"
  whole "$2.part" "$3" || { rm -f "$2.part"; echo "checksum mismatch: $1" >&2; exit 1; }
  mv "$2.part" "$2"
}

ear() {
  fetch "$SHERPA/speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx" \
    "$MODELS/wespeaker_en_voxceleb_CAM++.onnx" 00eddc01af58afef93d870df1138e41711619b4b7c1c505b48106ee003daa833
  local encoder=e0db705e94ec35d803b1df4f40cda23d064e1142977c80ab288430b109777a9d
  if whole "$MODELS/asr-ru/encoder.int8.onnx" $encoder; then echo "have   $MODELS/asr-ru"; return; fi
  echo "fetch  $MODELS/asr-ru"
  mkdir -p "$MODELS/asr-ru"
  curl -fL --progress-bar "$SHERPA/asr-models/sherpa-onnx-streaming-zipformer-small-ru-vosk-int8-2025-08-16.tar.bz2" |
    tar xj --strip-components 1 -C "$MODELS/asr-ru"
  whole "$MODELS/asr-ru/encoder.int8.onnx" $encoder || { echo "checksum mismatch: asr-ru" >&2; exit 1; }
}

piper() {
  local sha
  case "$1" in
    dmitri) sha=9ed9941bac7373f2ec1be36627e0e71a349a59ca5522d4363fd50701db05193a ;;
    denis)  sha=879bc365cb14d1380e3f5ed6044162ccf54c99f6161871569b7f830aec3ce841 ;;
    ruslan) sha=0e1ca670683224328d07a6b28d45295dd00de18f50d4b94b62882b8e39681ffa ;;
    irina)  sha=4b728cb782e535c3042df35a7f29c08a720e72ceb3ad681d5bc786db4011fadd ;;
    *) echo "no such Piper voice: $1 (dmitri, denis, ruslan, irina)" >&2; exit 2 ;;
  esac
  local file="ru_RU-$1-medium.onnx"
  fetch "$PIPER/$1/medium/$file" "$TTS/piper/$file" "$sha"
  curl -fsL -o "$TTS/piper/$file.json" "$PIPER/$1/medium/$file.json"
}

case "${1:-ear}" in
  ear) ear ;;
  silero) fetch https://models.silero.ai/models/tts/ru/v5_ru.pt "$TTS/silero/v5_ru.pt" \
            7ba04d42340fe0398042eed2e0d12d62e23096d626b1b9feff4dcb1309197ab4 ;;
  piper) piper "${2:-dmitri}" ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
