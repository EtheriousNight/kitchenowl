import calendar
from typing import Any
from datetime import datetime, timezone, timedelta
from dateutil.relativedelta import relativedelta
from sqlalchemy.sql.expression import desc
from sqlalchemy import or_, case
from app.errors import InvalidUsage, NotFoundRequest
from flask import jsonify, Blueprint
from flask_jwt_extended import current_user, jwt_required
from sqlalchemy import func
from app import db
from app.helpers import validate_args, authorize_household, RequiredRights
from app.models import (
    Expense,
    ExpensePaidFor,
    ExpenseCategory,
    ExpenseItem,
    HouseholdMember,
)
from app.service.recalculate_balances import recalculateBalances
from app.service.file_has_access_or_download import file_has_access_or_download
from .schemas import (
    GetExpenses,
    AddExpense,
    UpdateExpense,
    AddExpenseCategory,
    UpdateExpenseCategory,
    GetExpenseOverview,
)

expense = Blueprint("expense", __name__)
expenseHousehold = Blueprint("expense", __name__)


def _sync_expense_items(
    expense: Expense, items_args: list[dict[str, Any]], household_id: int
) -> list[ExpenseItem]:
    """Bring the ExpenseItem rows of the expense in line with items_args and
    return them in the given order.

    Items carrying an id are updated in place instead of being recreated, so
    editing an expense keeps its item rows addressable. position mirrors the
    order of items_args, which is what the client's drag-and-drop reordering
    produces - relying on the ids to come out in that order only worked by
    accident of auto-increment."""
    existing = {item.id: item for item in expense.items}
    kept: set[int] = set()
    for item_data in items_args:
        assigned_to_id = item_data.get("assigned_to_id")
        if assigned_to_id is not None and not HouseholdMember.find_by_ids(
            household_id, assigned_to_id
        ):
            raise InvalidUsage("assigned_to_id is not a member of this household")
        item_id = item_data.get("id")
        if item_id is not None:
            # Without this an id from another expense would let the caller
            # rewrite rows they don't own.
            if item_id not in existing:
                raise InvalidUsage("id is not an item of this expense")
            kept.add(item_id)

    for item_id, item in existing.items():
        if item_id not in kept:
            item.delete()

    items: list[ExpenseItem] = []
    for position, item_data in enumerate(items_args):
        item_id = item_data.get("id")
        item = existing[item_id] if item_id is not None else ExpenseItem()
        item.name = item_data["name"]
        item.quantity = item_data["quantity"]
        item.unit = item_data.get("unit")
        item.unit_price = item_data["unit_price"]
        item.total_price = item_data["total_price"]
        item.assigned_to_id = item_data.get("assigned_to_id")
        item.warning = item_data.get("warning")
        item.position = position
        item.expense = expense
        item.save()
        items.append(item)
    return items


def _compute_paid_for_factors_from_items(
    items: list[ExpenseItem], household_id: int
) -> dict[int, int]:
    """Compute the per-member ExpensePaidFor.factor (cents owed) implied by the
    given items. Items without an assigned_to_id are split evenly across all
    current household members; items assigned to a member that is no longer
    part of the household are ignored.

    For an expense with items these factors are absolute cents, not relative
    shares - see recalculateBalances(). That is what makes negative positions
    (deposit returns, discounts) work: they lower the assignee's share instead
    of being dropped."""
    member_ids = {m.user_id for m in HouseholdMember.find_by_household(household_id)}
    owed: dict[int, float] = {}
    for item in items:
        if item.assigned_to_id is not None:
            if item.assigned_to_id in member_ids:
                owed[item.assigned_to_id] = (
                    owed.get(item.assigned_to_id, 0) + item.total_price
                )
        elif member_ids:
            share = item.total_price / len(member_ids)
            for user_id in member_ids:
                owed[user_id] = owed.get(user_id, 0) + share
    factors = {user_id: round(amount * 100) for user_id, amount in owed.items()}
    return {user_id: cents for user_id, cents in factors.items() if cents != 0}


def _replace_paid_for_with_factors(expense: Expense, factors: dict[int, int]):
    for con in list(expense.paid_for):
        con.delete()
    for user_id, factor in factors.items():
        con = ExpensePaidFor(factor=factor)
        con.expense = expense
        con.user_id = user_id
        con.save()


