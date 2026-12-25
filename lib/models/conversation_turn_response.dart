// Describes the backend's reply to a chat message.

import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/json_values.dart';
import 'package:trip_logic/models/travel_context.dart';

enum ConversationNextAction {
  askQuestion,
  requestConfirmation,
  requestPreferenceReuse,
  requestPlaceSelection,
  requestItinerary,
  resolveRouteWarning,
  askModifyOrNewTrip,
  none,
}

class ConversationTurnResponse {
  /// Creates a reply with its messages in order and checks that all its
  /// parts belong together.
  ConversationTurnResponse({
    required this.requestId,
    required this.chatId,
    required this.turnId,
    required this.acceptedTravellerMessageId,
    required this.contextRevision,
    required this.nextAction,
    required this.context,
    required List<ConversationMessage> assistantMessages,
    required this.createdAt,
    this.suggestedChatTitle,
    Map<String, dynamic> metadata = const <String, dynamic>{},
  }) : assistantMessages = List<ConversationMessage>.unmodifiable(
         _sortedMessages(assistantMessages),
       ),
       metadata = Map<String, dynamic>.unmodifiable(
         Map<String, dynamic>.from(metadata),
       ) {
    _validate();
  }

  /// Reads the server's reply and fails when a required part is missing,
  /// instead of showing an incomplete answer.
  factory ConversationTurnResponse.fromJson(Map<String, dynamic> json) {
    final requestId = requiredString(json, 'requestId');

    final chatId = requiredString(json, 'chatId');

    final turnId = requiredString(json, 'turnId');

    final acceptedTravellerMessageId = requiredString(
      json,
      'acceptedTravellerMessageId',
    );

    final contextRevision = _requiredInteger(json, 'contextRevision');

    final nextAction = _requiredEnumByName(
      ConversationNextAction.values,
      requiredString(json, 'nextAction'),
      fieldName: 'nextAction',
    );

    final createdAt = _requiredDateTime(json, 'createdAt');

    final contextMap = _requiredMap(json, 'context');

    final rawAssistantMessages = json['assistantMessages'];

    if (rawAssistantMessages is! List || rawAssistantMessages.isEmpty) {
      throw const FormatException(
        'assistantMessages must contain at least one message.',
      );
    }

    final assistantMessages = <ConversationMessage>[];

    for (final rawMessage in rawAssistantMessages) {
      final messageMap = mapValue(rawMessage);

      if (messageMap == null) {
        throw const FormatException(
          'Each assistant message must be a JSON object.',
        );
      }

      assistantMessages.add(
        _assistantMessageFromJson(
          messageMap,
          turnId: turnId,
          fallbackCreatedAt: createdAt,
        ),
      );
    }

    return ConversationTurnResponse(
      requestId: requestId,
      chatId: chatId,
      turnId: turnId,
      acceptedTravellerMessageId: acceptedTravellerMessageId,
      contextRevision: contextRevision,
      nextAction: nextAction,
      context: TravelContext.fromJson(contextMap),
      assistantMessages: assistantMessages,
      createdAt: createdAt,
      suggestedChatTitle: stringValue(json['suggestedChatTitle']),
      metadata: mapValue(json['metadata']) ?? const <String, dynamic>{},
    );
  }

  final String requestId;
  final String chatId;
  final String turnId;

  final String acceptedTravellerMessageId;

  final int contextRevision;

  final ConversationNextAction nextAction;

  final TravelContext context;

  final List<ConversationMessage> assistantMessages;

  final String? suggestedChatTitle;

  final DateTime createdAt;

  final Map<String, dynamic> metadata;

