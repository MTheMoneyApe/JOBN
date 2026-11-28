import pytest
from pydantic import ValidationError

from jobn_api.models import Preferences, ProfileCreate


def test_profile_rejects_unsafe_professional_urls():
    with pytest.raises(ValidationError):
        ProfileCreate(
            name="Ada Example",
            email="ada@example.com",
            portfolio="javascript:alert(1)",
        )


def test_preferences_validate_currency_and_salary():
    with pytest.raises(ValidationError):
        Preferences(currency="usd")
    with pytest.raises(ValidationError):
        Preferences(minimum_salary=-1)
