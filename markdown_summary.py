"""Presentation-only transformations for Markdown summaries."""
import re


def mask_error_codes(markdown):
    """Mask letters after E and leading zeros, preserving significant digits."""
    return re.sub(r'(?<![A-Za-z0-9_])E[A-Z]+([0-9]+)(?=:)',
                  lambda match: 'E&#42;&#42;&#42;' + match.group(1).lstrip('0'), markdown)
