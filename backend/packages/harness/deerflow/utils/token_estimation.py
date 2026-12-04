"""Character-class weighted token estimation for models without a tokenizer."""

from __future__ import annotations

import math

# Calibrated for Qwen/DeepSeek-style tokenizers. A CJK character costs about
# 0.6-0.7 tokens, a Latin letter about 0.25, a digit or punctuation mark about
# 0.5 and whitespace about 0.15. The previous UTF-8 bytes/2 rule implied ~1.5
# tokens per Chinese character, roughly 2x the real rate.
CJK_TOKEN_RATIO = 0.7
LETTER_TOKEN_RATIO = 0.25
DIGIT_TOKEN_RATIO = 0.5
SYMBOL_TOKEN_RATIO = 0.5
SPACE_TOKEN_RATIO = 0.15


def estimate_text_tokens(text: str, *, scale: float = 1.0) -> int:
    """Estimate text tokens from character classes, not UTF-8 byte length."""
    if not text:
        return 0
    cjk = 0
    letters = 0
    digits = 0
    spaces = 0
    symbols = 0
    for char in text:
        code = ord(char)
        if (
            0x3400 <= code <= 0x4DBF  # CJK extension A
            or 0x4E00 <= code <= 0x9FFF  # CJK unified ideographs
            or 0xF900 <= code <= 0xFAFF  # CJK compatibility ideographs
            or 0x3040 <= code <= 0x30FF  # kana
            or 0xAC00 <= code <= 0xD7AF  # hangul
        ):
            cjk += 1
        elif char.isspace():
            spaces += 1
        elif char.isdigit():
            digits += 1
        elif char.isalpha():
            letters += 1
        else:
            symbols += 1
    estimate = (
        cjk * CJK_TOKEN_RATIO
        + letters * LETTER_TOKEN_RATIO
        + digits * DIGIT_TOKEN_RATIO
        + symbols * SYMBOL_TOKEN_RATIO
        + spaces * SPACE_TOKEN_RATIO
    )
    return max(1, math.ceil(estimate * scale))
