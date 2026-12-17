import io
import logging
from pathlib import Path

import pytest

from pypdfpatra import (
    HTML,
    CSSParseError,
    FontLoadError,
    HTMLParseError,
    InvalidInputError,
    LayoutError,
    PyPDFPatraError,
    RenderError,
)
from pypdfpatra.logger import logger


def test_library_logger_uses_null_handler_only():
    # Assert no StreamHandler is attached by default at library import time
    assert any(isinstance(h, logging.NullHandler) for h in logger.handlers)
    assert not any(type(h) is logging.StreamHandler for h in logger.handlers)


def test_exception_hierarchy():
    for exc_cls in (
        InvalidInputError,
        HTMLParseError,
        CSSParseError,
        FontLoadError,
        LayoutError,
        RenderError,
    ):
        assert issubclass(exc_cls, PyPDFPatraError)

    # InvalidInputError remains backwards-compatible with ValueError
    assert issubclass(InvalidInputError, ValueError)

    with pytest.raises(InvalidInputError):
        HTML()

    with pytest.raises(ValueError):
        HTML()


def test_write_pdf_returns_bytes_when_target_is_none():
    doc = HTML(string="<html><body><h1>Hello Bytes</h1></body></html>")

    pdf_bytes = doc.write_pdf()

    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes


def test_write_pdf_writes_to_binary_stream():
    doc = HTML(string="<html><body><p>Stream Output</p></body></html>")
    buffer = io.BytesIO()

    result = doc.write_pdf(buffer)

    assert result is None
    data = buffer.getvalue()
    assert data.startswith(b"%PDF-")
    assert b"%%EOF" in data


def test_write_pdf_accepts_pathlib_path(tmp_path: Path):
    out_file = tmp_path / "output.pdf"
    doc = HTML(string="<html><body><p>PathLike Output</p></body></html>")

    result = doc.write_pdf(out_file)

    assert result is None
    assert out_file.exists()
    data = out_file.read_bytes()
    assert data.startswith(b"%PDF-")
    assert b"%%EOF" in data
