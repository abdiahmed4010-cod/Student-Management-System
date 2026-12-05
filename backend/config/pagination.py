"""
Global API pagination configuration for AL-IMAAMA (Phase 2 / DEP-07).
"""

import os

from rest_framework.pagination import PageNumberPagination


def _get_positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        return value if value > 0 else default
    except ValueError:
        return default


class StudentlyPageNumberPagination(PageNumberPagination):
    """
    Bounded page-number pagination for DRF list ViewSets.
    - Prevents unexpectedly large unbounded responses.
    - Preserves standard DRF metadata: count, next, previous, results.
    - Allows optional `?page_size=N` override up to max_page_size.
    """

    page_size = _get_positive_int_env("API_DEFAULT_PAGE_SIZE", 100)
    page_size_query_param = "page_size"
    max_page_size = _get_positive_int_env("API_MAX_PAGE_SIZE", 500)
