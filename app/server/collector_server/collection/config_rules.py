from __future__ import annotations

from .date_source import DateRule
from .filter_engine import FilterEngine
from .models import CollectorConfig
from .token_template import FolderTemplate


def validate_config(config: CollectorConfig) -> None:
    if not config.name.strip():
        raise ValueError("Name is required")
    if not config.input_folder.strip():
        raise ValueError("Input folder is required")
    if config.source_type == "worker" and not config.worker_id.strip():
        raise ValueError("Worker sources need a worker")
    if not config.output_folder.strip():
        raise ValueError("Output folder is required")
    template = FolderTemplate(config.folder_template)
    if template.uses_window():
        raise ValueError("{window:...} tokens aren't supported yet")
    FilterEngine(config.filters)
    DateRule(config.date_source, config.filename_pattern)
