import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:intl/intl.dart';
import 'package:kitchenowl/cubits/expense_add_update_cubit.dart';
import 'package:kitchenowl/helpers/currency_text_input_formatter.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/expense_item.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:reorderables/reorderables.dart';

// Values are a backend contract (see AddExpense.Item.unit in
// backend/app/controller/expense/schemas.py) - only the displayed label is
// localized, the stored code stays fixed.
const _units = ["stk", "kg", "g", "ml", "l"];
const _defaultUnit = "stk";

String _unitLabel(BuildContext context, String unit) {
  switch (unit) {
    case "kg":
      return AppLocalizations.of(context)!.expenseItemUnitKg;
    case "g":
      return AppLocalizations.of(context)!.expenseItemUnitG;
    case "ml":
      return AppLocalizations.of(context)!.expenseItemUnitMl;
    case "l":
      return AppLocalizations.of(context)!.expenseItemUnitL;
    case "stk":
    default:
      return AppLocalizations.of(context)!.expenseItemUnitPiece;
  }
}

class ExpenseItemsWidget extends StatefulWidget {
  final AddUpdateExpenseCubit cubit;
  final Household household;
  final String? locale;

  const ExpenseItemsWidget({
    super.key,
    required this.cubit,
    required this.household,
    this.locale,
  });

  @override
  State<ExpenseItemsWidget> createState() => _ExpenseItemsWidgetState();
}

class _ExpenseItemsWidgetState extends State<ExpenseItemsWidget> {
  final List<Key> _rowKeys = [];

  // The cubit owns the item list and can change it without going through this
  // widget (a scan result arriving, a form reset, ...), so the keys are grown
  // on demand instead of being kept in lockstep - otherwise the next build
  // after such a change indexes past the end of the list.
  Key _keyFor(int index) {
    while (_rowKeys.length <= index) {
      _rowKeys.add(UniqueKey());
    }
    return _rowKeys[index];
  }

  void _addItem() {
    widget.cubit.addItem(const ExpenseItem(
      name: "",
      quantity: 1,
      unit: _defaultUnit,
      unitPrice: 0,
      totalPrice: 0,
    ));
  }

  void _removeItemAt(int index) {
    if (index < _rowKeys.length) {
      setState(() => _rowKeys.removeAt(index));
    }
    widget.cubit.removeItemAt(index);
  }

  void _reorderItem(int oldIndex, int newIndex) {
    if (oldIndex < _rowKeys.length && newIndex < _rowKeys.length) {
      setState(() => _rowKeys.insert(newIndex, _rowKeys.removeAt(oldIndex)));
    }
    widget.cubit.reorderItemAt(oldIndex, newIndex);
  }

  @override
  Widget build(BuildContext context) {
    return BlocBuilder<AddUpdateExpenseCubit, AddUpdateExpenseState>(
      bloc: widget.cubit,
      buildWhen: (previous, current) =>
          previous.items != current.items || previous.amount != current.amount,
      builder: (context, state) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            AppLocalizations.of(context)!.expenseItems,
            style: Theme.of(context).textTheme.bodySmall,
          ),
          if (state.items.isNotEmpty) ...[
            Text(
              AppLocalizations.of(context)!.expenseItemSplitTitle,
              style: Theme.of(context).textTheme.titleSmall,
            ),
            for (final entry in widget.cubit.previewItemSplit().entries)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        widget.household.member
                                ?.firstWhere((m) => m.id == entry.key)
                                .name ??
                            AppLocalizations.of(context)!.other,
                      ),
                    ),
                    Text(
                      NumberFormat.simpleCurrency(locale: widget.locale)
                          .format(entry.value),
                    ),
                  ],
                ),
              ),
            const Divider(),
          ],
          ReorderableColumn(
            needsLongPressDraggable: true,
            onReorder: _reorderItem,
            children: [
              for (int i = 0; i < state.items.length; i++)
                _ExpenseItemRow(
                  key: _keyFor(i),
                  item: state.items[i],
                  household: widget.household,
                  locale: widget.locale,
                  onChanged: (item) => widget.cubit.updateItemAt(i, item),
                  onRemoved: () => _removeItemAt(i),
                ),
            ],
          ),
          TextButton.icon(
            onPressed: _addItem,
            icon: const Icon(Icons.add),
            label: Text(AppLocalizations.of(context)!.expenseItemAdd),
          ),
        ],
      ),
    );
  }
}

class _ExpenseItemRow extends StatefulWidget {
  final ExpenseItem item;
  final Household household;
  final String? locale;
  final void Function(ExpenseItem item) onChanged;
  final VoidCallback onRemoved;

  const _ExpenseItemRow({
    super.key,
    required this.item,
    required this.household,
    this.locale,
    required this.onChanged,
    required this.onRemoved,
  });

  @override
  State<_ExpenseItemRow> createState() => _ExpenseItemRowState();
}

// "2" instead of "2.0" for the common whole-number case. Deliberately not
// localized: the field is parsed back with double.tryParse, which only accepts
// a decimal point.
String _formatQuantity(double quantity) =>
    quantity == quantity.roundToDouble() && quantity.abs() < 1e15
        ? quantity.toStringAsFixed(0)
        : quantity.toString();

