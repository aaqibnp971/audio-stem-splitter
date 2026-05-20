"""Core audio separation logic using Meta's HTDemucs (htdemucs_6s).

The model is loaded once on module import and cached for the process lifetime.
First import triggers a one-time download of the pretrained weights.
"""
from __future__ import annotations

import os
from typing import Callable, Dict, Optional

import torch
import torchaudio
from demucs.apply import apply_model
from demucs.audio import convert_audio
from demucs.pretrained import get_model

import config


def _detect_device() -> str:
    """Pick the fastest available backend: CUDA > MPS > CPU."""
    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


DEVICE = _detect_device()

# --- Load and cache the model once at import time -------------------------
_model = get_model(config.MODEL_NAME)
_model.to(DEVICE)
_model.eval()

MODEL_SAMPLERATE: int = _model.samplerate
MODEL_CHANNELS: int = _model.audio_channels
# Source order as emitted by the model — NOT the same as config.STEMS order.
# htdemucs_6s emits: ['drums', 'bass', 'other', 'vocals', 'guitar', 'piano'].
MODEL_SOURCES = list(_model.sources)


def _rescale(wav: torch.Tensor) -> torch.Tensor:
    """clip_mode='rescale' — if any sample exceeds full scale, divide the whole
    signal by its peak so nothing clips. Quieter signals pass through untouched.
    """
    peak = wav.abs().max()
    if peak > 1.0:
        wav = wav / peak
    return wav


def _load_audio(path: str) -> torch.Tensor:
    """Load an audio file and conform it to the model's sample rate / channels."""
    wav, sr = torchaudio.load(path)
    wav = convert_audio(wav, sr, MODEL_SAMPLERATE, MODEL_CHANNELS)
    return wav


def _separate(wav: torch.Tensor) -> torch.Tensor:
    """Run HTDemucs over a [channels, samples] waveform.

    Returns a [sources, channels, samples] tensor on CPU. The mix is normalized
    to zero mean / unit variance before separation and de-normalized after —
    this matches the reference demucs pipeline and yields the cleanest output.
    """
    ref = wav.mean(0)
    mean = ref.mean().item()
    # Floor the std so a silent or near-silent track cannot produce NaNs.
    std = max(ref.std().item(), 1e-8)
    wav = (wav - mean) / std

    with torch.no_grad():
        sources = apply_model(
            _model,
            wav[None],          # add batch dim -> [1, channels, samples]
            device=DEVICE,
            shifts=config.SHIFTS,
            overlap=config.OVERLAP,
            split=True,
            progress=True,
        )[0]                    # drop batch dim -> [sources, channels, samples]

    sources = sources * std + mean
    return sources.cpu()


def _write_stems(
    sources: torch.Tensor,
    out_dir: str,
    callback: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, str]:
    """Write each requested stem as a 44.1kHz 32-bit float WAV.

    ``callback`` (if given) is invoked as ``callback(stem_name, output_path)``
    immediately after each stem file is written.
    """
    os.makedirs(out_dir, exist_ok=True)
    result: Dict[str, str] = {}
    for stem in config.STEMS:
        idx = MODEL_SOURCES.index(stem)
        stem_wav = _rescale(sources[idx]).contiguous()
        out_path = os.path.join(out_dir, f"{stem}.wav")
        torchaudio.save(
            out_path,
            stem_wav,
            config.OUTPUT_SR,
            encoding="PCM_F",
            bits_per_sample=32,
        )
        result[stem] = out_path
        if callback is not None:
            callback(stem, out_path)
    return result


def split(path: str, out_dir: Optional[str] = None) -> Dict[str, str]:
    """Separate an audio file into its stems.

    ``path`` must point to a file readable by torchaudio (use
    ``audio_utils.normalize_input`` first for arbitrary formats). ``out_dir``
    defaults to ``config.OUTPUT_DIR``.

    Returns a dict mapping stem name -> output WAV path.
    """
    out_dir = out_dir or config.OUTPUT_DIR
    wav = _load_audio(path)
    sources = _separate(wav)
    return _write_stems(sources, out_dir)


def split_with_progress(
    path: str,
    out_dir: Optional[str],
    callback: Callable[[str, str], None],
) -> Dict[str, str]:
    """Like :func:`split`, but fires ``callback(stem_name, output_path)`` as each
    stem file is completed. HTDemucs produces all stems in a single inference
    pass, so callbacks fire during the write phase, one per stem.
    """
    out_dir = out_dir or config.OUTPUT_DIR
    wav = _load_audio(path)
    sources = _separate(wav)
    return _write_stems(sources, out_dir, callback=callback)
