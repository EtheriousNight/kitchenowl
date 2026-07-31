from __future__ import annotations
from typing import Self, TYPE_CHECKING, cast

from app import db
from sqlalchemy.orm import Mapped

Model = db.Model
if TYPE_CHECKING:
    from app.models import File, Recipe
    from app.helpers.db_model_base import DbModelBase

    Model = DbModelBase


class RecipeSourceImage(Model):
    """A photo the recipe was scanned from (e.g. a cookbook page), kept for
    later reference - distinct from the recipe's title photo, which the user
    sets separately.
    """

    __tablename__ = "recipe_source_image"

    recipe_id: Mapped[int] = db.Column(
        db.Integer, db.ForeignKey("recipe.id"), primary_key=True
    )
    filename: Mapped[str] = db.Column(
        db.String(), db.ForeignKey("file.filename"), primary_key=True
    )
    position: Mapped[int] = db.Column(db.Integer, default=0)

    recipe: Mapped["Recipe"] = cast(
        Mapped["Recipe"],
        db.relationship(
            "Recipe",
            back_populates="source_images",
        ),
    )
    file: Mapped["File"] = cast(
        Mapped["File"],
        db.relationship(
            "File",
            back_populates="recipe_source_images",
            lazy="joined",
        ),
    )

    @classmethod
    def find_by_ids(cls, recipe_id: int, filename: str) -> Self | None:
        return cls.query.filter(
            cls.recipe_id == recipe_id, cls.filename == filename
        ).first()