@expenseHousehold.route("", methods=["GET"])
@jwt_required()
@authorize_household()
@validate_args(GetExpenses)
def getAllExpenses(args, household_id):
    filter = [Expense.household_id == household_id]
    if "startAfterId" in args:
        filter.append(Expense.id < args["startAfterId"])
    if "startAfterDate" in args:
        filter.append(
            Expense.date
            < datetime.fromtimestamp(args["startAfterDate"] / 1000, timezone.utc)
        )
    if "endBeforeDate" in args:
        filter.append(
            Expense.date
            > datetime.fromtimestamp(args["endBeforeDate"] / 1000, timezone.utc)
        )

    if "view" in args and args["view"] == 1:
        subquery = (
            db.session.query(ExpensePaidFor.expense_id)
            .filter(ExpensePaidFor.user_id == current_user.id)
            .scalar_subquery()
        )
        # Also surface expenses the user paid for in full on someone else's
        # behalf (e.g. a scanned receipt whose items were all assigned to
        # other household members) - not just ones they owe a share of,
        # otherwise those expenses silently vanish from the personal view.
        filter.append(
            or_(Expense.id.in_(subquery), Expense.paid_by_id == current_user.id)
        )

    if "filter" in args:
        if None in args["filter"]:
            filter.append(
                or_(
                    Expense.category_id == None, Expense.category_id.in_(args["filter"])
                )
            )
        else:
            filter.append(Expense.category_id.in_(args["filter"]))

    if "search" in args and args["search"]:
        if "*" in args["search"] or "_" in args["search"]:
            query = (
                args["search"].replace("_", "__").replace("*", "%").replace("?", "_")
            )
        else:
            query = "%{0}%".format(args["search"])
        filter.append(Expense.name.ilike(query))

    return jsonify(
        [
            e.obj_to_full_dict()
            for e in Expense.query.order_by(desc(Expense.date))
            .filter(*filter)
            .join(Expense.category, isouter=True)
            .limit(30)
            .all()
        ]
    )


@expense.route("/<int:id>", methods=["GET"])
@jwt_required()
def getExpenseById(id):
    expense = Expense.find_by_id(id)
    if not expense:
        raise NotFoundRequest()
    expense.checkAuthorized()
    return jsonify(expense.obj_to_full_dict())


@expenseHousehold.route("", methods=["POST"])
@jwt_required()
@authorize_household()
@validate_args(AddExpense)
def addExpense(args, household_id):
    member = HouseholdMember.find_by_ids(household_id, args["paid_by"]["id"])
    if not member:
        raise NotFoundRequest()
    # Either of the two describes how the amount is distributed - items take
    # precedence, but without both there is nothing to split.
    if not args.get("items") and not args.get("paid_for"):
        raise InvalidUsage("Either items or paid_for is required")
    expense = Expense()
    expense.name = args["name"]
    expense.amount = args["amount"]
    expense.household_id = household_id
    if "description" in args:
        expense.description = args["description"]
    if "store_address" in args:
        expense.store_address = args["store_address"]
    if "date" in args:
        expense.date = datetime.fromtimestamp(args["date"] / 1000, timezone.utc)
    if "photo" in args and args["photo"] != expense.photo:
        expense.photo = file_has_access_or_download(args["photo"], expense.photo)
    if "category" in args:
        if args["category"] is not None:
            category = ExpenseCategory.find_by_id(args["category"])
            expense.category = category
    if "exclude_from_statistics" in args:
        expense.exclude_from_statistics = args["exclude_from_statistics"]
    expense.paid_by_id = member.user_id
    expense.save()
    # An explicitly empty item list means "this expense has no items" and has
    # to fall back to the paid_for split, otherwise clearing the items of an
    # expense would leave it with no way to distribute the amount at all.
    new_items = (
        _sync_expense_items(expense, args["items"], household_id)
        if "items" in args
        else []
    )
    if new_items:
        _replace_paid_for_with_factors(
            expense, _compute_paid_for_factors_from_items(new_items, household_id)
        )
        recalculateBalances(household_id)
    else:
        member.expense_balance = (member.expense_balance or 0) + expense.amount
        member.save()
        factor_sum = 0
        for user_data in args["paid_for"]:
            if HouseholdMember.find_by_ids(household_id, user_data["id"]):
                factor_sum += user_data["factor"]
        for user_data in args["paid_for"]:
            member_for = HouseholdMember.find_by_ids(household_id, user_data["id"])
            if member_for:
                con = ExpensePaidFor(
                    factor=user_data["factor"],
                )
                con.user_id = member_for.user_id
                con.expense = expense
                con.save()
                member_for.expense_balance = (member_for.expense_balance or 0) - (
                    con.factor / factor_sum
                ) * expense.amount
                member_for.save()
    return jsonify(expense.obj_to_dict())


