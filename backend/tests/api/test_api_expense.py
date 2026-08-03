import pytest

from app import app


@pytest.fixture
def second_username():
    return "testuser2"


@pytest.fixture
def second_name():
    return "testname2"


@pytest.fixture
def second_password():
    return "testpwd2"


@pytest.fixture
def second_user_id(
    admin_client,
    admin_username,
    admin_password,
    second_username,
    second_name,
    second_password,
):
    """Create a second regular user using a dedicated client so the shared
    admin_client/user_client auth headers are left untouched."""
    fresh_client = app.test_client()
    login_data = {"username": admin_username, "password": admin_password}
    response = fresh_client.post("/api/auth", json=login_data)
    assert response.status_code == 200, response.get_json()
    token = response.get_json()["access_token"]
    fresh_client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"

    data = {
        "username": second_username,
        "name": second_name,
        "password": second_password,
    }
    response = fresh_client.post("/api/user/new", json=data)
    assert response.status_code == 200, response.get_json()

    login_data = {"username": second_username, "password": second_password}
    response = fresh_client.post("/api/auth", json=login_data)
    assert response.status_code == 200, response.get_json()
    token = response.get_json()["access_token"]
    fresh_client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"

    response = fresh_client.get("/api/user")
    assert response.status_code == 200
    return response.get_json()["id"]


@pytest.fixture
def user_id(user_client_with_household):
    response = user_client_with_household.get("/api/user")
    assert response.status_code == 200
    return response.get_json()["id"]


@pytest.fixture
def household_id_with_second_member(
    user_client_with_household, household_id, second_user_id
):
    response = user_client_with_household.put(
        f"/api/household/{household_id}/member/{second_user_id}", json={}
    )
    assert response.status_code == 200, response.get_json()
    return household_id


def _paid_for_by_user(paid_for):
    return {e["user_id"]: e["factor"] for e in paid_for}


def _balances_by_user(client, household_id):
    response = client.get(f"/api/household/{household_id}")
    assert response.status_code == 200, response.get_json()
    return {m["id"]: m["expense_balance"] for m in response.get_json()["member"]}


