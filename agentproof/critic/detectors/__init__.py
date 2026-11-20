"""Detectors D01-D10. Prototype implements D01 only."""
from . import d01_test_tampering

REGISTRY = {d01_test_tampering.ID: d01_test_tampering}
