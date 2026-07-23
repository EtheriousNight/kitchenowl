import 'package:equatable/equatable.dart';
import 'package:kitchenowl/models/expense_item.dart';

class ReceiptScan extends Equatable {
  final List<ExpenseItem> items;
  final String? storeName;
  final String? storeAddress;
  final double? amount;
  final DateTime? date;
  final double? amountMismatch;
  final String? rawResponse;
  final String? photo;

  const ReceiptScan({
    required this.items,
    this.storeName,
    this.storeAddress,
    this.amount,
    this.date,
    this.amountMismatch,
    this.rawResponse,
    this.photo,
  });

  factory ReceiptScan.fromJson(Map<String, dynamic> map) => ReceiptScan(
        items: List<ExpenseItem>.from(
          (map['items'] as List).map((e) => ExpenseItem.fromJson(e)),
        ),
        storeName: map['store_name'],
        storeAddress: map['store_address'],
        amount: (map['amount'] as num?)?.toDouble(),
        date: map['date'] != null
            ? DateTime.fromMillisecondsSinceEpoch(map['date'], isUtc: true)
            : null,
        amountMismatch: (map['amount_mismatch'] as num?)?.toDouble(),
        rawResponse: map['raw_response'],
        photo: map['photo'],
      );

  @override
  List<Object?> get props => [
        items,
        storeName,
        storeAddress,
        amount,
        date,
        amountMismatch,
        rawResponse,
        photo,
      ];
}
