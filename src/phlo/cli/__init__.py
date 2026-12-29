"""
Phlo CLI

Command-line interface for Phlo pipelines.

Available commands:
- phlo test            - Run tests with optional local mode
- phlo pipeline create - Interactive pipeline scaffolding
- plus plugin commands from installed packages

Usage:
    phlo [command] [options]

Examples:
    phlo test weather_observations --local
    phlo pipeline create --type ingestion --domain weather
"""

from importlib.metadata import version

__version__ = version("phlo")
