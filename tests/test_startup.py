"""Tek kopya koruması ve açılış yardımcıları."""

import sys
import uuid

import pytest

from xyrox_voice import startup


@pytest.mark.skipif(sys.platform != "win32", reason="Windows mutex")
def test_second_instance_is_detected():
    name = f"Local\\Xyron.Test.{uuid.uuid4().hex}"
    first = startup.acquire_single_instance(name)
    assert first not in (None, True)
    assert startup.acquire_single_instance(name) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows mutex")
def test_different_names_do_not_block_each_other():
    a = startup.acquire_single_instance(f"Local\\Xyron.Test.{uuid.uuid4().hex}")
    b = startup.acquire_single_instance(f"Local\\Xyron.Test.{uuid.uuid4().hex}")
    assert a is not None and b is not None


def test_focus_returns_false_when_no_window_matches():
    assert startup.focus_existing_window(f"no-such-window-{uuid.uuid4().hex}") is False


def test_signature_is_written_in_order():
    from xyrox_voice.splash import Signature
    signature = Signature(330)
    amounts = [int(signature.frame(t).sum()) for t in (0.0, 0.3, 0.6, 1.0)]
    assert amounts[0] == 0
    assert amounts == sorted(amounts) and amounts[-1] > 2 * amounts[1]


def test_waiting_only_redraws_the_underline():
    from xyrox_voice.splash import Signature
    signature = Signature(330)
    full, waiting = signature.frame(1.0), signature.waiting(0.2)
    changed = (full != waiting).any(axis=1).nonzero()[0]
    assert changed.size and changed.min() > full.shape[0] // 3