  /// Checks that the messages are unique, come from the backend and belong to
  /// this turn, and that the context has the same revision.
  void _validate() {
    validateIdentifier(requestId, fieldName: 'requestId');

    validateIdentifier(chatId, fieldName: 'chatId');

    validateIdentifier(turnId, fieldName: 'turnId');

    validateIdentifier(
      acceptedTravellerMessageId,
      fieldName: 'acceptedTravellerMessageId',
    );

    if (contextRevision < 0) {
      throw const FormatException('contextRevision cannot be negative.');
    }

    if (context.revision != contextRevision) {
      throw const FormatException(
        'context.revision must match contextRevision.',
      );
    }

    if (assistantMessages.isEmpty) {
      throw const FormatException(
        'At least one assistant message is required.',
      );
    }

    final messageIds = <String>{};
    final sequences = <int>{};

    for (final message in assistantMessages) {
      if (!message.isValid) {
        throw const FormatException('An assistant message is invalid.');
      }

      if (!message.isFromAssistant || !message.isTrustedBackendMessage) {
        throw const FormatException(
          'All returned messages must be trusted assistant messages.',
        );
      }

      if (message.turnId != turnId) {
        throw const FormatException(
          'Every assistant message must use the response turnId.',
        );
      }

      if (!messageIds.add(message.id)) {
        throw const FormatException(
          'Assistant message identifiers must be unique.',
        );
      }

      if (!sequences.add(message.sequence)) {
        throw const FormatException(
          'Assistant message sequence values must be unique.',
        );
      }
    }

    final title = suggestedChatTitle;

    if (title != null && (title.trim().isEmpty || title.trim().length > 100)) {
      throw const FormatException(
        'suggestedChatTitle must contain 1 to 100 characters.',
      );
    }
  }
}

/// Reads one assistant message. It uses the time of the whole reply when the
/// message has none.
ConversationMessage _assistantMessageFromJson(
  Map<String, dynamic> json, {
  required String turnId,
  required DateTime fallbackCreatedAt,
}) {
  final messageId = requiredString(json, 'id');

  final sequence = _requiredInteger(json, 'sequence');

  final type = _requiredEnumByName(
    ConversationMessageType.values,
    requiredString(json, 'type'),
    fieldName: 'assistantMessages.type',
  );

  final text = requiredString(json, 'text');

  final messageCreatedAt =
      _dateTimeValue(json['createdAt']) ?? fallbackCreatedAt;

  return ConversationMessage.assistant(
    id: messageId,
    turnId: turnId,
    sequence: sequence,
    type: type,
    text: text,
    createdAt: messageCreatedAt,
    data: mapValue(json['data']) ?? const <String, dynamic>{},
  );
}

/// Returns a copy in sequence order, because the server's order
/// is not guaranteed.
List<ConversationMessage> _sortedMessages(List<ConversationMessage> messages) {
  final sortedMessages = List<ConversationMessage>.from(messages);

  sortedMessages.sort(
    (first, second) => first.sequence.compareTo(second.sequence),
  );

  return sortedMessages;
}

/// Reads a whole number that must be present.
int _requiredInteger(Map<String, dynamic> json, String fieldName) {
  final value = _integerValue(json[fieldName]);

  if (value == null) {
    throw FormatException('$fieldName must be an integer.');
  }

  return value;
}

/// Reads a date and time that must be present.
DateTime _requiredDateTime(Map<String, dynamic> json, String fieldName) {
  final value = _dateTimeValue(json[fieldName]);

  if (value == null) {
    throw FormatException('$fieldName must be a valid ISO-8601 date and time.');
  }

  return value;
}

/// Reads a JSON object that must be present.
Map<String, dynamic> _requiredMap(Map<String, dynamic> json, String fieldName) {
  final value = mapValue(json[fieldName]);

  if (value == null) {
    throw FormatException('$fieldName must be a JSON object.');
  }

  return value;
}

/// Returns a whole number, or null when the value has a fractional part or is
/// not a number.
int? _integerValue(dynamic value) {
  if (value is int) {
    return value;
  }

  if (value is num && value.isFinite) {
    final integerValue = value.toInt();

    if (value == integerValue) {
      return integerValue;
    }
  }

  return null;
}

/// Returns the date for ISO text, or null when it cannot be read.
DateTime? _dateTimeValue(dynamic value) {
  if (value is DateTime) {
    return value;
  }

  if (value is! String) {
    return null;
  }

  return DateTime.tryParse(value.trim());
}

/// Finds the enum value with this name. Unknown names fail, because the app
/// could not act on them correctly.
T _requiredEnumByName<T extends Enum>(
  List<T> values,
  String name, {
  required String fieldName,
}) {
  for (final value in values) {
    if (value.name == name) {
      return value;
    }
  }

  throw FormatException('$fieldName contains an unsupported value: $name.');
}
