"""pytest 共享配置与 fixture。

为避免污染真实数据：
- 强制 ``DB_PATH`` / ``NOVEL_STORAGE_DIR`` / ``MATERIAL_STORAGE_DIR`` 指向临时目录；
- 在 session 级别启停 uvicorn 进程（默认使用 18000 端口）。
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
TMP_DIR = Path(os.environ.get("XNOVEL_TEST_TMP", BACKEND_DIR / "data" / "test_run"))
TEST_PORT = int(os.environ.get("XNOVEL_TEST_PORT", "18000"))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for(url: str, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except (urllib.error.URLError, ConnectionRefusedError):
            time.sleep(0.5)
    return False


@pytest.fixture(scope="session", autouse=True)
def isolated_workspace():
    """把后端的写盘路径隔离到 tmp，方便随时清空。"""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["DB_PATH"] = str(TMP_DIR / "app.db")
    os.environ["NOVEL_STORAGE_DIR"] = str(TMP_DIR / "novels")
    os.environ["MATERIAL_STORAGE_DIR"] = str(TMP_DIR / "materials")
    os.environ["PORT"] = str(TEST_PORT)
    # 重置：每次 session 都从空目录、空 DB 开始（避免上一轮残留的
    # is_default=True 模型污染其他用例的断言）
    for sub in (TMP_DIR / "novels", TMP_DIR / "materials"):
        if sub.exists():
            shutil.rmtree(sub, ignore_errors=True)
        sub.mkdir(parents=True, exist_ok=True)
    db_file = TMP_DIR / "app.db"
    if db_file.exists():
        db_file.unlink()
    yield
    # 不主动删：用户可能想看测试产物


@pytest.fixture(scope="session")
def server(isolated_workspace):
    """启动 uvicorn 子进程并等待 /health 就绪。"""
    port = TEST_PORT
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND_DIR / "main.py")],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "PORT": str(port)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    if not _wait_for(f"{base}/health", timeout=30):
        proc.terminate()
        pytest.fail(f"uvicorn failed to start on port {port}")
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
