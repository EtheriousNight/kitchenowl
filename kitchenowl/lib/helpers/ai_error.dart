import 'package:flutter/widgets.dart';
import 'package:kitchenowl/kitchenowl.dart';

/// Maps the `reason` an AI endpoint reports for a provider-side failure onto a
/// message that tells the user whether waiting or the server admin helps.
String aiErrorMessage(BuildContext context, String? reason) {
  final l10n = AppLocalizations.of(context)!;
  switch (reason) {
    case 'auth':
      return l10n.aiErrorAuth;
    case 'credits':
      return l10n.aiErrorCredits;
    case 'rate_limit':
      return l10n.aiErrorRateLimit;
    case 'unavailable':
      return l10n.aiErrorUnavailable;
    default:
      return l10n.aiErrorUnknown;
  }
}
