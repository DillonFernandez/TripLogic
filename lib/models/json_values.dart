// Reads optional values from decoded JSON.

Map<String, dynamic>? mapValue(dynamic value) {
  if (value is Map<String, dynamic>) {
    return Map<String, dynamic>.from(value);
  }

  if (value is Map) {
    return value.map((key, item) => MapEntry(key.toString(), item));
  }

  return null;
}

String? stringValue(dynamic value) {
  if (value is! String) {
    return null;
  }

  final normalized = value.trim();

  return normalized.isEmpty ? null : normalized;
}

String requiredString(Map<String, dynamic> json, String fieldName) {
  final value = stringValue(json[fieldName]);

  if (value == null) {
    throw FormatException('$fieldName must be a non-empty string.');
  }

  return value;
}

T? enumByName<T extends Enum>(List<T> values, String? name) {
  for (final value in values) {
    if (value.name == name) {
      return value;
    }
  }

  return null;
}

void validateIdentifier(String value, {required String fieldName}) {
  final normalizedValue = value.trim();

  if (normalizedValue.isEmpty || normalizedValue.contains('/')) {
    throw FormatException('$fieldName is invalid.');
  }
}
