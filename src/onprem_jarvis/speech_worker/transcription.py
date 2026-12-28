"""How Whisper is asked to decode a recording, by its length.

Whisper reads audio in 30 s windows. Past that, transformers needs long-form
decoding, which predicts timestamps to stitch the windows together; asked
without it, it raises ValueError for anything over 3000 mel frames. Clips
within one window keep the exact call they always had, so their transcripts
cannot change. Stdlib only, so it is tested in the project venv.
"""

from __future__ import annotations

from typing import Final

#: Whisper's input window: 3000 mel frames of 10 ms.
WHISPER_WINDOW_S: Final = 30.0


def long_form_kwargs(samples: int, rate: int) -> dict[str, bool]:
    """Extra pipeline arguments for a recording of `samples` at `rate` Hz."""
    return {"return_timestamps": True} if samples > WHISPER_WINDOW_S * rate else {}
