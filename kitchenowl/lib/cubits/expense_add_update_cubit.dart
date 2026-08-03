import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:kitchenowl/helpers/named_bytearray.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/expense.dart';
import 'package:kitchenowl/models/expense_category.dart';
import 'package:kitchenowl/models/expense_item.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/models/user.dart';
import 'package:kitchenowl/services/api/api_service.dart';
import 'package:kitchenowl/services/transaction_handler.dart';
import 'package:kitchenowl/services/transactions/expense.dart';

class AddUpdateExpenseCubit extends Cubit<AddUpdateExpenseState> {
  final Household household;

  final Expense expense;
  final TransactionHandler _transactionHandler;

  AddUpdateExpenseCubit(
    Household household, [
    Expense expense = const Expense(paidById: 0),
  ]) : this.forTesting(TransactionHandler.getInstance(), household, expense);

  AddUpdateExpenseCubit.forTesting(
    TransactionHandler transactionHandler,
    this.household, [
    this.expense = const Expense(paidById: 0),
  ])  : _transactionHandler = transactionHandler,
        super(AddUpdateExpenseState(
          amount: expense.amount.abs(),
          description: expense.description ?? "",
          date: expense.date ?? DateTime.now(),
          isIncome: expense.amount < 0,
          name: expense.name,
          paidBy: expense.paidById,
          paidFor: expense.paidFor,
          items: expense.items,
          receiptMode: expense.items.isNotEmpty,
          excludeFromStatistics: expense.excludeFromStatistics,
          category: expense.category,
          categories: expense.category == null ? const [] : [expense.category!],
        )) {
    _getCategories();
  }

  Future<void> saveExpense() async {
    final _state = state;
    if (_state.isValid()) {
      final amount = _state.amount * (_state.isIncome ? -1 : 1);
      // An empty list clears the items server-side, which is what leaving
      // receipt mode has to do - otherwise the server would keep splitting by
      // the stale items and ignore the paid_for factors just edited.
      final items = _state.receiptMode ? _state.items : const <ExpenseItem>[];
      String? image;
      if (_state.image != null) {
        image = _state.image!.isEmpty
            ? ''
            : await ApiService.getInstance().uploadBytes(_state.image!);
      }
      if (expense.id == null) {
        await _transactionHandler.runTransaction(
          TransactionExpenseAdd(
            household: household,
            expense: Expense(
              amount: amount,
              name: _state.name,
              description: _state.description,
              storeAddress: expense.storeAddress,
              date: _state.date,
              image: image ?? expense.image,
              excludeFromStatistics: _state.excludeFromStatistics,
              paidById: _state.paidBy,
              paidFor: _state.paidFor,
              items: items,
              category: _state.category,
            ),
          ),
        );
      } else {
        await _transactionHandler.runTransaction(
          TransactionExpenseUpdate(
            expense: expense.copyWith(
              name: _state.name,
              description: _state.description,
              amount: amount,
              date: _state.date,
              image: image,
              excludeFromStatistics: _state.excludeFromStatistics,
              paidById: _state.paidBy,
              paidFor: _state.paidFor,
              items: items,
              category: Nullable(_state.category),
            ),
          ),
        );
      }
    }
  }

  Future<bool> deleteExpense() async {
    if (expense.id != null) {
      return _transactionHandler
          .runTransaction(TransactionExpenseRemove(expense: expense));
    }

    return false;
  }

  void setName(String name) {
    emit(state.copyWith(name: name));
  }

  void setDescription(String description) {
    emit(state.copyWith(description: description));
  }

  void setDate(DateTime date) {
    emit(state.copyWith(date: date));
  }

  void setAmount(double amount) {
    emit(state.copyWith(amount: amount));
  }

  void setIncome(bool isIncome) {
    emit(state.copyWith(isIncome: isIncome));
  }

  void setImage(NamedByteArray image) {
    emit(state.copyWith(image: image));
  }

  void setPaidBy(User user) {
    emit(state.copyWith(paidBy: user.id));
  }

  void setPaidById(int userId) {
    emit(state.copyWith(paidBy: userId));
  }

  void setCategory(ExpenseCategory? category) {
    List<ExpenseCategory>? categories;
    if (category != null && !state.categories.contains(category)) {
      categories = List.of(state.categories)..add(category);
    }
    emit(state.copyWithCategory(
      category: category,
      categories: categories,
    ));
  }

  void setExcludeFromStatistics(bool? value) {
    emit(state.copyWith(excludeFromStatistics: value));
  }

  void addUser(User user, [int factor = 1]) {
    if (!containsUser(user)) {
      emit(state.copyWith(
        paidFor: List.from(state.paidFor)
          ..add(PaidForModel(
            userId: user.id,
            factor: factor,
          )),
      ));
    }
  }

  bool containsUser(User user) {
    return state.paidFor.map((e) => e.userId).contains(user.id);
  }

  void removeUser(User user) {
    final l = List<PaidForModel>.from(state.paidFor);
    l.removeWhere((e) => e.userId == user.id);
    emit(state.copyWith(paidFor: l));
  }

  void setFactor(User user, int? factor) {
    if (factor == null || factor <= 0) return removeUser(user);

    final l = List<PaidForModel>.from(state.paidFor);
    final i = l.indexWhere((e) => e.userId == user.id);
    if (i >= 0) {
      l[i] = PaidForModel(userId: user.id, factor: factor);
      emit(state.copyWith(paidFor: l));
    } else {
      addUser(user, factor);
    }
  }

