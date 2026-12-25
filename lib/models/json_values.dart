// Reads optional values from decoded JSON.

/// Returns a copy of a JSON object with text keys, or null for any other value.
Map<String, dynamic>? mapValue(dynamic value) {
  if (value is Map<String, dynamic>) {
    return Map<String, dynamic>.from(value);
  }

  if (value is Map) {
    return value.map((key, item) => MapEntry(key.toString(), item));
  }

  return null;
}

/// Returns trimmed text, treating blank text as missing.
String? stringValue(dynamic value) {
  if (value is! String) {
    return null;
  }

  final normalized = value.trim();

  return normalized.isEmpty ? null : normalized;
}

/// Returns trimmed text and fails when it is missing or blank.
String requiredString(Map<String, dynamic> json, String fieldName) {
  final value = stringValue(json[fieldName]);

  if (value == null) {
    throw FormatException('$fieldName must be a non-empty string.');
  }

  return value;
}

/// Finds an enum value by its name, or null when the name is unknown.
T? enumByName<T extends Enum>(List<T> values, String? name) {
  for (final value in values) {
    if (value.name == name) {
      return value;
    }
  }

  return null;
}

/// Rejects an empty identifier or one with a slash, which Firestore would read
/// as a longer path.
void validateIdentifier(String value, {required String fieldName}) {
  final normalizedValue = value.trim();

  if (normalizedValue.isEmpty || normalizedValue.contains('/')) {
    throw FormatException('$fieldName is invalid.');
  }
}