@expense.route("/<int:id>", methods=["POST"])
@jwt_required()
@validate_args(UpdateExpense)
def updateExpense(args, id):  # noqa: C901
    expense = Expense.find_by_id(id)
    if not expense:
        raise NotFoundRequest()
    expense.checkAuthorized()

    if "name" in args:
        expense.name = args["name"]
    if "amount" in args:
        expense.amount = args["amount"]
    if "description" in args:
        expense.description = args["description"]
    if "store_address" in args:
        expense.store_address = args["store_address"]
    if "date" in args:
        expense.date = datetime.fromtimestamp(args["date"] / 1000, timezone.utc)
    if "photo" in args and args["photo"] != expense.photo:
        expense.photo = file_has_access_or_download(args["photo"], expense.photo)
    if "category" in args:
        if args["category"] is not None:
            category = ExpenseCategory.find_by_id(args["category"])
            expense.category = category
        else:
            expense.category = None
    if "exclude_from_statistics" in args:
        expense.exclude_from_statistics = args["exclude_from_statistics"]
    if "paid_by" in args:
        member = HouseholdMember.find_by_ids(
            expense.household_id, args["paid_by"]["id"]
        )
        if member:
            expense.paid_by_id = member.user_id
    expense.save()
    new_items = (
        _sync_expense_items(expense, args["items"], expense.household_id)
        if "items" in args
        else []
    )
    if new_items:
        _replace_paid_for_with_factors(
            expense,
            _compute_paid_for_factors_from_items(new_items, expense.household_id),
        )
    elif "paid_for" in args:
        for con in expense.paid_for:
            user_ids = [e["id"] for e in args["paid_for"]]
            if con.user.id not in user_ids:
                con.delete()
        for user_data in args["paid_for"]:
            member = HouseholdMember.find_by_ids(expense.household_id, user_data["id"])
            if member:
                con = ExpensePaidFor.find_by_ids(expense.id, member.user_id)
                if con:
                    if "factor" in user_data and user_data["factor"]:
                        con.factor = user_data["factor"]
                else:
                    con = ExpensePaidFor(
                        factor=user_data["factor"],
                    )
                    con.expense = expense
                    con.user_id = member.user_id
                con.save()
    recalculateBalances(expense.household_id)
    return jsonify(expense.obj_to_dict())


@expense.route("/<int:id>", methods=["DELETE"])
@jwt_required()
def deleteExpenseById(id):
    expense = Expense.find_by_id(id)
    if not expense:
        raise NotFoundRequest()
    expense.checkAuthorized()

    expense.delete()
    recalculateBalances(expense.household_id)
    return jsonify({"msg": "DONE"})


@expenseHousehold.route("/recalculate-balances")
@jwt_required()
@authorize_household(required=RequiredRights.ADMIN)
def calculateBalances(household_id):
    recalculateBalances(household_id)


@expenseHousehold.route("/categories", methods=["GET"])
@jwt_required()
@authorize_household()
def getExpenseCategories(household_id):
    return jsonify(
        [
            e.obj_to_dict()
            for e in ExpenseCategory.all_from_household_by_name(household_id)
        ]
    )


