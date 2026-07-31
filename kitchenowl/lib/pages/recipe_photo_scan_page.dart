import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:kitchenowl/cubits/household_cubit.dart';
import 'package:kitchenowl/cubits/recipe_photo_scan_cubit.dart';
import 'package:kitchenowl/enums/update_enum.dart';
import 'package:kitchenowl/helpers/named_bytearray.dart';
import 'package:kitchenowl/helpers/ai_error.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/pages/recipe_add_update_page.dart';
import 'package:kitchenowl/widgets/recipe_scrape_review_body.dart';

class RecipePhotoScanPage extends StatefulWidget {
  final Household household;
  final List<NamedByteArray> photos;

  const RecipePhotoScanPage({
    super.key,
    required this.household,
    required this.photos,
  });

  @override
  State<RecipePhotoScanPage> createState() => _RecipePhotoScanPageState();
}

class _RecipePhotoScanPageState extends State<RecipePhotoScanPage> {
  late RecipePhotoScanCubit cubit;

  @override
  void initState() {
    super.initState();
    cubit = RecipePhotoScanCubit(widget.household, widget.photos);
  }

  @override
  void dispose() {
    cubit.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return BlocProvider(
      create: (context) => HouseholdCubit(widget.household),
      child: BlocProvider.value(
        value: cubit,
        child: BlocBuilder<RecipePhotoScanCubit, RecipePhotoScanState>(
          bloc: cubit,
          builder: (context, state) {
            if (state is RecipePhotoScanLoadedState) {
              return RecipeScrapeReviewBody(
                household: widget.household,
                title: state.recipe.name,
                items: state.items,
                onItemSelected: cubit.updateItem,
                isValid: true,
                onNext: () async {
                  if (!cubit.hasValidRecipe()) return;
                  final res = await Navigator.of(context).push<UpdateEnum>(
                    MaterialPageRoute(
                      builder: (context) => AddUpdateRecipePage(
                        household: widget.household,
                        recipe: cubit.getRecipe()!,
                        canSaveWithoutChanges: true,
                      ),
                    ),
                  );
                  if (res == UpdateEnum.updated && context.mounted) {
                    Navigator.of(context).pop(UpdateEnum.updated);
                  }
                },
              );
            }

            if (state is RecipePhotoScanUnavailableState ||
                state is RecipePhotoScanUnreadableState ||
                state is RecipePhotoScanErrorState) {
              final message = state is RecipePhotoScanUnavailableState
                  ? state.reason != null
                      ? aiErrorMessage(context, state.reason)
                      : AppLocalizations.of(context)!.recipeScanPhotosUnavailable
                  : state is RecipePhotoScanUnreadableState
                      ? AppLocalizations.of(context)!.recipeScanPhotosUnreadable
                      : AppLocalizations.of(context)!.error;

              return Scaffold(
                appBar: AppBar(
                  title: Text(AppLocalizations.of(context)!.recipeScanPhotos),
                ),
                body: Center(
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 32,
                      vertical: 16,
                    ),
                    child: Text(message, textAlign: TextAlign.center),
                  ),
                ),
              );
            }

            return Scaffold(
              appBar: AppBar(
                title: Text(AppLocalizations.of(context)!.recipeScanPhotos),
              ),
              body: Center(
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    const CircularProgressIndicator(),
                    const SizedBox(height: 32),
                    Text(
                      AppLocalizations.of(context)!.recipeScanPhotosInProgress,
                      style: Theme.of(context).textTheme.headlineSmall,
                      textAlign: TextAlign.center,
                    ),
                  ],
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}
