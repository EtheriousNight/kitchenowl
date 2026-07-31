import 'package:flutter/material.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/recipe.dart';
import 'package:kitchenowl/services/api/api_service.dart';

/// Shows the photos a recipe was scanned from (if any), so the user can
/// double check the original source and remove photos that are no longer
/// needed. These are separate from the recipe's title photo.
class RecipeSourceImagesPage extends StatefulWidget {
  final Recipe recipe;

  const RecipeSourceImagesPage({
    super.key,
    required this.recipe,
  });

  @override
  State<RecipeSourceImagesPage> createState() =>
      _RecipeSourceImagesPageState();
}

class _RecipeSourceImagesPageState extends State<RecipeSourceImagesPage> {
  late List<String> sourceImages = List.of(widget.recipe.sourceImages);
  bool loading = false;

  Future<void> _delete(String filename) async {
    setState(() => loading = true);
    final updated = widget.recipe.copyWith(
      sourceImages: sourceImages.where((e) => e != filename).toList(),
    );
    final success = await ApiService.getInstance().updateRecipe(updated);
    if (!mounted) return;
    setState(() {
      loading = false;
      if (success) sourceImages.remove(filename);
    });
  }

  void _openFullscreen(String filename) {
    showDialog(
      context: context,
      builder: (context) => Dialog(
        insetPadding: const EdgeInsets.all(16),
        child: InteractiveViewer(
          child: Image(image: getImageProvider(context, filename)),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(AppLocalizations.of(context)!.recipeSourceImages),
      ),
      body: sourceImages.isEmpty
          ? Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Text(
                  AppLocalizations.of(context)!.recipeSourceImagesEmpty,
                  textAlign: TextAlign.center,
                ),
              ),
            )
          : GridView.builder(
              padding: const EdgeInsets.all(8),
              gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
                crossAxisCount: 3,
                crossAxisSpacing: 8,
                mainAxisSpacing: 8,
              ),
              itemCount: sourceImages.length,
              itemBuilder: (context, index) {
                final filename = sourceImages[index];

                return GestureDetector(
                  onTap: () => _openFullscreen(filename),
                  child: Stack(
                    fit: StackFit.expand,
                    children: [
                      ClipRRect(
                        borderRadius: BorderRadius.circular(8),
                        child: Image(
                          image: getImageProvider(
                            context,
                            filename,
                            maxWidth: 512,
                          ),
                          fit: BoxFit.cover,
                        ),
                      ),
                      Positioned(
                        top: 2,
                        right: 2,
                        child: IconButton.filledTonal(
                          icon: const Icon(Icons.delete, size: 16),
                          onPressed: loading ? null : () => _delete(filename),
                        ),
                      ),
                    ],
                  ),
                );
              },
            ),
    );
  }
}