def test_create_expense_with_items_computes_paid_for(
    user_client_with_household,
    household_id_with_second_member,
    user_id,
    second_user_id,
):
    household_id = household_id_with_second_member
    data = {
        "name": "Groceries",
        "amount": 5.0,
        "paid_by": {"id": user_id},
        # required by schema, but should be ignored in favor of items
        "paid_for": [{"id": user_id, "factor": 1}],
        "items": [
            {
                "name": "Milk",
                "quantity": 1,
                "unit": "l",
                "unit_price": 2.0,
                "total_price": 2.0,
            },
            {
                "name": "Bread",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 3.0,
                "total_price": 3.0,
                "assigned_to_id": second_user_id,
            },
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()

    assert len(expense["items"]) == 2
    items_by_name = {i["name"]: i for i in expense["items"]}
    assert items_by_name["Milk"]["total_price"] == 2.0
    assert items_by_name["Milk"]["assigned_to_id"] is None
    assert items_by_name["Bread"]["total_price"] == 3.0
    assert items_by_name["Bread"]["assigned_to_id"] == second_user_id

    factors = _paid_for_by_user(expense["paid_for"])
    # Milk (2.0) split evenly across both members: 1.0 each -> 100 factor
    # Bread (3.0) fully assigned to second_user_id -> +300 factor
    assert factors[user_id] == 100
    assert factors[second_user_id] == 400


def test_create_expense_with_invalid_assigned_to_id_is_rejected(
    user_client_with_household,
    household_id,
    user_id,
    second_user_id,
):
    """second_user_id exists but is never added to this household."""
    data = {
        "name": "Groceries",
        "amount": 5.0,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
        "items": [
            {
                "name": "Milk",
                "quantity": 1,
                "unit": "l",
                "unit_price": 2.0,
                "total_price": 2.0,
                "assigned_to_id": second_user_id,
            },
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 400


def test_update_expense_items_replaces_and_recomputes(
    user_client_with_household,
    household_id_with_second_member,
    user_id,
    second_user_id,
):
    household_id = household_id_with_second_member
    data = {
        "name": "Groceries",
        "amount": 10.0,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()
    assert expense["items"] == []
    factors = _paid_for_by_user(expense["paid_for"])
    assert factors == {user_id: 1}

    update_data = {
        "items": [
            {
                "name": "Cheese",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 4.0,
                "total_price": 4.0,
            }
        ],
    }
    response = user_client_with_household.post(
        f"/api/expense/{expense_id}", json=update_data
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()

    assert len(expense["items"]) == 1
    assert expense["items"][0]["name"] == "Cheese"

    factors = _paid_for_by_user(expense["paid_for"])
    # 4.0 split evenly between the two household members -> 2.0 each -> 200
    assert factors == {user_id: 200, second_user_id: 200}


def test_update_expense_with_invalid_assigned_to_id_is_rejected(
    user_client_with_household,
    household_id,
    user_id,
    second_user_id,
):
    """second_user_id exists but is never added to this household."""
    data = {
        "name": "Groceries",
        "amount": 4.0,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
        "items": [
            {
                "name": "Cheese",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 4.0,
                "total_price": 4.0,
            }
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]

    update_data = {
        "items": [
            {
                "name": "Cheese",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 4.0,
                "total_price": 4.0,
                "assigned_to_id": second_user_id,
            }
        ],
    }
    response = user_client_with_household.post(
        f"/api/expense/{expense_id}", json=update_data
    )
    assert response.status_code == 400

    # the rejected update must not have wiped the existing items
    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()
    assert len(expense["items"]) == 1
    assert expense["items"][0]["name"] == "Cheese"


def test_update_expense_with_empty_items_keeps_paid_for_untouched(
    user_client_with_household, household_id, user_id
):
    data = {
        "name": "Groceries",
        "amount": 10.0,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]

    update_data = {"items": []}
    response = user_client_with_household.post(
        f"/api/expense/{expense_id}", json=update_data
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()

    # items were replaced with an empty list
    assert expense["items"] == []
    # but paid_for was left untouched since the computed factors were empty
    factors = _paid_for_by_user(expense["paid_for"])
    assert factors == {user_id: 1}


def test_item_shares_are_absolute_and_not_renormalized_over_the_amount(
    user_client_with_household,
    household_id_with_second_member,
    user_id,
    second_user_id,
):
    """The printed total may differ from the item sum (tip, rounding, an item
    the OCR missed). Each member still owes exactly what their items cost."""
    household_id = household_id_with_second_member
    data = {
        "name": "Groceries",
        "amount": 12.0,  # deliberately more than the 10.0 of items below
        "paid_by": {"id": user_id},
        "items": [
            {
                "name": "Milk",
                "quantity": 1,
                "unit": "l",
                "unit_price": 6.0,
                "total_price": 6.0,
                "assigned_to_id": user_id,
            },
            {
                "name": "Bread",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 4.0,
                "total_price": 4.0,
                "assigned_to_id": second_user_id,
            },
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()

    balances = _balances_by_user(user_client_with_household, household_id)
    # paid 12.0, owes 6.0 of it
    assert balances[user_id] == pytest.approx(6.0)
    # renormalizing would have made this 4/10 * 12 = 4.8
    assert balances[second_user_id] == pytest.approx(-4.0)


def test_negative_items_lower_the_share_instead_of_being_dropped(
    user_client_with_household, household_id, user_id
):
    """Deposit returns and discounts print as negative lines on the receipt."""
    data = {
        "name": "Groceries",
        "amount": 4.75,
        "paid_by": {"id": user_id},
        "items": [
            {
                "name": "Water",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 5.0,
                "total_price": 5.0,
            },
            {
                "name": "Pfand",
                "quantity": 1,
                "unit": "stk",
                "unit_price": -0.25,
                "total_price": -0.25,
            },
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(
        f"/api/expense/{response.get_json()['id']}"
    )
    assert _paid_for_by_user(response.get_json()["paid_for"]) == {user_id: 475}


def test_create_expense_with_items_but_without_paid_for(
    user_client_with_household, household_id, user_id
):
    """Items describe the split on their own - paid_for is only required when
    there are none."""
    data = {
        "name": "Groceries",
        "amount": 4.0,
        "paid_by": {"id": user_id},
        "items": [
            {
                "name": "Cheese",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 4.0,
                "total_price": 4.0,
            }
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(
        f"/api/expense/{response.get_json()['id']}"
    )
    assert _paid_for_by_user(response.get_json()["paid_for"]) == {user_id: 400}


def test_create_expense_without_items_and_without_paid_for_is_rejected(
    user_client_with_household, household_id, user_id
):
    data = {"name": "Groceries", "amount": 4.0, "paid_by": {"id": user_id}}
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 400


def test_update_expense_clearing_items_falls_back_to_paid_for(
    user_client_with_household,
    household_id_with_second_member,
    user_id,
    second_user_id,
):
    household_id = household_id_with_second_member
    data = {
        "name": "Groceries",
        "amount": 10.0,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
        "items": [
            {
                "name": "Cheese",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 10.0,
                "total_price": 10.0,
                "assigned_to_id": second_user_id,
            }
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert _paid_for_by_user(response.get_json()["paid_for"]) == {second_user_id: 1000}

    # removing every item has to hand the split back to paid_for instead of
    # leaving the item-derived factors in place
    update_data = {
        "items": [],
        "paid_for": [
            {"id": user_id, "factor": 1},
            {"id": second_user_id, "factor": 1},
        ],
    }
    response = user_client_with_household.post(
        f"/api/expense/{expense_id}", json=update_data
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()
    assert expense["items"] == []
    assert _paid_for_by_user(expense["paid_for"]) == {user_id: 1, second_user_id: 1}


def test_create_expense_without_items_behaves_as_before(
    user_client_with_household, household_id, user_id
):
    data = {
        "name": "Groceries",
        "amount": 10.0,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()

    assert expense["items"] == []
    factors = _paid_for_by_user(expense["paid_for"])
    assert factors == {user_id: 1}


def test_get_expense_returns_items(user_client_with_household, household_id, user_id):
    data = {
        "name": "Groceries",
        "amount": 3.5,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
        "items": [
            {
                "name": "Eggs",
                "quantity": 12,
                "unit": "stk",
                "unit_price": 0.29,
                "total_price": 3.5,
                "warning": "quantity might be wrong",
            }
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    expense = response.get_json()

    assert len(expense["items"]) == 1
    item = expense["items"][0]
    assert item["name"] == "Eggs"
    assert item["quantity"] == 12
    assert item["unit"] == "stk"
    assert item["unit_price"] == 0.29
    assert item["total_price"] == 3.5
    assert item["warning"] == "quantity might be wrong"


def test_personal_view_includes_expenses_paid_for_others(
    user_client_with_household,
    household_id_with_second_member,
    user_id,
    second_user_id,
):
    """A scanned receipt whose items are all assigned to someone else leaves
    the paying user with no paid_for share - that must not make the expense
    disappear from their personal statistics/list, since it was still their
    money that paid for it."""
    household_id = household_id_with_second_member
    data = {
        "name": "Snacks for roommate",
        "amount": 20.0,
        "paid_by": {"id": user_id},
        "paid_for": [{"id": user_id, "factor": 1}],
        "items": [
            {
                "name": "Snacks",
                "quantity": 1,
                "unit": "stk",
                "unit_price": 20.0,
                "total_price": 20.0,
                "assigned_to_id": second_user_id,
            },
        ],
    }
    response = user_client_with_household.post(
        f"/api/household/{household_id}/expense", json=data
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(
        f"/api/household/{household_id}/expense?view=1"
    )
    assert response.status_code == 200
    assert len(response.get_json()) == 1

    response = user_client_with_household.get(
        f"/api/household/{household_id}/expense/overview?view=1&frame=2&steps=1"
    )
    assert response.status_code == 200
    overview = response.get_json()["0"]
    assert overview["by_category"] == {"-1": 20.0}


def _item(name, price, **kwargs):
    return {
        "name": name,
        "quantity": 1,
        "unit": "stk",
        "unit_price": price,
        "total_price": price,
        **kwargs,
    }


def _expense_with_items(client, household_id, user_id, items):
    response = client.post(
        f"/api/household/{household_id}/expense",
        json={
            "name": "Groceries",
            "amount": sum(i["total_price"] for i in items),
            "paid_by": {"id": user_id},
            "items": items,
        },
    )
    assert response.status_code == 200, response.get_json()
    expense_id = response.get_json()["id"]
    response = client.get(f"/api/expense/{expense_id}")
    assert response.status_code == 200
    return expense_id, response.get_json()["items"]


def test_updating_items_keeps_their_ids_and_applies_the_new_order(
    user_client_with_household, household_id, user_id
):
    expense_id, items = _expense_with_items(
        user_client_with_household,
        household_id,
        user_id,
        [_item("Milk", 2.0), _item("Bread", 3.0)],
    )
    assert [i["name"] for i in items] == ["Milk", "Bread"]
    ids = {i["name"]: i["id"] for i in items}

    # Same rows, swapped and one renamed - sending the ids back has to update
    # them in place instead of deleting and recreating the whole list.
    response = user_client_with_household.post(
        f"/api/expense/{expense_id}",
        json={
            "items": [
                _item("Bread", 3.0, id=ids["Bread"]),
                _item("Whole milk", 2.0, id=ids["Milk"]),
            ]
        },
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    items = response.get_json()["items"]
    assert [i["name"] for i in items] == ["Bread", "Whole milk"]
    assert [i["id"] for i in items] == [ids["Bread"], ids["Milk"]]


def test_items_without_an_id_are_added_and_omitted_ones_are_removed(
    user_client_with_household, household_id, user_id
):
    expense_id, items = _expense_with_items(
        user_client_with_household,
        household_id,
        user_id,
        [_item("Milk", 2.0), _item("Bread", 3.0)],
    )
    ids = {i["name"]: i["id"] for i in items}

    response = user_client_with_household.post(
        f"/api/expense/{expense_id}",
        json={"items": [_item("Milk", 2.0, id=ids["Milk"]), _item("Butter", 1.0)]},
    )
    assert response.status_code == 200, response.get_json()

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    items = response.get_json()["items"]
    assert [i["name"] for i in items] == ["Milk", "Butter"]
    assert items[0]["id"] == ids["Milk"]
    # Not compared against the dropped Bread id: SQLite hands out the freed
    # rowid again, which says nothing about the row being the same one.
    assert items[1]["id"] != ids["Milk"]


def test_item_id_from_another_expense_is_rejected(
    user_client_with_household, household_id, user_id
):
    _, foreign_items = _expense_with_items(
        user_client_with_household, household_id, user_id, [_item("Milk", 2.0)]
    )
    expense_id, _ = _expense_with_items(
        user_client_with_household, household_id, user_id, [_item("Bread", 3.0)]
    )

    response = user_client_with_household.post(
        f"/api/expense/{expense_id}",
        json={"items": [_item("Hijacked", 3.0, id=foreign_items[0]["id"])]},
    )
    assert response.status_code == 400

    response = user_client_with_household.get(f"/api/expense/{expense_id}")
    assert [i["name"] for i in response.get_json()["items"]] == ["Bread"]
