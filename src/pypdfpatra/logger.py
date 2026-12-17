"""
pypdfpatra.logger
~~~~~~~~~~~~~~~~~
Logging configuration for the PyPDFPatra library.

Following Python library best practices, PyPDFPatra only attaches a
``NullHandler`` and does not configure global handlers or log levels.
Host applications can enable log output via ``logging.basicConfig()`` or
by configuring the ``"pypdfpatra"`` logger directly.
"""

import logging

logger = logging.getLogger("pypdfpatra")
logger.addHandler(logging.NullHandler())
