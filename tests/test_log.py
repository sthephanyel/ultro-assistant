"""Teste do log em arquivo: sem rede, sem modelo e sem som."""

import logging
import tempfile
import unittest
from pathlib import Path

from ultro.core import log


class LogSetupTest(unittest.TestCase):
    def test_writes_to_file_and_creates_the_folder(self):
        logger = logging.getLogger("ultro")
        before = list(logger.handlers)
        with tempfile.TemporaryDirectory() as tmp:
            path = log.setup(Path(tmp) / "logs" / "ultro.log")
            try:
                logging.getLogger("ultro.teste").info("olá log")
                for handler in logger.handlers:
                    handler.flush()
                self.assertIn("ultro.teste: olá log", path.read_text(encoding="utf-8"))
            finally:
                for handler in logger.handlers[:]:
                    if handler not in before:
                        handler.close()
                        logger.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
