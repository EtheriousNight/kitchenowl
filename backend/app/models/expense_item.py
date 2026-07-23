from typing import Self, TYPE_CHECKING, cast
from app import db
from sqlalchemy.orm import Mapped

Model = db.Model
if TYPE_CHECKING:
    from app.models import Expense
    from app.helpers.db_model_base import DbModelBase

    Model = DbModelBase


class ExpenseItem(Model):
    __tablename__ = "expense_item"

    id: Mapped[int] = db.Column(db.Integer, primary_key=True)
    expense_id: Mapped[int] = db.Column(
        db.Integer, db.ForeignKey("expense.id"), nullable=False
    )
    name: Mapped[str] = db.Column(db.String(128), nullable=False)
    quantity: Mapped[float] = db.Column(db.Float(), nullable=False)
    unit: Mapped[str | None] = db.Column(db.String())
    unit_price: Mapped[float] = db.Column(db.Float(), nullable=False)
    total_price: Mapped[float] = db.Column(db.Float(), nullable=False)
    assigned_to_id: Mapped[int | None] = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=True
    )
    warning: Mapped[str | None] = db.Column(db.String())

    expense: Mapped["Expense"] = cast(
        Mapped["Expense"],
        db.relationship(
            "Expense",
            back_populates="items",
        ),
    )

    @classmethod
    def find_by_ids(cls, expense_id: int, id: int) -> Self | None:
        return cls.query.filter(cls.expense_id == expense_id, cls.id == id).first()

    @classmethod
    def all_from_expense(cls, expense_id: int) -> list[Self]:
        return cls.query.filter(cls.expense_id == expense_id).order_by(cls.id).all()
