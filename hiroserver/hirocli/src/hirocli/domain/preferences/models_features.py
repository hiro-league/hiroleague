"""The features the owner switches on or off as a whole (``prefs.features``): the ledger (``domain/features.py``) says
which ones may be switched; a feature switched off grants nothing to anyone, its pages hide, Hiro gets none of its
tools and its background work stops (``feature_on``)."""

from __future__ import annotations

from pydantic import BaseModel

from .defaults import pref_field


class FeaturesPreferences(BaseModel):
    """The owner's switches for whole features."""

    # The ids of the features switched off. Empty by default: every feature is on. An id the ledger doesn't let the
    # owner switch is ignored. Saved whole: the list is the setting.
    off: list[str] = pref_field(
        write_whole=True,
        default_factory=list,
        title="Features turned off",
        description="Features switched off as a whole: their pages, Hiro's tools and their background work.",
    )
