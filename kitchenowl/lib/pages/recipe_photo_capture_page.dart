import 'package:flutter/material.dart';
import 'package:kitchenowl/enums/update_enum.dart';
import 'package:kitchenowl/helpers/named_bytearray.dart';
import 'package:kitchenowl/kitchenowl.dart';
import 'package:kitchenowl/models/household.dart';
import 'package:kitchenowl/pages/recipe_photo_scan_page.dart';

/// Lets the user take/select one or more photos of a (possibly multi-page)
/// cookbook recipe before sending them off to be scanned.
class RecipePhotoCapturePage extends StatefulWidget {
  final Household household;

  const RecipePhotoCapturePage({
    super.key,
    required this.household,
  });

  @override
  State<RecipePhotoCapturePage> createState() =>
      _RecipePhotoCapturePageState();
}

class _RecipePhotoCapturePageState extends State<RecipePhotoCapturePage> {
  final List<NamedByteArray> photos = [];

  Future<void> _addFromCamera() async {
    final photo = await selectFileFromCamera();
    if (photo == null || !mounted) return;
    setState(() => photos.add(photo));
  }

  Future<void> _addFromGallery() async {
    final selected = await selectMultipleFilesFromGallery();
    if (selected.isEmpty || !mounted) return;
    setState(() => photos.addAll(selected));
  }

  Future<void> _startScan() async {
    final res = await Navigator.of(context).push<UpdateEnum>(
      MaterialPageRoute(
        builder: (context) => RecipePhotoScanPage(
          household: widget.household,
          photos: photos,
        ),
      ),
    );
    if (!mounted) return;
    if (res == UpdateEnum.updated) {
      Navigator.of(context).pop(UpdateEnum.updated);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(AppLocalizations.of(context)!.recipeScanPhotos),
        actions: [
          if (photos.isNotEmpty)
            TextButton(
              onPressed: _startScan,
              child: Text(AppLocalizations.of(context)!.next),
            ),
        ],
      ),
      body: photos.isEmpty
          ? Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Text(
                  AppLocalizations.of(context)!.recipeScanPhotosHint,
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
              itemCount: photos.length,
              itemBuilder: (context, index) => Stack(
                fit: StackFit.expand,
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(8),
                    child: Image.memory(photos[index].bytes, fit: BoxFit.cover),
                  ),
                  Positioned(
                    top: 2,
                    right: 2,
                    child: IconButton.filledTonal(
                      icon: const Icon(Icons.close, size: 16),
                      onPressed: () => setState(() => photos.removeAt(index)),
                    ),
                  ),
                ],
              ),
            ),
      floatingActionButton: ExpandableFab(
        distance: 70,
        openIcon: const Icon(Icons.add_a_photo),
        children: [
          Tooltip(
            message: AppLocalizations.of(context)!.camera,
            child: FloatingActionButton(
              heroTag: null,
              onPressed: _addFromCamera,
              child: const Icon(Icons.camera_alt),
            ),
          ),
          Tooltip(
            message: AppLocalizations.of(context)!.gallery,
            child: FloatingActionButton(
              heroTag: null,
              onPressed: _addFromGallery,
              child: const Icon(Icons.photo_library),
            ),
          ),
        ],
      ),
    );
  }
}
