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

/// Returns the JSON objects of a list. Anything else is skipped, and a value
/// that is not a list counts as empty.
Iterable<Map<String, dynamic>> mapList(dynamic value) =>
    (value is List ? value : const [])
        .map(mapValue)
        .whereType<Map<String, dynamic>>();

/// Returns a whole number, or null when the value has a fractional part or is
/// not a number.
int? integerValue(dynamic value) {
  if (value is int) {
    return value;
  }

  if (value is num && value.isFinite && value == value.toInt()) {
    return value.toInt();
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
