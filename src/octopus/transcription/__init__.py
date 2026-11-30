"""Image/PDF Jianpu transcription draft API."""

import os

# Set this before any transcription dependency can initialize ONNX Runtime.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

from .transcribe import Draft, Issue, transcribe  # noqa: E402

__all__ = ["Draft", "Issue", "transcribe"]
