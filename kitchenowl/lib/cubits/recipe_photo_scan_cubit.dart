import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:fraction/fraction.dart';
import 'package:kitchenowl/helpers/named_bytearray.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/models/item.dart';
import 'package:kitchenowl/models/recipe.dart';
import 'package:kitchenowl/models/recipe_scrape.dart';
import 'package:kitchenowl/services/api/api_service.dart';

class RecipePhotoScanCubit extends Cubit<RecipePhotoScanState> {
  final Household household;
  final List<NamedByteArray> photos;

  RecipePhotoScanCubit(this.household, this.photos)
      : super(RecipePhotoScanLoadingState()) {
    scan();
  }

  Future<void> scan() async {
    final res =
        await ApiService.getInstance().scanRecipePhotos(household, photos);

    if (res.$1 != null) {
      emit(RecipePhotoScanLoadedState.fromScrape(res.$1!));
    } else if (res.$2 == 503) {
      emit(RecipePhotoScanUnavailableState(res.$3));
    } else if (res.$2 == 422) {
      emit(RecipePhotoScanUnreadableState());
    } else {
      emit(RecipePhotoScanErrorState());
    }
  }

  void updateItem(String key, RecipeItem? item) {
    final currentState = state;
    if (currentState is RecipePhotoScanLoadedState) {
      final map = Map.of(currentState.items);
      map[key] = item;
      emit(currentState.copyWith(items: map));
    }
  }

  bool hasValidRecipe() => state is RecipePhotoScanLoadedState;

  Recipe? getRecipe() {
    if (!hasValidRecipe()) return null;
    final items = (state as RecipePhotoScanLoadedState)
        .items
        .values
        .where((e) => e != null)
        .cast<RecipeItem>()
        .fold<List<RecipeItem>>(
      [],
      (l, e) => l.map((o) => o.name).contains(e.name) ? l : l + [e],
    ).toList();

    return (state as RecipePhotoScanLoadedState).recipe.copyWith(items: items);
  }
}

abstract class RecipePhotoScanState extends Equatable {
  const RecipePhotoScanState();

  @override
  List<Object?> get props => [];
}

class RecipePhotoScanLoadingState extends RecipePhotoScanState {}

class RecipePhotoScanErrorState extends RecipePhotoScanState {}

class RecipePhotoScanUnavailableState extends RecipePhotoScanState {
  /// Why the AI is unavailable, or null if it isn't configured at all.
  final String? reason;

  const RecipePhotoScanUnavailableState([this.reason]);

  @override
  List<Object?> get props => [reason];
}

class RecipePhotoScanUnreadableState extends RecipePhotoScanState {}

class RecipePhotoScanLoadedState extends RecipePhotoScanState {
  final Recipe recipe;
  final Map<String, RecipeItem?> items;

  const RecipePhotoScanLoadedState({
    required this.recipe,
    required this.items,
  });

  RecipePhotoScanLoadedState.fromScrape(RecipeScrape scrape)
      : recipe = scrape.recipe,
        items = scrape.items.map(
          (key, value) => MapEntry(
            key,
            value?.withFactor(
              1.toFraction(),
              addDescriptionWhenEmpty: false,
            ),
          ),
        );

  RecipePhotoScanLoadedState copyWith({
    Recipe? recipe,
    Map<String, RecipeItem?>? items,
  }) =>
      RecipePhotoScanLoadedState(
        recipe: recipe ?? this.recipe,
        items: items ?? this.items,
      );

  @override
  List<Object?> get props => [recipe, items];
}
