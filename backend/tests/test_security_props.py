# Property-based tests for secret scanner (Property 11)
# Feature: necrocommit, Property 11: secret scanner flags known API key patterns
# Validates: Requirements 7.5

import subprocess
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st


SCRIPT_PATH = Path(__file__).parent.parent.parent / ".kiro" / "hooks" / "secret_scan.py"


def sk_key_strategy():
    """Generate strings like sk-<32-64 lowercase alphanumeric chars>."""
    return st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789",
        min_size=32,
        max_size=64,
    ).map(lambda s: f"sk-{s}")


def hex_string_strategy():
    """Generate hex strings of 32-64 characters."""
    return st.text(
        alphabet="0123456789abcdef",
        min_size=32,
        max_size=64,
    )


# Feature: necrocommit, Property 11: secret scanner flags known API key patterns
@given(secret=st.one_of(sk_key_strategy(), hex_string_strategy()))
@settings(max_examples=100, deadline=None)  # each example spawns a subprocess
def test_scanner_flags_secret_patterns(secret):
    """**Validates: Requirements 7.5**

    The secret scanner must flag files containing known API key patterns
    (sk- prefixes and long hex strings) with a non-zero exit code.
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        src = Path(tmp_dir) / "test.py"
        src.write_text(f'API_KEY = "{secret}"\n')
        result = subprocess.run(
            ["python", str(SCRIPT_PATH), str(src)],
            capture_output=True,
        )
    assert result.returncode != 0
