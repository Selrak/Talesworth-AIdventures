"""The 33 original levels live in the private `graphics/` submodule (Selrak/Talesworth-AIdventures-data).

Fetch it with `git submodule update --init`, or regenerate it from the SWF (flash_decompress/README.md).
"""
try:
    from graphics.original_levels import ORIGINAL_LEVELS
except ImportError:
    print("original_levels: graphics/ submodule missing, no original levels available "
          "(run `git submodule update --init` or see flash_decompress/README.md).")
    ORIGINAL_LEVELS = []
