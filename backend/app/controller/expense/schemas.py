from marshmallow import fields, Schema

from app.util import MultiDictList


class CustomInteger(fields.Integer):
    def _deserialize(self, value, attr, data, **kwargs):
        if not value:
            return None
        return super()._deserialize(value, attr, data, **kwargs)


class GetExpenses(Schema):
    view = fields.Integer()
    startAfterId = fields.Integer(validate=lambda a: a >= 0)
    startAfterDate = fields.Integer(validate=lambda a: a >= 0)
    endBeforeDate = fields.Integer(validate=lambda a: a >= 0)
    filter = MultiDictList(CustomInteger(allow_none=True))
    search = fields.String(allow_none=True)


class AddExpense(Schema):
    class User(Schema):
        id = fields.Integer(required=True, validate=lambda a: a > 0)
        name = fields.String(validate=lambda a: a and not a.isspace())
        factor = fields.Integer(load_default=1)

    class Item(Schema):
        # Set for items that already exist on the expense - those are updated
        # in place so their row (and id) survives an edit.
        id = fields.Integer(allow_none=True)
        name = fields.String(required=True, validate=lambda a: a and not a.isspace())
        quantity = fields.Float(required=True)
        unit = fields.String(
            required=True, validate=lambda a: a in ("stk", "kg", "g", "ml", "l")
        )
        unit_price = fields.Float(required=True)
        total_price = fields.Float(required=True)
        assigned_to_id = fields.Integer(allow_none=True)
        warning = fields.String(allow_none=True)

    name = fields.String(required=True)
    amount = fields.Float(required=True)
    description = fields.String()
    store_address = fields.String(allow_none=True)
    date = fields.Integer()
    photo = fields.String()
    category = fields.Integer(allow_none=True)
    paid_by = fields.Nested(User(), required=True)
    # Required unless items are given - an expense described by its items
    # derives the split from them (see addExpense).
    paid_for = fields.List(fields.Nested(User()))
    items = fields.List(fields.Nested(Item()))
    exclude_from_statistics = fields.Boolean()


class UpdateExpense(Schema):
    class User(Schema):
        id = fields.Integer(required=True, validate=lambda a: a > 0)
        name = fields.String(validate=lambda a: a and not a.isspace())
        factor = fields.Integer(load_default=1)

    class Item(Schema):
        # Set for items that already exist on the expense - those are updated
        # in place so their row (and id) survives an edit.
        id = fields.Integer(allow_none=True)
        name = fields.String(required=True, validate=lambda a: a and not a.isspace())
        quantity = fields.Float(required=True)
        unit = fields.String(
            required=True, validate=lambda a: a in ("stk", "kg", "g", "ml", "l")
        )
        unit_price = fields.Float(required=True)
        total_price = fields.Float(required=True)
        assigned_to_id = fields.Integer(allow_none=True)
        warning = fields.String(allow_none=True)

    name = fields.String()
    amount = fields.Float()
    description = fields.String()
    store_address = fields.String(allow_none=True)
    date = fields.Integer()
    photo = fields.String()
    category = fields.Integer(allow_none=True)
    paid_by = fields.Nested(User())
    paid_for = fields.List(fields.Nested(User()))
    items = fields.List(fields.Nested(Item()))
    exclude_from_statistics = fields.Boolean()


class AddExpenseCategory(Schema):
    name = fields.String(required=True, validate=lambda a: a and not a.isspace())
    color = fields.Integer(validate=lambda i: i >= 0, allow_none=True)
    budget = fields.Float(allow_none=True)


class UpdateExpenseCategory(Schema):
    name = fields.String(validate=lambda a: a and not a.isspace())
    color = fields.Integer(validate=lambda i: i >= 0, allow_none=True)
    budget = fields.Float(allow_none=True)

    # if set this merges the specified category into this category thus combining them to one
    merge_category_id = fields.Integer(
        validate=lambda a: a > 0,
        allow_none=True,
    )


class GetExpenseOverview(Schema):
    # household = 0, personal = 1
    view = fields.Integer()
    # daily = 0, weekly = 1, montly = 2, yearly = 3
    frame = fields.Integer(validate=lambda a: a >= 0 and a <= 3)
    # how many frames are looked at
    steps = fields.Integer(validate=lambda a: a > 0)
    # used for pagination (i.e. start of steps, now=0)
    page = fields.Integer(
        validate=lambda a: a >= 0,
        allow_none=True,
    )
