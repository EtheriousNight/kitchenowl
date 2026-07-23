import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:image/image.dart' as img;
import 'package:flutter_doc_scanner/flutter_doc_scanner.dart';
import 'package:http/http.dart' as http;
import 'package:kitchenowl/helpers/named_bytearray.dart';

class ImageProcessingService {
  // Receipts often have small print - only downscale photos that exceed this
  // width, so OCR still gets enough pixels per character to read digits/text
  // reliably. Below this, the original resolution is kept untouched.
  static const int _maxOcrWidth = 2000;

  // Default downscale width for generic image selection (avatars, household
  // images, ...) picked via the system file picker - roughly matches what
  // image_picker already applies on mobile (maxWidth: 2048).
  static const int _maxGenericImageWidth = 2048;

  // Decodes bytes and re-encodes as JPEG, downscaling first if the image is
  // wider than maxWidth.
  static Uint8List? _resizeAndEncodeJpg(Uint8List bytes, int maxWidth) {
    final img.Image? originalImage = img.decodeImage(bytes);
    if (originalImage == null) return null;

    // `copyResize` defaults to nearest-neighbor interpolation, which
    // introduces jagged aliasing on text edges - cubic keeps small print
    // legible when a photo does need to be downscaled.
    final image = originalImage.width > maxWidth
        ? img.copyResize(
            originalImage,
            width: maxWidth,
            interpolation: img.Interpolation.cubic,
          )
        : originalImage;
    return img.encodeJpg(image);
  }

  // The doc scanner plugin only has a native implementation on Android/iOS
  // (see flutter_doc_scanner's platform sources) - callers must only offer
  // this option there and use pickImageFromFile() everywhere else.
  static bool get isCameraScanSupported =>
      !kIsWeb && (Platform.isAndroid || Platform.isIOS);

  static Future<NamedByteArray?> pickImageFromCamera() {
    return _pickImageFromDocScanner();
  }

  static Future<NamedByteArray?> pickImageFromFile() {
    return pickAndProcessFile(filename: 'receipt.jpg', maxWidth: _maxOcrWidth);
  }

  /// Picks an image via the system file picker and downscales it if it
  /// exceeds [maxWidth]. Shared by receipt scanning and generic image
  /// selection (see select_file.dart) so there's a single pick+downscale
  /// code path instead of two near-duplicate implementations.
  static Future<NamedByteArray?> pickAndProcessFile({
    String? filename,
    int maxWidth = _maxGenericImageWidth,
  }) async {
    try {
      final result = await FilePicker.platform.pickFiles(
        type: FileType.image,
        withData: true,
      );
      final file = result?.files.first;
      final bytes = file?.bytes;
      if (bytes == null) return null;

      final processed = _resizeAndEncodeJpg(bytes, maxWidth);
      if (processed == null) return null;

      return NamedByteArray(filename ?? file!.name, processed);
    } catch (e) {
      if (kDebugMode) {
        debugPrint('File picker failed or returned no result: $e');
      }
      return null;
    }
  }

  static Future<NamedByteArray?> _pickImageFromDocScanner() async {
    try {
      final scanned = await FlutterDocScanner().getScannedDocumentAsImages(page: 1);

      if (scanned == null || scanned.images.isEmpty) {
        if (kDebugMode) {
          debugPrint('No imageUri found in scanner result.');
        }
        return null;
      }
      final imageUriStr = scanned.images.first.trim();
      if (imageUriStr.isEmpty) {
        if (kDebugMode) {
          debugPrint('No imageUri found in scanner result.');
        }
        return null;
      }

      // Step 2: Try to treat as a local file path
      String? localPath;
      if (imageUriStr.startsWith('file://')) {
        localPath = imageUriStr.replaceFirst('file://', '');
      } else if (imageUriStr.startsWith('/')) {
        localPath = imageUriStr;
      }

      if (localPath != null) {
        final file = File(localPath);
        if (await file.exists()) {
          try {
            final bytes = await file.readAsBytes();
            final processed = _resizeAndEncodeJpg(bytes, _maxOcrWidth);
            if (processed == null) return null;
            return NamedByteArray('receipt.jpg', processed);
          } catch (e) {
            if (kDebugMode) {
              debugPrint('Failed to read/process local image file: $e');
            }
            return null;
          }
        } else {
          if (kDebugMode) {
            debugPrint('Local image file does not exist at path: $localPath');
          }
          // continue to try other schemes (e.g., http)
        }
      }

      // Step 3: Handle http/https URIs
      if (imageUriStr.startsWith('http://') || imageUriStr.startsWith('https://')) {
        try {
          final response = await http.get(Uri.parse(imageUriStr));
          if (response.statusCode == 200) {
            final processed = _resizeAndEncodeJpg(response.bodyBytes, _maxOcrWidth);
            if (processed == null) return null;
            return NamedByteArray('receipt.jpg', processed);
          } else {
            if (kDebugMode) {
              debugPrint('HTTP request failed with status ${response.statusCode} for $imageUriStr');
            }
            return null;
          }
        } catch (e) {
          if (kDebugMode) {
            debugPrint('Failed to fetch/process image from network: $e');
          }
          return null;
        }
      }

      // Step 4: Unsupported scheme (e.g., content://) or unknown format
      if (kDebugMode) {
        debugPrint('Unsupported or unknown imageUri scheme: $imageUriStr');
        debugPrint('If this is a content:// URI (Android), consider adding platform-specific handling to resolve content URIs to bytes.');
      }
    } catch (e) {
      if (kDebugMode) {
        debugPrint('Document scanner failed or returned no result: $e');
      }
    }
    return null;
  }
}
