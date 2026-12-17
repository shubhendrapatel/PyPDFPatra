import logging
import os
import time
import tracemalloc

from pypdfpatra import HTML
from pypdfpatra.logger import logger

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(name)s - %(levelname)s - %(message)s"
    )
    # Start tracing memory and time
    tracemalloc.start()
    start_time = time.perf_counter()

    test_path = os.path.join(os.path.dirname(__file__), "coverage.html")
    pdf = HTML(filename=test_path)
    output_path = os.path.join(os.path.dirname(__file__), "coverage.pdf")
    pdf.write_pdf(output_path)

    # Calculate metrics
    end_time = time.perf_counter()
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    logger.info(f"Generated coverage test at {output_path}")
    logger.info(f"Runtime: {end_time - start_time:.4f} seconds")
    logger.info(f"Peak memory usage: {peak / 10**6:.2f} MB")
