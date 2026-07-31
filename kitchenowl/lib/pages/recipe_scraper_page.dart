import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_svg/svg.dart';
import 'package:kitchenowl/app.dart';
import 'package:kitchenowl/cubits/household_cubit.dart';
import 'package:kitchenowl/cubits/recipe_scraper_cubit.dart';
import 'package:kitchenowl/enums/update_enum.dart';
import 'package:kitchenowl/helpers/url_launcher.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/pages/recipe_add_update_page.dart';
import 'package:kitchenowl/styles/color_mapper.dart';
import 'package:kitchenowl/widgets/recipe_scrape_review_body.dart';

class RecipeScraperPage extends StatefulWidget {
  final String url;
  final Household household;

  const RecipeScraperPage({
    super.key,
    required this.url,
    required this.household,
  });

  @override
  _RecipeScraperPageState createState() => _RecipeScraperPageState();
}

class _RecipeScraperPageState extends State<RecipeScraperPage> {
  late RecipeScraperCubit cubit;

  @override
  void initState() {
    super.initState();
    cubit = RecipeScraperCubit(widget.household, widget.url);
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
        child: BlocBuilder<RecipeScraperCubit, RecipeScraperState>(
          bloc: cubit,
          builder: (context, state) {
            if (state is! RecipeScraperLoadedState) {
              late final Widget body;
              if (state is RecipeScraperErrorState) {
                body = Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.center,
                    children: [
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 60,
                          vertical: 25,
                        ),
                        child: ConstrainedBox(
                          constraints: BoxConstraints(maxWidth: 300),
                          child: AspectRatio(
                            aspectRatio: 1,
                            child: SvgPicture(
                              SvgAssetLoader(
                                "assets/illustrations/right_direction.svg",
                                colorMapper: KitchenOwlColorMapper(
                                  accentColor:
                                      Theme.of(context).colorScheme.primary,
                                ),
                              ),
                              fit: BoxFit.scaleDown,
                            ),
                          ),
                        ),
                      ),
                      Text(
                        AppLocalizations.of(context)!.error,
                        style: Theme.of(context).textTheme.headlineMedium,
                      ),
                      const SizedBox(height: 8),
                      if (!App.isDefaultServer)
                        ElevatedButton(
                          onPressed: () => openUrl(
                            context,
                            "https://github.com/TomBursch/kitchenowl/issues/new/choose",
                          ),
                          child:
                              Text(AppLocalizations.of(context)!.reportIssue),
                        )
                    ],
                  ),
                );
              } else if (state is RecipeScraperUnsupportedState) {
                body = Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.center,
                    children: [
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 60,
                          vertical: 25,
                        ),
                        child: ConstrainedBox(
                          constraints: BoxConstraints(maxWidth: 300),
                          child: AspectRatio(
                            aspectRatio: 1,
                            child: SvgPicture(
                              SvgAssetLoader(
                                "assets/illustrations/under_construction.svg",
                                colorMapper: KitchenOwlColorMapper(
                                  accentColor:
                                      Theme.of(context).colorScheme.primary,
                                ),
                              ),
                              fit: BoxFit.scaleDown,
                            ),
                          ),
                        ),
                      ),
                      Text(
                        AppLocalizations.of(context)!.unsupportedScrapeMessage,
                        style: Theme.of(context).textTheme.headlineMedium,
                      ),
                    ],
                  ),
                );
              } else if (state is RecipeScraperForbiddenState) {
                body = Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.center,
                    children: [
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 60,
                          vertical: 25,
                        ),
                        child: ConstrainedBox(
                          constraints: BoxConstraints(maxWidth: 300),
                          child: AspectRatio(
                            aspectRatio: 1,
                            child: SvgPicture(
                              SvgAssetLoader(
                                "assets/illustrations/right_direction.svg",
                                colorMapper: KitchenOwlColorMapper(
                                  accentColor:
                                      Theme.of(context).colorScheme.primary,
                                ),
                              ),
                              fit: BoxFit.scaleDown,
                            ),
                          ),
                        ),
                      ),
                      Text(
                        AppLocalizations.of(context)!.privateRecipeDescription,
                        style: Theme.of(context).textTheme.headlineSmall,
                        textAlign: TextAlign.center,
                      ),
                    ],
                  ),
                );
              } else {
                body = Center(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      CircularProgressIndicator(),
                      const SizedBox(height: 32),
                      Text(
                        AppLocalizations.of(context)!.analysingWebsite,
                        style: Theme.of(context).textTheme.headlineSmall,
                        textAlign: TextAlign.center,
                      ),
                      const SizedBox(height: 8),
                      FutureBuilder(
                        future: Future.delayed(const Duration(seconds: 15)),
                        builder: (context, snapshot) =>
                            snapshot.connectionState == ConnectionState.done
                                ? Text(
                                    AppLocalizations.of(context)!
                                        .longerThanExpected,
                                    textAlign: TextAlign.center,
                                  )
                                : const SizedBox(),
                      ),
                    ],
                  ),
                );
              }

              return Scaffold(
                appBar: AppBar(
                  title: Text(
                    Uri.tryParse(widget.url)?.host.isNotEmpty ?? false
                        ? Uri.tryParse(widget.url)!.host
                        : widget.url,
                    overflow: TextOverflow.fade,
                  ),
                ),
                body: body,
              );
            }

            return RecipeScrapeReviewBody(
              household: widget.household,
              title: state.recipe.name,
              items: state.items,
              aiWarning: state.aiWarning,
              onItemSelected: cubit.updateItem,
              isValid: state.isValid(),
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
          },
        ),
      ),
    );
  }
}
