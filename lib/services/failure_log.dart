import 'package:flutter/foundation.dart';

/// Records why something failed for a developer. Released builds stay silent,
/// because the device log can be read by other tools and the details may name
/// an account or a document.
void logFailure(String action, Object error, [StackTrace? stackTrace]) {
  if (!kDebugMode) return;
  debugPrint('$action: $error');
  if (stackTrace != null) debugPrintStack(stackTrace: stackTrace);
}
