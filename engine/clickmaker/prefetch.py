"""Download a Whisper model ahead of time: python -m clickmaker.prefetch small"""
import sys

from . import config


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "small"
    config.set_data_dir(config.default_data_dir())
    from faster_whisper import WhisperModel
    print(f"Downloading Whisper '{name}' to {config.DATA_DIR / 'models'} ...", flush=True)
    WhisperModel(name, device="cpu", compute_type="int8", download_root=str(config.DATA_DIR / "models"))
    print("Whisper model ready.")


if __name__ == "__main__":
    main()
