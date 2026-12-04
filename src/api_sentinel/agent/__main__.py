"""Entry point for ``python -m api_sentinel.agent``."""

import sys

from .cli import main

sys.exit(main())