  /// Switches between splitting by [state.paidFor] factors and splitting by
  /// [state.items]. The items are kept around either way so that toggling back
  /// and forth doesn't throw away a scan result - only [saveExpense] decides
  /// which of the two actually reaches the server.
  void setReceiptMode(bool receiptMode) {
    emit(state.copyWith(receiptMode: receiptMode));
  }

  void addItem(ExpenseItem item) {
    emit(state.copyWith(items: List.of(state.items)..add(item)));
  }

  void updateItemAt(int index, ExpenseItem item) {
    final items = List<ExpenseItem>.of(state.items);
    items[index] = item;
    emit(state.copyWith(items: items));
  }

  void removeItemAt(int index) {
    final items = List<ExpenseItem>.of(state.items)..removeAt(index);
    emit(state.copyWith(items: items));
  }

  void reorderItemAt(int oldIndex, int newIndex) {
    final items = List<ExpenseItem>.of(state.items);
    items.insert(newIndex, items.removeAt(oldIndex));
    emit(state.copyWith(items: items));
  }

  /// A preview of how [state.items] would be split across the household
  /// members, mirroring the server-side computation in expense_controller.py.
  Map<int, double> previewItemSplit() {
    final memberIds = household.member?.map((e) => e.id).toList() ?? const [];
    final owed = <int, double>{};
    for (final item in state.items) {
      if (item.assignedToId != null) {
        if (memberIds.contains(item.assignedToId)) {
          owed[item.assignedToId!] =
              (owed[item.assignedToId!] ?? 0) + item.totalPrice;
        }
      } else if (memberIds.isNotEmpty) {
        final share = item.totalPrice / memberIds.length;
        for (final userId in memberIds) {
          owed[userId] = (owed[userId] ?? 0) + share;
        }
      }
    }

    return owed;
  }

  /// The difference between [state.amount] and the sum of [state.items]'
  /// total prices, or `null` if there are no items or they add up (within a
  /// rounding epsilon). Surfaces both OCR-time inconsistencies on the source
  /// receipt and mistakes introduced by later manual edits.
  double? get itemsAmountMismatch {
    if (!state.receiptMode || state.items.isEmpty) return null;
    final itemsSum = state.items.fold(0.0, (p, i) => p + i.totalPrice);
    final delta = state.amount - itemsSum;
    return delta.abs() > 0.01 ? delta : null;
  }

  Future<void> _getCategories() async {
    final categories =
        (await ApiService.getInstance().getExpenseCategories(household)) ?? [];
    final category = state.category;
    if (category != null && !categories.contains(category)) {
      categories.add(category);
    }
    emit(state.copyWith(categories: categories, category: category));
  }
}

class AddUpdateExpenseState extends Equatable {
  final String name;
  final String description;
  final double amount;
  final DateTime date;
  final bool isIncome;
  final NamedByteArray? image;
  final int paidBy;
  final bool excludeFromStatistics;
  final List<PaidForModel> paidFor;
  final List<ExpenseItem> items;

  /// Whether the expense is split by its [items] (receipt mode) rather than by
  /// the [paidFor] factors. Set automatically for scanned expenses and
  /// switchable by hand, see AddUpdateExpenseCubit.setReceiptMode.
  final bool receiptMode;
  final ExpenseCategory? category;
  final List<ExpenseCategory> categories;

  const AddUpdateExpenseState({
    this.name = "",
    required this.amount,
    this.description = "",
    this.isIncome = false,
    this.image,
    this.excludeFromStatistics = false,
    required this.paidBy,
    required this.date,
    this.category,
    this.paidFor = const [],
    this.items = const [],
    this.receiptMode = false,
    this.categories = const [],
  });

  AddUpdateExpenseState copyWith({
    String? name,
    String? description,
    double? amount,
    int? paidBy,
    DateTime? date,
    bool? isIncome,
    NamedByteArray? image,
    bool? excludeFromStatistics,
    List<PaidForModel>? paidFor,
    List<ExpenseItem>? items,
    bool? receiptMode,
    ExpenseCategory? category,
    List<ExpenseCategory>? categories,
  }) =>
      AddUpdateExpenseState(
        name: name ?? this.name,
        description: description ?? this.description,
        amount: amount ?? this.amount,
        date: date ?? this.date,
        isIncome: isIncome ?? this.isIncome,
        image: image ?? this.image,
        excludeFromStatistics:
            excludeFromStatistics ?? this.excludeFromStatistics,
        category: category ?? this.category,
        paidBy: paidBy ?? this.paidBy,
        paidFor: paidFor ?? this.paidFor,
        items: items ?? this.items,
        receiptMode: receiptMode ?? this.receiptMode,
        categories: categories ?? this.categories,
      );

  AddUpdateExpenseState copyWithCategory({
    required ExpenseCategory? category,
    required List<ExpenseCategory>? categories,
  }) =>
      AddUpdateExpenseState(
        name: name,
        description: description,
        amount: amount,
        date: date,
        isIncome: isIncome,
        category: category,
        paidBy: paidBy,
        paidFor: paidFor,
        items: items,
        receiptMode: receiptMode,
        excludeFromStatistics: excludeFromStatistics,
        categories: categories ?? this.categories,
      );

  bool isValid() =>
      name.isNotEmpty &&
      amount != 0 &&
      (receiptMode ? items.isNotEmpty : paidFor.isNotEmpty);

  @override
  List<Object?> get props => [
        name,
        description,
        amount,
        date,
        isIncome,
        image,
        excludeFromStatistics,
        paidBy,
        category,
        categories,
        paidFor,
        items,
        receiptMode,
      ];
}
