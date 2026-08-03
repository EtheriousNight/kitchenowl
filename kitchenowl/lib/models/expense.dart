import 'package:kitchenowl/models/model.dart';

import 'expense_category.dart';
import 'expense_item.dart';
import 'nullable.dart';

class Expense extends Model {
  final int? id;
  final String name;
  final String? description;
  final String? storeAddress;
  final double amount;
  final String? image;
  final String? imageHash;
  final DateTime? date;
  final bool excludeFromStatistics;
  final ExpenseCategory? category;
  final int paidById;
  final List<PaidForModel> paidFor;
  final List<ExpenseItem> items;

  bool get isIncome => amount < 0;

  const Expense({
    this.id,
    this.name = '',
    this.amount = 0,
    this.description,
    this.storeAddress,
    this.image,
    this.imageHash,
    required this.paidById,
    this.paidFor = const [],
    this.items = const [],
    this.date,
    this.category,
    this.excludeFromStatistics = false,
  });

  factory Expense.fromJson(Map<String, dynamic> map) {
    List<PaidForModel> paidFor = const [];
    if (map.containsKey('paid_for')) {
      paidFor = List.from(map['paid_for'].map((e) => PaidForModel.fromJson(e)));
    }
    List<ExpenseItem> items = const [];
    if (map.containsKey('items')) {
      items = List.from(map['items'].map((e) => ExpenseItem.fromJson(e)));
    }

    return Expense(
      id: map['id'],
      name: map['name'],
      amount: map['amount'],
      description: map['description'],
      storeAddress: map['store_address'],
      image: map['photo'],
      imageHash: map['photo_hash'],
      excludeFromStatistics: map['exclude_from_statistics'],
      category: map['category'] != null
          ? ExpenseCategory.fromJson(map['category'])
          : null,
      date: DateTime.fromMillisecondsSinceEpoch(map['date'], isUtc: true)
          .toLocal(),
      paidById: map['paid_by_id'] ?? map['paid_by']['id'],
      paidFor: paidFor,
      items: items,
    );
  }

  Expense copyWith({
    String? name,
    double? amount,
    String? description,
    Nullable<String>? storeAddress,
    DateTime? date,
    String? image,
    bool? excludeFromStatistics,
    Nullable<ExpenseCategory>? category,
    int? paidById,
    List<PaidForModel>? paidFor,
    List<ExpenseItem>? items,
  }) =>
      Expense(
        id: id,
        name: name ?? this.name,
        amount: amount ?? this.amount,
        description: description ?? this.description,
        storeAddress: (storeAddress ?? Nullable(this.storeAddress)).value,
        date: date ?? this.date,
        image: image ?? this.image,
        imageHash: imageHash,
        category: (category ?? Nullable(this.category)).value,
        paidById: paidById ?? this.paidById,
        paidFor: paidFor ?? this.paidFor,
        items: items ?? this.items,
        excludeFromStatistics:
            excludeFromStatistics ?? this.excludeFromStatistics,
      );

  @override
  List<Object?> get props => [
        id,
        name,
        amount,
        description,
        storeAddress,
        image,
        imageHash,
        category,
        date,
        paidById,
        paidFor,
        items,
        excludeFromStatistics,
      ];

  @override
  Map<String, dynamic> toJson() {
    assert(date != null);

    return {
      "name": name,
      "amount": amount,
      "description": description,
      "store_address": storeAddress,
      if (image != null) "photo": image,
      "category": category?.id,
      "exclude_from_statistics": excludeFromStatistics,
      "date": date!.toUtc().millisecondsSinceEpoch,
      "paid_by": {"id": paidById},
      "paid_for": paidFor.map((e) => e.toJson()).toList(),
      // Always sent, including when empty: an omitted key would make the
      // server keep the previously stored items, so items could never be
      // removed again. An empty list falls back to the paid_for split.
      "items": items.map((e) => e.toJson()).toList(),
    };
  }

  @override
  Map<String, dynamic> toJsonWithId() => toJson()
    ..addAll({
      "id": id,
      if (imageHash != null) "photo_hash": imageHash,
      "category": category?.toJsonWithId(),
    });
}

class PaidForModel extends Model {
  final int userId;
  final int factor;

  const PaidForModel({required this.userId, this.factor = 1});

  @override
  List<Object?> get props => [userId, factor];

  @override
  Map<String, dynamic> toJson() => {
        "id": userId,
        "factor": factor,
      };

  factory PaidForModel.fromJson(Map<String, dynamic> map) {
    return PaidForModel(
      userId: map['user_id'] ?? map['id'],
      factor: map['factor'],
    );
  }
}