class _ExpenseItemRowState extends State<_ExpenseItemRow> {
  late final TextEditingController nameController;
  late final TextEditingController quantityController;
  late final TextEditingController unitPriceController;

  @override
  void initState() {
    super.initState();
    nameController = TextEditingController(text: widget.item.name);
    quantityController =
        TextEditingController(text: _formatQuantity(widget.item.quantity));
    unitPriceController = TextEditingController(
      text: widget.item.unitPrice.toStringAsFixed(2),
    );
  }

  @override
  void dispose() {
    nameController.dispose();
    quantityController.dispose();
    unitPriceController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final hasWarning = widget.item.warning != null;
    // Flagged items are uncertain OCR reads, not confirmed errors - amber
    // keeps that distinction visible instead of the harsher error red.
    const warningColor = Colors.amber;
    return Card(
      margin: const EdgeInsets.symmetric(vertical: 4),
      color: hasWarning ? warningColor.withValues(alpha: 0.15) : null,
      shape: hasWarning
          ? const RoundedRectangleBorder(
              side: BorderSide(color: warningColor, width: 1.5),
              borderRadius: BorderRadius.all(Radius.circular(12)),
            )
          : null,
      child: Padding(
        padding: const EdgeInsets.all(8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Icon(Icons.drag_handle),
                const SizedBox(width: 4),
                Expanded(
                  child: TextField(
                    controller: nameController,
                    textCapitalization: TextCapitalization.sentences,
                    decoration: InputDecoration(
                      labelText: AppLocalizations.of(context)!.name,
                    ),
                    onChanged: (v) => widget.onChanged(
                      widget.item.copyWith(name: v),
                    ),
                  ),
                ),
                IconButton(
                  icon: const Icon(Icons.delete_outline),
                  onPressed: widget.onRemoved,
                ),
              ],
            ),
            if (widget.item.warning != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Container(
                  width: double.infinity,
                  padding:
                      const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
                  decoration: BoxDecoration(
                    color: warningColor.withValues(alpha: 0.25),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(
                        Icons.warning_amber_rounded,
                        size: 18,
                        color: Colors.amber,
                      ),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Text(
                          widget.item.warning!,
                          style:
                              Theme.of(context).textTheme.bodyMedium?.copyWith(
                                    color: Colors.amber.shade900,
                                    fontWeight: FontWeight.bold,
                                  ),
                        ),
                      ),
                      TextButton.icon(
                        onPressed: () => widget.onChanged(
                          widget.item.copyWith(warning: const Nullable(null)),
                        ),
                        icon: const Icon(Icons.check, size: 18),
                        label: Text(
                          AppLocalizations.of(context)!
                              .expenseItemWarningDismiss,
                        ),
                        style: TextButton.styleFrom(
                          foregroundColor: Colors.amber.shade900,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: quantityController,
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(
                      labelText:
                          AppLocalizations.of(context)!.expenseItemQuantity,
                    ),
                    onChanged: (v) {
                      final quantity = double.tryParse(v) ?? 0;
                      widget.onChanged(widget.item.copyWith(
                        quantity: quantity,
                        totalPrice: quantity * widget.item.unitPrice,
                      ));
                    },
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: DropdownButtonFormField<String?>(
                    initialValue: widget.item.unit,
                    isExpanded: true,
                    decoration: InputDecoration(
                      labelText: AppLocalizations.of(context)!.expenseItemUnit,
                    ),
                    items: [
                      for (final unit in _units)
                        DropdownMenuItem(
                          value: unit,
                          child: Text(_unitLabel(context, unit)),
                        ),
                    ],
                    onChanged: (v) => widget.onChanged(
                      widget.item.copyWith(unit: Nullable(v)),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: unitPriceController,
                    keyboardType: TextInputType.number,
                    inputFormatters: [CurrencyTextInputFormater()],
                    decoration: InputDecoration(
                      labelText:
                          AppLocalizations.of(context)!.expenseItemUnitPrice,
                    ),
                    onChanged: (v) {
                      final unitPrice = double.tryParse(v) ?? 0;
                      widget.onChanged(widget.item.copyWith(
                        unitPrice: unitPrice,
                        totalPrice: widget.item.quantity * unitPrice,
                      ));
                    },
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: InputDecorator(
                    decoration: InputDecoration(
                      labelText: AppLocalizations.of(context)!.expenseItemPrice,
                    ),
                    child: Text(
                      NumberFormat.simpleCurrency(locale: widget.locale)
                          .format(widget.item.totalPrice),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            DropdownButtonFormField<int?>(
              initialValue: widget.item.assignedToId,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: AppLocalizations.of(context)!.expenseItemAssignedTo,
              ),
              items: [
                DropdownMenuItem(
                  value: null,
                  child: Text(AppLocalizations.of(context)!.expenseItemShared),
                ),
                for (final member in widget.household.member ?? const [])
                  DropdownMenuItem(value: member.id, child: Text(member.name)),
              ],
              onChanged: (v) => widget.onChanged(
                widget.item.copyWith(assignedToId: Nullable(v)),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
