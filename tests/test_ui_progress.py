"""Spinner/status lines: elapsed time, n/N progress and plain-mode output."""

from __future__ import annotations

import io

from src.ui.console import make_console
from src.ui.progress import ServiceProgress, StatusLine, format_elapsed, llm_status


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_format_elapsed() -> None:
    assert format_elapsed(0) == "00:00"
    assert format_elapsed(42.9) == "00:42"
    assert format_elapsed(125) == "02:05"
    assert format_elapsed(3725) == "1:02:05"
    assert format_elapsed(-5) == "00:00"


def test_status_line_renders_the_label_with_n_of_total_and_elapsed_time() -> None:
    clock = Clock()
    line = StatusLine("[2/4] Álvaro está pensando", clock)
    clock.now += 42
    assert line.text() == "[2/4] Álvaro está pensando... 00:42"


def test_service_progress_prints_start_and_end_with_duration_in_plain_mode() -> None:
    clock = Clock()
    console = make_console(file=io.StringIO(), plain=True, record=True, width=100)
    with ServiceProgress(console, {"alvaro": "Álvaro"}, clock=clock, plain=True) as progress:
        progress(2, 4, "alvaro", "start")
        clock.now += 42
        progress(2, 4, "alvaro", "ok")
    text = console.export_text()
    assert "[2/4] Álvaro está pensando..." in text
    assert "[2/4] Álvaro está pensando: terminado en 00:42" in text


def test_service_progress_closes_an_open_status_when_interrupted() -> None:
    clock = Clock()
    console = make_console(file=io.StringIO(), plain=True, record=True, width=100)
    try:
        with ServiceProgress(console, clock=clock, plain=True) as progress:
            progress(1, 2, "pepe", "start")
            clock.now += 3
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    assert "terminado en 00:03" in console.export_text()


def test_service_progress_reports_overrides_and_failures() -> None:
    console = make_console(file=io.StringIO(), plain=True, record=True, width=100)
    with ServiceProgress(console, plain=True) as progress:
        progress(1, 2, "ana", "override")
        progress(2, 2, "bruno", "failed")
    text = console.export_text()
    assert "[1/2] ana: lo decidiste tú, no hace falta pensar" in text and "[2/2] bruno: no pudo" in text


def test_llm_status_on_a_pipe_prints_two_lines() -> None:
    clock = Clock()
    console = make_console(file=io.StringIO(), plain=True, record=True, width=100)
    with llm_status(console, "Generando", clock):
        clock.now += 65
    assert console.export_text().splitlines() == ["Generando...", "Generando: terminado en 01:05"]
