"""Audio pre/post-processing helpers for the Prism stem splitter."""
from __future__ import annotations

import os
import tempfile

import ffmpeg
import torch

import config


def normalize_input(path: str) -> str:
    """Convert any supported input format (MP3, WAV, FLAC, M4A, AAC, ...) to a
    44.1kHz stereo 16-bit WAV file via ffmpeg.

    Returns the path to a temporary WAV file. The caller owns this file and is
    responsible for deleting it once separation is complete.
    """
    fd, tmp_path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        (
            ffmpeg
            .input(path)
            .output(tmp_path, ar=config.OUTPUT_SR, ac=2, acodec="pcm_s16le", format="wav")
            .overwrite_output()
            .run(cmd=config.FFMPEG_BINARY, quiet=True)
        )
    except ffmpeg.Error as exc:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        stderr = exc.stderr.decode("utf-8", "ignore") if exc.stderr else str(exc)
        raise RuntimeError(f"ffmpeg failed to decode input audio: {stderr}") from exc
    return tmp_path


def peak_normalize(tensor: torch.Tensor, target_db: float = -1.0) -> torch.Tensor:
    """Peak-normalize a waveform so its loudest sample sits at ``target_db`` dBFS.

    A silent (all-zero) tensor is returned unchanged.
    """
    peak = tensor.abs().max()
    if peak <= 0:
        return tensor
    target_amp = 10.0 ** (target_db / 20.0)
    return tensor * (target_amp / peak)


def trim_silence(tensor: torch.Tensor, sr: int, threshold_db: float = -60.0) -> torch.Tensor:
    """Trim leading and trailing silence below ``threshold_db``.

    ``tensor`` is expected as [channels, samples]. ``sr`` is accepted for API
    symmetry; trimming is performed at sample resolution. A tensor that is
    entirely below threshold is returned unchanged.
    """
    threshold = 10.0 ** (threshold_db / 20.0)
    mono = tensor.abs().mean(dim=0)
    above = torch.nonzero(mono > threshold, as_tuple=False)
    if above.numel() == 0:
        return tensor
    start = int(above[0].item())
    end = int(above[-1].item()) + 1
    return tensor[:, start:end]
