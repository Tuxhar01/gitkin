# Property-based tests for config / Env_Loader (Property 10)
# Feature: necrocommit, Property 10: missing env var error names the missing field

import os

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from config import Settings

# groq_api_key is the only required field; it accepts GROQ_API_KEY or the legacy OPENAI_API_KEY.
_REQUIRED_FIELDS = ["groq_api_key"]
_ALIASES = {"groq_api_key": ["GROQ_API_KEY", "OPENAI_API_KEY"]}


# Feature: necrocommit, Property 10: missing env var error names the missing field
@given(field=st.sampled_from(_REQUIRED_FIELDS))
@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_missing_env_var_error_mentions_field_name(field):
    """For any required Settings field left unset, the ValidationError raised at
    startup must contain that field's name in its string representation.
    Validates: Requirements 7.2"""
    names = _ALIASES[field]
    originals = {name: os.environ.pop(name, None) for name in names}

    try:
        with pytest.raises(ValidationError) as exc_info:
            # _env_file=None isolates the test from a developer's real backend/.env
            Settings(_env_file=None)
        assert field in str(exc_info.value).lower(), (
            f"Expected field name '{field}' in ValidationError message, "
            f"got: {str(exc_info.value)}"
        )
    finally:
        for name, value in originals.items():
            if value is not None:
                os.environ[name] = value