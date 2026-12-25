import pytest

from jobn_api.local_ai_runtime import LOCAL_MODEL_LOCK


def _reset_local_model_lock() -> None:
    """Drop loop binding so sequential lock tests can run across event loops."""
    LOCAL_MODEL_LOCK._locked = False
    LOCAL_MODEL_LOCK._waiters = None
    LOCAL_MODEL_LOCK._loop = None


@pytest.fixture(autouse=True)
def reset_shared_local_model_lock():
    _reset_local_model_lock()
    yield
    _reset_local_model_lock()
