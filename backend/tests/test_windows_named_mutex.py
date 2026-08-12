from uuid import uuid4

import pytest

from app.services.windows_named_mutex import WindowsNamedMutex


def test_named_mutex_blocks_a_second_runner_instance():
    name = rf"Local\ForexAIPlatformTest-{uuid4()}"

    with WindowsNamedMutex(name):
        with pytest.raises(
            RuntimeError,
            match="already active",
        ):
            with WindowsNamedMutex(name):
                raise AssertionError("The duplicate mutex must never be entered.")

    with WindowsNamedMutex(name):
        pass
