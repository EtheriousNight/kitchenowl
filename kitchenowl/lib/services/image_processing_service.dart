import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:image/image.dart' as img;
import 'package:flutter_doc_scanner/flutter_doc_scanner.dart';
import 'package:kitchenowl/helpers/named_bytearray.dart';
import 'package:kitchenowl/services/api/api_service.dart';

class ImageProcessingService {
  // Receipts often have small print - only downscale photos that exceed this
  // width, so OCR still gets enough pixels per character to read digits/text
  // reliably. Below this, the original resolution is kept untouched.
  static const int _maxOcrWidth = 2000;

  // Receipts can also be uploaded as native PDFs (e.g. e-mailed invoices) -
  // the OCR provider reads those directly, so they bypass the raster
  // resize/JPEG re-encode pipeline entirely.
  //
  // Only used when the server doesn't advertise its own list (older backends,
  // see _receiptFileExtensions).
  static const List<String> _fallbackReceiptFileExtensions = [
    'jpg',
    'jpeg',
    'png',
    'gif',
    'webp',
    'pdf',
  ];

  // The authoritative list lives in the backend (RECEIPT_FILE_EXTENSIONS in
  // receipt_scan_controller.py) and is served via the health endpoint, so
  // offering a format the server rejects can't drift in silently.
  static List<String> get _receiptFileExtensions {
    final advertised =
        ApiService.getInstance().serverInfoMap?['receipt_file_extensions'];
    if (advertised is! List || advertised.isEmpty) {
      return _fallbackReceiptFileExtensions;
    }
    return advertised.map((e) => e.toString()).toList();
  }

  static bool _isPdf(Uint8List bytes) =>
      bytes.length >= 5 && String.fromCharCodes(bytes.sublist(0, 5)) == '%PDF-';

  // Decodes bytes and re-encodes as JPEG, downscaling first if the image is
  // wider than maxWidth. Runs on a background isolate via compute(): decoding
  // and re-encoding a multi-megapixel photo blocks the UI thread for seconds,
  // which would keep the caller's progress dialog from ever painting.
  static Uint8List? _resizeAndEncodeJpg(
    ({Uint8List bytes, int maxWidth}) args,
  ) {
    final (:bytes, :maxWidth) = args;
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

  /// Picks a receipt photo via the platform document scanner and processes
  /// it for OCR. [onImagePicked] fires as soon as raw image bytes are
  /// available, before the (potentially slow) resize/JPEG-encode step runs,
  /// so callers can show a "processing" indicator that covers the whole
  /// remaining pipeline instead of only appearing once it's already done.
  static Future<NamedByteArray?> pickImageFromCamera({
    VoidCallback? onImagePicked,
  }) async {
    final bytes = await _pickRawBytesFromDocScanner();
    if (bytes == null) return null;
    onImagePicked?.call();
    return _processImage(bytes, 'receipt.jpg', _maxOcrWidth);
  }

  static Future<NamedByteArray?> pickImageFromFile({
    VoidCallback? onImagePicked,
  }) async {
    final raw = await _pickRawFile(
      type: FileType.custom,
      allowedExtensions: _receiptFileExtensions,
    );
    if (raw == null) return null;
    onImagePicked?.call();
    if (_isPdf(raw.bytes)) {
      return NamedByteArray('receipt.pdf', raw.bytes);
    }
    return _processImage(raw.bytes, 'receipt.jpg', _maxOcrWidth);
  }

  static Future<NamedByteArray?> _processImage(
    Uint8List bytes,
    String filename,
    int maxWidth,
  ) async {
    final processed = await compute(
      _resizeAndEncodeJpg,
      (bytes: bytes, maxWidth: maxWidth),
    );
    if (processed == null) return null;
    return NamedByteArray(filename, processed);
  }

  static Future<({Uint8List bytes, String name})?> _pickRawFile({
    FileType type = FileType.image,
    List<String>? allowedExtensions,
  }) async {
    try {
      final result = await FilePicker.platform.pickFiles(
        type: type,
        allowedExtensions: allowedExtensions,
        withData: true,
      );
      final file = result?.files.first;
      final bytes = file?.bytes;
      if (bytes == null || file == null) return null;

      return (bytes: bytes, name: file.name);
    } catch (e) {
      if (kDebugMode) {
        debugPrint('File picker failed or returned no result: $e');
      }
      return null;
    }
  }

  static Future<Uint8List?> _pickRawBytesFromDocScanner() async {
    try {
      final scanned =
          await FlutterDocScanner().getScannedDocumentAsImages(page: 1);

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
            return await file.readAsBytes();
          } catch (e) {
            if (kDebugMode) {
              debugPrint('Failed to read local image file: $e');
            }
            return null;
          }
        }
        if (kDebugMode) {
          debugPrint('Local image file does not exist at path: $localPath');
        }
        return null;
      }

      // Unsupported scheme (e.g., content://) or unknown format
      if (kDebugMode) {
        debugPrint('Unsupported or unknown imageUri scheme: $imageUriStr');
        debugPrint(
            'If this is a content:// URI (Android), consider adding platform-specific handling to resolve content URIs to bytes.');
      }
    } catch (e) {
      if (kDebugMode) {
        debugPrint('Document scanner failed or returned no result: $e');
      }
    }
    return null;
  }
}
