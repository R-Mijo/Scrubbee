# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Scrubbee: local pattern-assisted privacy preparation."""
from .core import ScrubVault, ScrubReport, scrub_text, restore_text, scrub_bytes, scrub_file
__version__ = '1.0.0rc1'
__all__ = ['ScrubVault', 'ScrubReport', 'scrub_text', 'restore_text', 'scrub_bytes', 'scrub_file']
