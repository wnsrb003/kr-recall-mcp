"""KR Recall MCP - Korean recall & import-ban verification tools for AI agents."""

from importlib.metadata import PackageNotFoundError, version

try:  # installed package
    __version__ = version("kr-recall-mcp")
except PackageNotFoundError:  # running from source without an install
    __version__ = "0.1.0"

__all__ = ["__version__"]
