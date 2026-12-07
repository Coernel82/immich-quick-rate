"""Tests (standard library only): ``python -m unittest discover`` from the project root."""
import immich_quick_rate.core
import immich_quick_rate.web

# keep the test output readable: silence the request log
immich_quick_rate.core.log = lambda *a: None
immich_quick_rate.web.log = lambda *a: None
