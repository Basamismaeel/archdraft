"""Test fixtures: the reference models (see archdraft.references) plus helpers for the tests."""

from archdraft.references import BANKING_REQUIREMENTS, banking_model, online_store_model
from archdraft.schema import C4Model, Relationship

__all__ = ["BANKING_REQUIREMENTS", "banking_model", "online_store_model", "relationship"]


def relationship(model: C4Model, rid: str) -> Relationship:
    """A relationship of the model by id (tests change one and check the rule that fires)."""
    return next(r for r in model.relationships if r.id == rid)
