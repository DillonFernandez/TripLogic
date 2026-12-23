enum ConversationTurnOperation { sendMessage, editMessage }

class ConversationDeviceLocation {
  const ConversationDeviceLocation({
    required this.latitude,
    required this.longitude,
    required this.capturedAt,
    this.accuracyMetres,
    this.approximate,
  });

  final double latitude;
  final double longitude;
  final double? accuracyMetres;
  final bool? approximate;
  final DateTime capturedAt;

  bool get isValid {
    return latitude.isFinite &&
        latitude >= -90 &&
        latitude <= 90 &&
        longitude.isFinite &&
        longitude >= -180 &&
        longitude <= 180 &&
        (accuracyMetres == null ||
            (accuracyMetres!.isFinite && accuracyMetres! >= 0));
  }

  Map<String, dynamic> toJson() {
    return {
      'latitude': latitude,
      'longitude': longitude,
      'accuracyMetres': accuracyMetres,
      'capturedAt': capturedAt.toUtc().toIso8601String(),
      if (approximate != null) 'approximate': approximate,
    };
  }
}

class ConversationTurnRequest {
  ConversationTurnRequest({
    required this.requestId,
    required this.operation,
    required this.travellerMessageId,
    required this.turnId,
    required this.travellerMessageSequence,
    required this.text,
    required this.clientCreatedAt,
    required this.expectedContextRevision,
    required this.chatId,
    this.deviceLocation,
  }) {
    _validate();
  }

  factory ConversationTurnRequest.newMessage({
    required String requestId,
    required String travellerMessageId,
    required String turnId,
    required int travellerMessageSequence,
    required String text,
    required int expectedContextRevision,
    required String chatId,
    ConversationDeviceLocation? deviceLocation,
    DateTime? clientCreatedAt,
  }) {
    return ConversationTurnRequest(
      requestId: requestId,
      operation: ConversationTurnOperation.sendMessage,
      chatId: chatId,
      travellerMessageId: travellerMessageId,
      turnId: turnId,
      travellerMessageSequence: travellerMessageSequence,
      text: text,
      clientCreatedAt: clientCreatedAt ?? DateTime.now(),
      expectedContextRevision: expectedContextRevision,
      deviceLocation: deviceLocation,
    );
  }

  factory ConversationTurnRequest.editMessage({
    required String requestId,
    required String chatId,
    required String travellerMessageId,
    required String turnId,
    required int travellerMessageSequence,
    required String replacementText,
    required int expectedContextRevision,
    ConversationDeviceLocation? deviceLocation,
    DateTime? clientCreatedAt,
  }) {
    return ConversationTurnRequest(
      requestId: requestId,
      operation: ConversationTurnOperation.editMessage,
      chatId: chatId,
      travellerMessageId: travellerMessageId,
      turnId: turnId,
      travellerMessageSequence: travellerMessageSequence,
      text: replacementText,
      clientCreatedAt: clientCreatedAt ?? DateTime.now(),
      expectedContextRevision: expectedContextRevision,
      deviceLocation: deviceLocation,
    );
  }

  /// Unique idempotency identifier for this network operation.
  final String requestId;

  final ConversationTurnOperation operation;

  /// Flutter creates the chat immediately after the traveller's first
  /// answer, then sends that Firestore chat identifier to FastAPI.
  final String chatId;

  /// For edits, this is the existing Firestore message document identifier.
  /// The backend replaces that message and removes all later messages.
  final String travellerMessageId;

  /// A fresh turn identifier is used for both new messages and edited
  /// messages so the regenerated assistant response belongs to this turn.
  final String turnId;

  /// The existing sequence is retained when editing a message. It allows
  /// later transcript messages to be removed while preserving earlier ones.
  final int travellerMessageSequence;

  final String text;
  final DateTime clientCreatedAt;

  /// Enables the backend to reject stale updates instead of merging a
  /// message against an older travel-context revision.
  final int expectedContextRevision;

  /// Included only when the traveller asks to use the device's current
  /// location. Manual location text is resolved and verified by FastAPI.
  final ConversationDeviceLocation? deviceLocation;

  bool get isEdit {
    return operation == ConversationTurnOperation.editMessage;
  }

  bool get isValid {
    try {
      _validate();
      return true;
    } on FormatException {
      return false;
    }
  }

  Map<String, dynamic> toJson() {
    return {
      'requestId': requestId,
      'operation': operation.name,
      'chatId': chatId,
      'travellerMessageId': travellerMessageId,
      'turnId': turnId,
      'travellerMessageSequence': travellerMessageSequence,
      'text': text.trim(),
      'clientCreatedAt': clientCreatedAt.toUtc().toIso8601String(),
      'expectedContextRevision': expectedContextRevision,
      'deviceLocation': deviceLocation?.toJson(),
    };
  }

  void _validate() {
    _validateIdentifier(requestId, fieldName: 'requestId');

    _validateIdentifier(travellerMessageId, fieldName: 'travellerMessageId');

    _validateIdentifier(turnId, fieldName: 'turnId');

    _validateIdentifier(chatId, fieldName: 'chatId');

    if (travellerMessageSequence < 0) {
      throw const FormatException(
        'travellerMessageSequence cannot be negative.',
      );
    }

    if (expectedContextRevision < 0) {
      throw const FormatException(
        'expectedContextRevision cannot be negative.',
      );
    }

    if (text.trim().isEmpty) {
      throw const FormatException('text cannot be empty.');
    }

    final location = deviceLocation;

    if (location != null && !location.isValid) {
      throw const FormatException('deviceLocation is invalid.');
    }
  }
}

void _validateIdentifier(String value, {required String fieldName}) {
  final normalizedValue = value.trim();

  if (normalizedValue.isEmpty || normalizedValue.contains('/')) {
    throw FormatException('$fieldName is invalid.');
  }
}
