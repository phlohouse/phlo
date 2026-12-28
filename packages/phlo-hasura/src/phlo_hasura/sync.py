"""Hasura metadata export and import.

Example:
    >>> from phlo_hasura.sync import HasuraMetadataSync
    >>> syncer = HasuraMetadataSync()
    >>> metadata = syncer.export_metadata("backup.json")
    >>> syncer.import_metadata("backup.json")

"""

import json
from pathlib import Path
from typing import Any

from phlo_hasura.client import HasuraClient


class HasuraMetadataSync:
    """Write Hasura's metadata to a file, and put a file's metadata back."""

    def __init__(self, client: HasuraClient | None = None):
        """Initialize metadata sync.

        ``client`` defaults to a new HasuraClient built with default settings.

        Example:
            >>> syncer = HasuraMetadataSync()
            >>> custom_syncer = HasuraMetadataSync(HasuraClient())
        """
        self.client = client or HasuraClient()

    def export_metadata(self, output_path: str | Path | None = None) -> dict[str, Any]:
        """Export Hasura metadata, optionally saving it to a JSON file.

        Raise OSError when writing the output file fails.

        Example:
            >>> syncer = HasuraMetadataSync()
            >>> metadata = syncer.export_metadata()
            >>> syncer.export_metadata("backup.json")
        """
        metadata = self.client.export_metadata()

        if output_path:
            output_path = Path(output_path)
            with output_path.open("w") as f:
                json.dump(metadata, f, indent=2)

        return metadata

    def import_metadata(self, input_path: str | Path) -> dict[str, Any]:
        """Import Hasura metadata from file, replacing the current metadata.

        Raise FileNotFoundError when the input file does not exist,
        json.JSONDecodeError when it contains invalid JSON, and
        requests.RequestException when the API call fails.

        Example:
            >>> syncer = HasuraMetadataSync()
            >>> syncer.import_metadata("backup.json")
        """
        input_path = Path(input_path)

        with input_path.open() as f:
            metadata = json.load(f)

        return self.client.apply_metadata(metadata)
