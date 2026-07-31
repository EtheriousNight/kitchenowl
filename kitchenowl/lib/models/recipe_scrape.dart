import 'package:equatable/equatable.dart';
import 'package:kitchenowl/models/item.dart';
import 'package:kitchenowl/models/recipe.dart';

class RecipeScrape extends Equatable {
  final Recipe recipe;
  final Map<String, RecipeItem?> items;

  /// Set when the server could reach the recipe but not the AI that refines
  /// it, so the result is usable but unrefined.
  final String? aiWarning;

  const RecipeScrape({
    required this.recipe,
    required this.items,
    this.aiWarning,
  });

  factory RecipeScrape.fromJson(Map<String, dynamic> map) => RecipeScrape(
        recipe: Recipe.fromJson(map['recipe']),
        items: (map['items'] as Map<String, dynamic>).map<String, RecipeItem?>(
          (key, value) =>
              MapEntry(key, value != null ? RecipeItem.fromJson(value) : null),
        ),
        aiWarning: map['ai_warning'],
      );

  @override
  List<Object?> get props => [recipe, items, aiWarning];
}
