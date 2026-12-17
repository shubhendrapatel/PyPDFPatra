"""
pypdfpatra.exceptions
~~~~~~~~~~~~~~~~~~~~~
Custom exception hierarchy for PyPDFPatra.
"""


class PyPDFPatraError(Exception):
    """Base exception for all PyPDFPatra library errors."""


class InvalidInputError(PyPDFPatraError, ValueError):
    """Raised when invalid input arguments are passed to the public API."""


class HTMLParseError(PyPDFPatraError):
    """Raised when HTML parsing encounters an unrecoverable error."""


class CSSParseError(PyPDFPatraError):
    """Raised when CSS parsing or stylesheet loading fails."""


class FontLoadError(PyPDFPatraError):
    """Raised when loading or registering a font file fails."""


class LayoutError(PyPDFPatraError):
    """Raised when layout geometry computation fails."""


class RenderError(PyPDFPatraError):
    """Raised when PDF rendering fails."""
