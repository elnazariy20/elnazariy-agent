"""HF Whisper modelini yuklab, faster-whisper (CTranslate2) formatiga o'giradi.

Ishlatish (.voice-tools venv'da):  python scripts/voice_convert.py <hf_id> <chiqish_papkasi> [float16|int8_float16]
"""

import sys
from pathlib import Path

from ctranslate2.converters import TransformersConverter
from huggingface_hub import snapshot_download
from transformers import WhisperProcessor


def main(repo: str, out: str, quant: str = "float16") -> None:
    out_dir = Path(out)
    if Path(repo).is_dir():  # oldindan yuklangan papka (sekin internetda curl -C - bilan davom ettirib yuklash mumkin)
        src = repo
    else:
        src = snapshot_download(repo, allow_patterns=["*.json", "*.txt", "*.safetensors", "*.model"])
    print("yuklandi:", src)
    TransformersConverter(src).convert(str(out_dir), quantization=quant, force=True)
    # faster-whisper tokenizer.json va preprocessor_config.json ni model yonida kutadi
    proc = WhisperProcessor.from_pretrained(src)
    proc.tokenizer.backend_tokenizer.save(str(out_dir / "tokenizer.json"))
    proc.feature_extractor.save_pretrained(str(out_dir))
    print("tayyor:", out_dir, sorted(p.name for p in out_dir.iterdir()))


if __name__ == "__main__":
    main(*sys.argv[1:])
