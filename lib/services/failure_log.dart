// Records technical failure details in debug builds only.

import 'package:flutter/foundation.dart';

/// Writes the technical cause of a failure to the debug log. Released builds
/// stay silent because the details may name an account or a document.
void logFailure(String action, Object error, [StackTrace? stackTrace]) {
  if (!kDebugMode) return;
  debugPrint('$action: $error');
  if (stackTrace != null) debugPrintStack(stackTrace: stackTrace);
}
