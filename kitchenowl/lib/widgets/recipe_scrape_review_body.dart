import 'package:flutter/material.dart';
import 'package:kitchenowl/helpers/ai_error.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/models/item.dart';
import 'package:kitchenowl/widgets/string_item_match.dart';

/// Shared review UI for a not-yet-saved draft recipe (from a URL scrape or a
/// cookbook photo scan): lets the user confirm/change the item matched to
/// each detected ingredient before continuing to [AddUpdateRecipePage].
class RecipeScrapeReviewBody extends StatelessWidget {
  final Household household;
  final String title;
  final Map<String, RecipeItem?> items;
  final void Function(String key, RecipeItem? item) onItemSelected;
  final bool isValid;
  final VoidCallback onNext;

  /// Reason the AI could not refine this recipe, shown as a banner - the
  /// result is still usable, just not refined.
  final String? aiWarning;

  const RecipeScrapeReviewBody({
    super.key,
    required this.household,
    required this.title,
    required this.items,
    required this.onItemSelected,
    required this.isValid,
    required this.onNext,
    this.aiWarning,
  });

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(title),
      ),
      body: Align(
        alignment: Alignment.topCenter,
        child: ConstrainedBox(
          constraints: const BoxConstraints.expand(width: 1600),
          child: CustomScrollView(
            slivers: [
              if (aiWarning != null)
                SliverToBoxAdapter(
                  child: Card(
                    margin: const EdgeInsets.all(16),
                    child: ListTile(
                      leading: const Icon(Icons.warning_amber_rounded),
                      title:
                          Text(AppLocalizations.of(context)!.aiWarningNotRefined),
                      subtitle: Text(aiErrorMessage(context, aiWarning)),
                    ),
                  ),
                ),
              SliverPadding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                sliver: SliverToBoxAdapter(
                  child: Wrap(
                    children: items.entries.map(
                      (entry) {
                        return StringItemMatch(
                          household: household,
                          string: entry.key,
                          item: entry.value,
                          itemSelected: (item) => onItemSelected(entry.key, item),
                        );
                      },
                    ).toList(),
                  ),
                ),
              ),
              SliverPadding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 8,
                ),
                sliver: SliverToBoxAdapter(
                  child: ElevatedButton(
                    onPressed: isValid ? onNext : null,
                    child: Text(
                      AppLocalizations.of(context)!.next,
                    ),
                  ),
                ),
              ),
              SliverToBoxAdapter(
                child: SizedBox(
                  height: MediaQuery.paddingOf(context).bottom,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
