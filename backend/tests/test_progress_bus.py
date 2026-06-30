"""JobProgressBus 单元测试：订阅/取消订阅/发布。"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# 触发 isolated_workspace
import pytest  # noqa: E402

from services.extraction import JobProgressBus  # noqa: E402


def test_subscribe_receives_replay():
    bus = JobProgressBus()
    bus.publish(1, {"id": 1, "status": "extracting", "progress": 0.1})
    q = bus.subscribe(1)
    try:
        msg = q.get(timeout=2)
        assert "data:" in msg
        assert "extracting" in msg
    finally:
        bus.unsubscribe(1, q)


def test_multiple_subscribers_all_receive():
    bus = JobProgressBus()
    q1 = bus.subscribe(2)
    q2 = bus.subscribe(2)
    try:
        bus.publish(2, {"id": 2, "status": "done", "progress": 1.0})
        assert "done" in q1.get(timeout=2)
        assert "done" in q2.get(timeout=2)
    finally:
        bus.unsubscribe(2, q1)
        bus.unsubscribe(2, q2)


def test_unsubscribe_stops_delivery():
    bus = JobProgressBus()
    q = bus.subscribe(3)
    bus.unsubscribe(3, q)
    bus.publish(3, {"id": 3, "status": "failed"})
    assert q.empty()


def test_publish_after_no_subscribers_no_error():
    bus = JobProgressBus()
    bus.publish(99, {"id": 99, "status": "done"})
    # 没人订阅也不应抛
    assert bus.get_snapshot(99) == {"id": 99, "status": "done"}
