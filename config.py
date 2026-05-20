"""Configuration constants for the Prism audio stem splitter."""

import os

# HTDemucs 6-stem variant — best open-source separation quality.
MODEL_NAME = "htdemucs_6s"

# Stem order used for output files and API responses.
STEMS = ["vocals", "drums", "bass", "guitar", "piano", "other"]

# Output audio: 44.1kHz, written as 32-bit float WAV.
OUTPUT_SR = 44100

# Quality levers passed to demucs.apply.apply_model.
# shifts: ensemble over N random time shifts (biggest quality boost, ~Nx slower).
SHIFTS = 10
# overlap: fractional overlap between processing chunks (reduces boundary artifacts).
OVERLAP = 0.25
# clip_mode: how out-of-range samples are handled on reconstruction.
CLIP_MODE = "rescale"

# Background worker pool size — max simultaneous separation jobs.
MAX_CONCURRENT_JOBS = 2

# Root directory for per-job stem output.
OUTPUT_DIR = "./outputs"

_PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_ffmpeg() -> str:
    """Use the ffmpeg bundled in ./ffmpeg/ if present, else fall back to PATH."""
    for name in ("ffmpeg.exe", "ffmpeg"):
        candidate = os.path.join(_PROJECT_DIR, "ffmpeg", name)
        if os.path.isfile(candidate):
            return candidate
    return "ffmpeg"


# ffmpeg executable used for input format normalization.
FFMPEG_BINARY = _resolve_ffmpeg()
