"""Mask secret-looking text before it leaves Hermes for a harness, or shows in a review (harness_kit).

A small local stand-in for Hermes's internal redactor: common API key, token and credential shapes are replaced
with a marker that keeps the first four characters. Masking twice changes nothing.
"""
import re

_PATTERNS = (
    re.compile(r'\b(sk|pk|rk)-[A-Za-z0-9_-]{16,}'),                      # OpenAI/Anthropic-style keys
    re.compile(r'\bsk-ant-[A-Za-z0-9_-]{16,}'),
    re.compile(r'\bgh[pousr]_[A-Za-z0-9]{20,}'),                         # GitHub tokens
    re.compile(r'\bxox[abposr]-[A-Za-z0-9-]{10,}'),                       # Slack tokens
    re.compile(r'\bAKIA[0-9A-Z]{16}\b'),                                  # AWS access key ids
    re.compile(r'\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}'),  # JWTs
    re.compile(r'(?i)\b(api[_-]?key|token|secret|password|passwd|authorization)\b(\s*[:=]\s*|\s+)'
               r'["\']?([^\s"\']{8,})'),
)


def _mask(match):
    text = match.group(0)
    if match.re is _PATTERNS[-1]:
        return match.group(1) + match.group(2) + match.group(3)[:4] + '…[redacted]'
    return text[:4] + '…[redacted]'


def redact(text):
    if not isinstance(text, str):
        return text
    for pattern in _PATTERNS:
        text = pattern.sub(_mask, text)
    return text
