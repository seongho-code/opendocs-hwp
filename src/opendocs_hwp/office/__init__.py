"""Shared pieces of the DOCX / ODT export and import (see ``export`` and ``importers``).

``ir`` is the neutral document model every converter goes through, ``safe`` reads untrusted ZIP/XML,
``from_hwpx`` turns HWPX bytes into the model and ``to_hwpx`` builds HWPX bytes from it.
"""
