import 'package:flutter_test/flutter_test.dart';
import 'package:kitchenowl/models/receipt_scan.dart';

void main() {
  test("ReceiptScan should deserialize all fields", () {
    final scan = ReceiptScan.fromJson({
      "items": [
        {
          "name": "Milch",
          "quantity": 2.0,
          "unit": "stk",
          "unit_price": 1.5,
          "total_price": 3.0,
          "warning": null,
        }
      ],
      "store_name": "Test Store",
      "store_address": "Musterstraße 1, 12345 Musterstadt",
      "amount": 5.0,
      "date": 1709649120000,
      "amount_mismatch": 2.0,
      "raw_response": "{\"store\":{\"name\":\"Test Store\"}}",
      "photo": "fake-uuid.jpg",
    });

    expect(scan.items.length, equals(1));
    expect(scan.storeName, equals("Test Store"));
    expect(scan.storeAddress, equals("Musterstraße 1, 12345 Musterstadt"));
    expect(scan.amount, equals(5.0));
    expect(
      scan.date,
      equals(DateTime.fromMillisecondsSinceEpoch(1709649120000, isUtc: true)),
    );
    expect(scan.amountMismatch, equals(2.0));
    expect(scan.rawResponse, contains("Test Store"));
    expect(scan.photo, equals("fake-uuid.jpg"));
  });

  test("ReceiptScan should tolerate missing optional fields", () {
    final scan = ReceiptScan.fromJson({
      "items": [],
      "store_name": null,
      "amount": null,
    });

    expect(scan.items, isEmpty);
    expect(scan.storeAddress, isNull);
    expect(scan.date, isNull);
    expect(scan.amountMismatch, isNull);
    expect(scan.rawResponse, isNull);
    expect(scan.photo, isNull);
  });
}
