from sqlalchemy import func
from app.models import Expense, ExpenseItem, ExpensePaidFor, HouseholdMember
from app import db


def recalculateBalances(household_id: int):
    for member in HouseholdMember.find_by_household(household_id):
        member.expense_balance = float(
            Expense.query.with_entities(func.sum(Expense.amount).label("balance"))
            .filter(
                Expense.paid_by_id == member.user_id,
                Expense.household_id == household_id,
            )
            .first()
            .balance
            or 0
        )
        for paid_for in ExpensePaidFor.query.filter(
            ExpensePaidFor.user_id == member.user_id,
            ExpensePaidFor.expense_id.in_(
                db.session.query(Expense.id)
                .filter(Expense.household_id == household_id)
                .scalar_subquery()
            ),
        ).all():
            if ExpenseItem.query.filter(
                ExpenseItem.expense_id == paid_for.expense_id
            ).first():
                # An expense described by its items owes exactly what those
                # items cost, so the factor is absolute cents. Renormalizing it
                # over the expense amount would silently redistribute any
                # difference between the printed total and the item sum, and
                # would break as soon as deposit returns push a share negative.
                owed = paid_for.factor / 100
            else:
                factor_sum = (
                    Expense.query.with_entities(
                        func.sum(ExpensePaidFor.factor).label("factor_sum")
                    )
                    .filter(ExpensePaidFor.expense_id == paid_for.expense_id)
                    .first()
                    .factor_sum
                )
                owed = (paid_for.factor / factor_sum) * paid_for.expense.amount
            member.expense_balance = member.expense_balance - owed
        member.save()
