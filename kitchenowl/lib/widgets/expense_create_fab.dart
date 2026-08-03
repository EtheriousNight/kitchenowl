import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:kitchenowl/app.dart';
import 'package:kitchenowl/cubits/auth_cubit.dart';
import 'package:kitchenowl/cubits/expense_list_cubit.dart';
import 'package:kitchenowl/cubits/household_cubit.dart';
import 'package:kitchenowl/enums/update_enum.dart';
import 'package:kitchenowl/helpers/named_bytearray.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/expense.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/models/receipt_scan.dart';
import 'package:kitchenowl/pages/expense_add_update_page.dart';
import 'package:kitchenowl/services/api/api_service.dart';
import 'package:kitchenowl/services/image_processing_service.dart';

class ExpenseCreateFab extends StatefulWidget {
  const ExpenseCreateFab({super.key});

  @override
  State<ExpenseCreateFab> createState() => _ExpenseCreateFabState();
}

class _ExpenseCreateFabState extends State<ExpenseCreateFab> {
  // Guards against a second tap opening a second camera/file picker while the
  // first one is still on screen (the loading dialog only covers the network
  // request that follows, not the picker itself).
  bool _isScanning = false;

  Future<void> _scanReceiptFromCamera(BuildContext context) =>
      _scanReceipt(context, ImageProcessingService.pickImageFromCamera);

  Future<void> _scanReceiptFromFile(BuildContext context) =>
      _scanReceipt(context, ImageProcessingService.pickImageFromFile);

  Future<void> _scanReceipt(
    BuildContext context,
    Future<NamedByteArray?> Function({VoidCallback? onImagePicked}) pickImage,
  ) async {
    if (_isScanning) return;

    if (App.isOffline || App.isForcedOffline) {
      showSnackbar(
        context: context,
        content: Text(AppLocalizations.of(context)!.offlineMessage),
      );
      return;
    }

    setState(() => _isScanning = true);
    try {
      await _runScan(context, pickImage);
    } finally {
      if (mounted) setState(() => _isScanning = false);
    }
  }

  Future<void> _runScan(
    BuildContext context,
    Future<NamedByteArray?> Function({VoidCallback? onImagePicked}) pickImage,
  ) async {
    final household = BlocProvider.of<HouseholdCubit>(context).state.household;

    // Shared across the processing and scanning phases so the same dialog
    // can update its message in place instead of closing and reopening.
    final statusText = ValueNotifier<String>(
      AppLocalizations.of(context)!.expenseItemScanProcessingImage,
    );
    bool dialogShown = false;

    // Closing has to happen on every exit path - the dialog is not
    // dismissible, so an exception escaping the scan would lock the app.
    void closeDialog() {
      if (!dialogShown) return;
      dialogShown = false;
      if (context.mounted) {
        Navigator.of(context, rootNavigator: true).pop();
      }
    }

    try {
      final NamedByteArray? file = await pickImage(
        onImagePicked: () {
          if (!context.mounted) return;
          dialogShown = true;
          showDialog(
            context: context,
            barrierDismissible: false,
            builder: (context) => Center(
              child: Card(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const CircularProgressIndicator(),
                      const SizedBox(height: 16),
                      ValueListenableBuilder<String>(
                        valueListenable: statusText,
                        builder: (context, value, _) => Text(value),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          );
        },
      );

      if (file == null) {
        // Only a failed pick opened the dialog - a plain cancel never did and
        // shouldn't be reported as an error.
        final failed = dialogShown;
        closeDialog();
        if (failed && context.mounted) {
          showSnackbar(
            context: context,
            content: Text(AppLocalizations.of(context)!.expenseItemScanFailed),
          );
        }
        return;
      }

      if (!context.mounted) return;
      statusText.value =
          AppLocalizations.of(context)!.expenseItemScanInProgress;

      final (scan, statusCode) =
          await ApiService.getInstance().scanReceipt(household, file);
      closeDialog();
      if (!context.mounted) return;

      await _openScannedExpense(context, household, scan, statusCode);
    } finally {
      closeDialog();
      statusText.dispose();
    }
  }

  Future<void> _openScannedExpense(
    BuildContext context,
    Household household,
    ReceiptScan? scan,
    int statusCode,
  ) async {
    if (scan == null) {
      final String message;
      switch (statusCode) {
        case 503:
          message = AppLocalizations.of(context)!.expenseItemScanNotConfigured;
        case 502:
          message = AppLocalizations.of(context)!.expenseItemScanUnavailable;
        default:
          message = AppLocalizations.of(context)!.expenseItemScanFailed;
      }
      showSnackbar(context: context, content: Text(message));
      return;
    }

    final user = BlocProvider.of<AuthCubit>(context).getUser();
    final data = await Navigator.of(context).push<UpdateEnum>(
      MaterialPageRoute(
        builder: (context) => AddUpdateExpensePage(
          household: household,
          expense: Expense(
            name: scan.storeName ?? '',
            amount:
                scan.amount ?? scan.items.fold(0, (p, i) => p + i.totalPrice),
            date: scan.date,
            storeAddress: scan.storeAddress,
            // Already persisted by the scan endpoint - reuse it instead of
            // re-uploading the same bytes again. The backend renders PDF
            // receipts down to a JPEG before persisting, so this is always a
            // displayable image regardless of the original upload format.
            image: scan.photo,
            paidById: user?.id ?? household.member![0].id,
            paidFor: household.member!
                .map((e) => PaidForModel(userId: e.id, factor: 1))
                .toList(),
            items: scan.items,
          ),
          scanRawResponse: scan.rawResponse,
        ),
      ),
    );
    if (!context.mounted) return;
    if (data == UpdateEnum.updated) {
      BlocProvider.of<ExpenseListCubit>(context).refresh();
      BlocProvider.of<HouseholdCubit>(context).refresh();
    }
  }

  @override
  Widget build(BuildContext context) {
    return ExpandableFab(
      distance: 70,
      openIcon: const Icon(Icons.add),
      children: [
        if (ImageProcessingService.isCameraScanSupported)
          Tooltip(
            message: AppLocalizations.of(context)!.expenseItemScan,
            child: FloatingActionButton(
              heroTag: null,
              onPressed:
                  _isScanning ? null : () => _scanReceiptFromCamera(context),
              child: const Icon(Icons.camera_alt),
            ),
          ),
        Tooltip(
          message: AppLocalizations.of(context)!.expenseItemScanUpload,
          child: FloatingActionButton(
            heroTag: null,
            onPressed: _isScanning ? null : () => _scanReceiptFromFile(context),
            child: const Icon(Icons.upload_file),
          ),
        ),
        KitchenOwlFab(
          openBuilder: (BuildContext ctx, VoidCallback _) {
            return AddUpdateExpensePage(
              household:
                  BlocProvider.of<HouseholdCubit>(context).state.household,
              suggestedNames: Map.fromEntries(
                BlocProvider.of<ExpenseListCubit>(context)
                    .state
                    .expenses
                    .map((e) => MapEntry(e.name.trim(), e))
                    .take(25)
                    .toList()
                    .reversed,
              ),
            );
          },
          onClosed: (data) {
            if (data == UpdateEnum.updated) {
              BlocProvider.of<ExpenseListCubit>(context).refresh();
              BlocProvider.of<HouseholdCubit>(context).refresh();
            }
          },
        )
      ],
    );
  }
}
