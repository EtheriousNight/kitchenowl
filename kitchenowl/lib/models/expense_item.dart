import 'package:kitchenowl/models/model.dart';
import 'package:kitchenowl/models/nullable.dart';

class ExpenseItem extends Model {
  final int? id;
  final String name;
  final double quantity;
  final String? unit;
  final double unitPrice;
  final double totalPrice;
  final int? assignedToId;
  final String? warning;

  const ExpenseItem({
    this.id,
    required this.name,
    required this.quantity,
    this.unit,
    required this.unitPrice,
    required this.totalPrice,
    this.assignedToId,
    this.warning,
  });

  factory ExpenseItem.fromJson(Map<String, dynamic> map) => ExpenseItem(
        id: map['id'],
        name: map['name'],
        quantity: (map['quantity'] as num).toDouble(),
        unit: map['unit'],
        unitPrice: (map['unit_price'] as num).toDouble(),
        totalPrice: (map['total_price'] as num).toDouble(),
        assignedToId: map['assigned_to_id'],
        warning: map['warning'],
      );

  ExpenseItem copyWith({
    String? name,
    double? quantity,
    Nullable<String>? unit,
    double? unitPrice,
    double? totalPrice,
    Nullable<int>? assignedToId,
    Nullable<String>? warning,
  }) =>
      ExpenseItem(
        id: id,
        name: name ?? this.name,
        quantity: quantity ?? this.quantity,
        unit: (unit ?? Nullable(this.unit)).value,
        unitPrice: unitPrice ?? this.unitPrice,
        totalPrice: totalPrice ?? this.totalPrice,
        assignedToId: (assignedToId ?? Nullable(this.assignedToId)).value,
        warning: (warning ?? Nullable(this.warning)).value,
      );

  @override
  List<Object?> get props => [
        id,
        name,
        quantity,
        unit,
        unitPrice,
        totalPrice,
        assignedToId,
        warning,
      ];

  @override
  Map<String, dynamic> toJson() => {
        // Lets the server update this item's row in place instead of dropping
        // and recreating it on every save.
        if (id != null) "id": id,
        "name": name,
        "quantity": quantity,
        if (unit != null) "unit": unit,
        "unit_price": unitPrice,
        "total_price": totalPrice,
        if (assignedToId != null) "assigned_to_id": assignedToId,
        if (warning != null) "warning": warning,
      };
}
