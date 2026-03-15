import structlog

from src.gui.models.log_capture import LogCapture


def test_capture_receives_log_lines() -> None:
    capture = LogCapture()
    capture.install()

    logger = structlog.get_logger("test.module")
    logger.info("hello", key="value")

    lines = capture.drain()
    assert len(lines) == 1
    assert "hello" in lines[0]["message"]
    assert lines[0]["level"] == "info"
    assert lines[0]["logger"] == "test.module"

    capture.uninstall()


def test_drain_clears_buffer() -> None:
    capture = LogCapture()
    capture.install()
    structlog.get_logger("x").warning("msg")
    capture.drain()
    assert capture.drain() == []
    capture.uninstall()


def test_buffer_capped_at_500() -> None:
    capture = LogCapture()
    capture.install()
    logger = structlog.get_logger("x")
    for i in range(600):
        logger.info("line", i=i)
    lines = capture.drain()
    assert len(lines) <= 500
    capture.uninstall()