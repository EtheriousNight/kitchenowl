import 'package:flutter_test/flutter_test.dart';
import 'package:kitchenowl/cubits/expense_add_update_cubit.dart';
import 'package:kitchenowl/models/expense.dart';
import 'package:kitchenowl/models/expense_item.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/services/transaction.dart';
import 'package:kitchenowl/services/transaction_handler.dart';
import 'package:kitchenowl/services/transactions/expense.dart';

const household = Household(id: 1, name: "Test household");
const item = ExpenseItem(
  name: "Milk",
  quantity: 1,
  unitPrice: 2.0,
  totalPrice: 2.0,
);

/// Records every transaction handed to it instead of hitting the network,
/// so tests can assert saveExpense()/deleteExpense() go through the
/// Transaction pattern rather than calling ApiService directly.
class RecordingTransactionHandler extends TransactionHandler {
  final List<Transaction> transactions = [];

  RecordingTransactionHandler() : super.internal();

  @override
  Future<T> runTransaction<T>(
    Transaction<T> t, {
    bool forceOffline = false,
    bool saveTransaction = true,
  }) {
    transactions.add(t);
    return t.runLocal();
  }
}

void main() {
  test("saveExpense() adds a new expense via TransactionExpenseAdd", () async {
    final handler = RecordingTransactionHandler();
    final cubit = AddUpdateExpenseCubit.forTesting(handler, household);
    cubit.setName("Groceries");
    cubit.setAmount(12.5);
    cubit.setReceiptMode(true);
    cubit.addItem(item);

    await cubit.saveExpense();

    expect(handler.transactions, hasLength(1));
    final transaction = handler.transactions.single as TransactionExpenseAdd;
    expect(transaction.household, household);
    expect(transaction.expense.name, "Groceries");
    expect(transaction.expense.amount, 12.5);
    expect(transaction.expense.items, [item]);
  });

  test("leaving receipt mode keeps the items locally but doesn't send them",
      () async {
    final handler = RecordingTransactionHandler();
    const existing = Expense(
      id: 42,
      name: "Groceries",
      amount: 5,
      paidById: 1,
      paidFor: [PaidForModel(userId: 1, factor: 1)],
      items: [item],
    );
    final cubit =
        AddUpdateExpenseCubit.forTesting(handler, household, existing);
    expect(cubit.state.receiptMode, isTrue);

    cubit.setReceiptMode(false);
    await cubit.saveExpense();

    // Still around in case the user switches back, but an empty list is what
    // reaches the server so it stops splitting by the stale items.
    expect(cubit.state.items, [item]);
    final transaction = handler.transactions.single as TransactionExpenseUpdate;
    expect(transaction.expense.items, isEmpty);
  });

  test("receipt mode without items is invalid even when paidFor is set",
      () async {
    final handler = RecordingTransactionHandler();
    const existing = Expense(
      id: 42,
      name: "Groceries",
      amount: 5,
      paidById: 1,
      paidFor: [PaidForModel(userId: 1, factor: 1)],
    );
    final cubit =
        AddUpdateExpenseCubit.forTesting(handler, household, existing);
    cubit.setReceiptMode(true);

    await cubit.saveExpense();

    expect(handler.transactions, isEmpty);
  });

  test("saveExpense() updates an existing expense via TransactionExpenseUpdate",
      () async {
    final handler = RecordingTransactionHandler();
    const existing = Expense(
      id: 42,
      name: "Old name",
      amount: 5,
      paidById: 1,
      items: [item],
    );
    final cubit =
        AddUpdateExpenseCubit.forTesting(handler, household, existing);
    cubit.setName("New name");

    await cubit.saveExpense();

    expect(handler.transactions, hasLength(1));
    final transaction = handler.transactions.single as TransactionExpenseUpdate;
    expect(transaction.expense.id, 42);
    expect(transaction.expense.name, "New name");
  });

  test("saveExpense() does nothing when the state is invalid", () async {
    final handler = RecordingTransactionHandler();
    final cubit = AddUpdateExpenseCubit.forTesting(handler, household);
    // no name, no amount, no items/paidFor -> invalid

    await cubit.saveExpense();

    expect(handler.transactions, isEmpty);
  });

  test(
      "deleteExpense() removes an existing expense via TransactionExpenseRemove",
      () async {
    final handler = RecordingTransactionHandler();
    const existing = Expense(id: 7, name: "To delete", amount: 5, paidById: 1);
    final cubit =
        AddUpdateExpenseCubit.forTesting(handler, household, existing);

    final result = await cubit.deleteExpense();

    expect(result, isTrue);
    expect(handler.transactions, hasLength(1));
    expect(handler.transactions.single, isA<TransactionExpenseRemove>());
  });

  test("deleteExpense() is a no-op for an expense that was never saved",
      () async {
    final handler = RecordingTransactionHandler();
    final cubit = AddUpdateExpenseCubit.forTesting(handler, household);

    final result = await cubit.deleteExpense();

    expect(result, isFalse);
    expect(handler.transactions, isEmpty);
  });
}
