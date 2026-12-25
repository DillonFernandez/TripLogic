// Describes a chat message sent to the backend.

import 'package:trip_logic/models/json_values.dart';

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

  /// Whether the coordinates and the accuracy are within possible limits.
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

  /// Prepares the location for the server, with the time in UTC.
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
  /// Creates a request and rejects invalid values at once, so a broken request
  /// never leaves the phone.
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
    this.waitingLocationText,
  }) {
    _validate();
  }

  /// Creates the request for a new message. An earlier message that waited
  /// for the phone's location can come along, so typing a town instead
  /// still answers it.
  factory ConversationTurnRequest.newMessage({
    required String requestId,
    required String travellerMessageId,
    required String turnId,
    required int travellerMessageSequence,
    required String text,
    required int expectedContextRevision,
    required String chatId,
    ConversationDeviceLocation? deviceLocation,
    String? waitingLocationText,
    DateTime? clientCreatedAt,
  }) {
    return ConversationTurnRequest(
      requestId: requestId,
      waitingLocationText: waitingLocationText,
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

  /// Creates the request for an edited message. It keeps the original sequence,
  /// so later messages are removed and earlier ones stay.
  factory ConversationTurnRequest.editMessage({
    required String requestId,
    required String chatId,
    required String travellerMessageId,
    required String turnId,
    required int travellerMessageSequence,
    required String replacementText,
    required int expectedContextRevision,
  }) {
    return ConversationTurnRequest(
      requestId: requestId,
      operation: ConversationTurnOperation.editMessage,
      chatId: chatId,
      travellerMessageId: travellerMessageId,
      turnId: turnId,
      travellerMessageSequence: travellerMessageSequence,
      text: replacementText,
      clientCreatedAt: DateTime.now(),
      expectedContextRevision: expectedContextRevision,
    );
  }

  final String requestId;

  final ConversationTurnOperation operation;

  final String chatId;

  final String travellerMessageId;

  final String turnId;

  final int travellerMessageSequence;

  final String text;
  final DateTime clientCreatedAt;

  final int expectedContextRevision;

  final ConversationDeviceLocation? deviceLocation;

  final String? waitingLocationText;

  /// Whether every field passes the same checks as in the constructor.
  bool get isValid {
    try {
      _validate();
      return true;
    } on FormatException {
      return false;
    }
  }

  /// Prepares the request for the server. The expected context revision lets
  /// the backend reject an update that is based on older trip details.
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
      'waitingLocationText': ?waitingLocationText,
    };
  }

  /// Throws a [FormatException] for the first field the server
  /// would not accept.
  void _validate() {
    validateIdentifier(requestId, fieldName: 'requestId');

    validateIdentifier(travellerMessageId, fieldName: 'travellerMessageId');

    validateIdentifier(turnId, fieldName: 'turnId');

    validateIdentifier(chatId, fieldName: 'chatId');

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