@expenseHousehold.route("/overview", methods=["GET"])
@jwt_required()
@authorize_household()
@validate_args(GetExpenseOverview)
def getExpenseOverview(args, household_id):
    thisMonthStart = datetime.now(timezone.utc).date().replace(day=1)

    steps = args["steps"] if "steps" in args else 5
    frame = args["frame"] if "frame" in args and args["frame"] is not None else 2
    page = args["page"] if "page" in args and args["page"] is not None else 0

    factor = 1
    by_category_query = (
        Expense.query.filter(
            Expense.household_id == household_id,
            Expense.exclude_from_statistics == False,
        )
        .group_by(Expense.category_id, ExpenseCategory.id)
        .join(Expense.category, isouter=True)
    )

    groupByStr = "YYYY-MM" if "postgresql" in db.engine.name else "%Y-%m"
    if frame < 3:
        groupByStr += "-DD" if "postgresql" in db.engine.name else "-%d"
    if frame < 1:
        groupByStr += " HH24" if "postgresql" in db.engine.name else " %H"

    by_subframe_query = Expense.query.filter(
        Expense.household_id == household_id,
        Expense.exclude_from_statistics == False,
    ).group_by(
        func.to_char(Expense.date, groupByStr).label("day")
        if "postgresql" in db.engine.name
        else func.strftime(groupByStr, Expense.date)
    )

    if "view" in args and args["view"] == 1:
        filterQuery = (
            db.session.query(ExpensePaidFor.expense_id)
            .filter(ExpensePaidFor.user_id == current_user.id)
            .scalar_subquery()
        )

        s1 = (
            ExpensePaidFor.query.with_entities(
                ExpensePaidFor.expense_id.label("expense_id"),
                func.sum(ExpensePaidFor.factor).label("total"),
            )
            .group_by(ExpensePaidFor.expense_id)
            .subquery()
        )
        s2 = (
            ExpensePaidFor.query.with_entities(
                ExpensePaidFor.expense_id.label("expense_id"),
                (ExpensePaidFor.factor.cast(db.Float) / s1.c.total).label("factor"),
            )
            .filter(ExpensePaidFor.user_id == current_user.id)
            .join(s1, ExpensePaidFor.expense_id == s1.c.expense_id)
            .subquery()
        )

        # Also surface expenses the user paid for in full on someone else's
        # behalf (e.g. a scanned receipt whose items were all assigned to
        # other household members) - not just ones they owe a share of,
        # otherwise those expenses silently vanish from the personal view
        # even though the user's own money paid for them.
        factor = case(
            (s2.c.factor != None, s2.c.factor),  # noqa: E711
            (Expense.paid_by_id == current_user.id, 1),
            else_=0,
        )

        by_category_query = by_category_query.filter(
            or_(Expense.id.in_(filterQuery), Expense.paid_by_id == current_user.id)
        ).outerjoin(s2, Expense.id == s2.c.expense_id)
        by_subframe_query = by_subframe_query.filter(
            or_(Expense.id.in_(filterQuery), Expense.paid_by_id == current_user.id)
        ).outerjoin(s2, Expense.id == s2.c.expense_id)

    def getFilterForStepAgo(stepAgo: int):
        start = None
        end = None
        if frame == 0:  # daily
            start = datetime.now(timezone.utc).date() - timedelta(days=stepAgo)
            end = start + timedelta(hours=24)
        elif frame == 1:  # weekly
            start = datetime.now(timezone.utc).date() - relativedelta(
                days=7, weekday=calendar.MONDAY, weeks=stepAgo
            )
            end = start + timedelta(days=7)
        elif frame == 2:  # monthly
            start = thisMonthStart - relativedelta(months=stepAgo)
            end = start + relativedelta(months=1)
        elif frame == 3:  # yearly
            start = datetime.now(timezone.utc).date().replace(
                day=1, month=1
            ) - relativedelta(years=stepAgo)
            end = start + relativedelta(years=1)

        return Expense.date >= start, Expense.date <= end

    def getOverviewForStepAgo(stepAgo: int):
        return {
            "by_category": {
                (e.id or -1): (float(e.balance) or 0)
                for e in by_category_query.with_entities(
                    ExpenseCategory.id.label("id"),
                    func.sum(Expense.amount * factor).label("balance"),
                )
                .filter(*getFilterForStepAgo(stepAgo))
                .all()
            },
            "by_subframe": {
                e.day: (float(e.balance) or 0)
                for e in by_subframe_query.with_entities(
                    func.to_char(Expense.date, groupByStr).label("day")
                    if "postgresql" in db.engine.name
                    else func.strftime(groupByStr, Expense.date).label("day"),
                    func.sum(Expense.amount * factor).label("balance"),
                )
                .filter(*getFilterForStepAgo(stepAgo))
                .all()
            },
        }

    byStep = {
        i: getOverviewForStepAgo(i) for i in range(page * steps, steps + page * steps)
    }

    return jsonify(byStep)


@expenseHousehold.route("/categories", methods=["POST"])
@jwt_required()
@authorize_household()
@validate_args(AddExpenseCategory)
def addExpenseCategory(args, household_id):
    category = ExpenseCategory()
    category.name = args["name"]
    category.color = args["color"]
    if "budget" in args:
        category.budget = args["budget"]
    category.household_id = household_id
    category.save()
    return jsonify(category.obj_to_dict())


@expense.route("/categories/<int:id>", methods=["DELETE"])
@jwt_required()
def deleteExpenseCategoryById(id):
    category = ExpenseCategory.find_by_id(id)
    if not category:
        raise NotFoundRequest()
    category.checkAuthorized()
    category.delete()
    return jsonify({"msg": "DONE"})


@expense.route("/categories/<int:id>", methods=["POST"])
@jwt_required()
@validate_args(UpdateExpenseCategory)
def updateExpenseCategory(args, id):
    category = ExpenseCategory.find_by_id(id)
    if not category:
        raise NotFoundRequest()
    category.checkAuthorized()

    if "name" in args:
        category.name = args["name"]
    if "color" in args:
        category.color = args["color"]
    if "budget" in args:
        category.budget = args["budget"]

    category.save()

    if "merge_category_id" in args and args["merge_category_id"] != id:
        mergeCategory = ExpenseCategory.find_by_id(args["merge_category_id"])
        if mergeCategory:
            category.merge(mergeCategory)

    return jsonify(category.obj_to_dict())
