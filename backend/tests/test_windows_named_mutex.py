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


def test_runner_mutex_is_machine_wide_so_two_sessions_cannot_both_trade():
    # The autostart task runs in session 0, the app's Run button in the
    # desktop session; a Local\ name would give each session its own mutex.
    from scripts.ai_demo_learning_runner import RUNNER_MUTEX_NAME

    assert RUNNER_MUTEX_NAME.startswith("Global\\")

    name = rf"Global\ForexAIPlatformTest-{uuid4()}"

    with WindowsNamedMutex(name):
        with pytest.raises(RuntimeError, match="already active"):
            with WindowsNamedMutex(name):
                raise AssertionError("The duplicate mutex must never be entered.")
