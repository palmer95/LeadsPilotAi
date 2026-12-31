import harness  # noqa: F401  must come first: it cuts off every real service
import pytest


@pytest.fixture(autouse=True)
def clean():
    harness.reset_all()
    yield


@pytest.fixture
def client():
    return harness.flask_app.test_client()
