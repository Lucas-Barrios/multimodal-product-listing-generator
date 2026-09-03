"""A tested multimodal pipeline that turns product images and catalogue
metadata into validated e-commerce listings.

Importing this package has no side effects: no network calls, no dataset
downloads, no file writes and no logging configuration.
"""

from __future__ import annotations

__version__ = "1.0.0"

__all__ = [
    "ProductData",
    "ProductListing",
    "ApiResult",
    "OpenAIClient",
    "PipelineConfig",
    "run_pipeline",
    "quality_report",
    "__version__",
]


def __getattr__(name: str):
    """Lazily resolve public names so importing the package stays cheap."""
    if name in ("ProductData", "ProductListing"):
        from . import models

        return getattr(models, name)
    if name in ("ApiResult", "OpenAIClient"):
        from . import openai_client

        return getattr(openai_client, name)
    if name in ("PipelineConfig", "run_pipeline"):
        from . import pipeline

        return getattr(pipeline, name)
    if name == "quality_report":
        from .quality import quality_report

        return quality_report
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
