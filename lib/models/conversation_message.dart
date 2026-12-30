// Describes a chat message and its saved form.

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:trip_logic/models/json_values.dart';
import 'package:trip_logic/models/recommendation_group.dart';

enum ConversationMessageAuthor { traveller, assistant }

enum ConversationMessageType {
  text,
  confirmation,
  recommendationGroup,
  itinerary,
  warning,
  error,
  loading,
}

enum ConversationMessageOrigin { client, backend }

enum ConversationMessageDeliveryStatus { pending, delivered, failed }

/// Puts the messages in order. "Thinking..." disappears once its turn has
/// a reply.
List<ConversationMessage> orderConversationMessages(
  List<ConversationMessage> messages,
) {
  final completedTurns = {
    for (final message in messages)
      if (message.type != ConversationMessageType.loading &&
          message.isFromTraveller == false)
        message.turnId,
  };
  return messages.where((message) {
    return message.type != ConversationMessageType.loading ||
        !completedTurns.contains(message.turnId);
  }).toList()..sort((a, b) {
    final sequenceOrder = a.sequence.compareTo(b.sequence);
    return sequenceOrder != 0 ? sequenceOrder : a.id.compareTo(b.id);
  });
}

class ConversationMessage {
  ConversationMessage({
    required this.id,
    required this.turnId,
    required this.sequence,
    required this.author,
    required this.type,
    required this.origin,
    required this.text,
    required this.createdAt,
    this.editedAt,
    this.deliveryStatus = ConversationMessageDeliveryStatus.delivered,
    this.requestId,
    this.contextRevision,
    Map<String, dynamic> data = const <String, dynamic>{},
  }) : data = Map<String, dynamic>.unmodifiable(
         Map<String, dynamic>.from(data),
       );

  /// Builds a message for a reply that has just come back from the server.
  factory ConversationMessage.assistant({
    required String id,
    required String turnId,
    required int sequence,
    required ConversationMessageType type,
    required String text,
    required DateTime createdAt,
    required Map<String, dynamic> data,
  }) {
    return ConversationMessage(
      id: id,
      turnId: turnId,
      sequence: sequence,
      author: ConversationMessageAuthor.assistant,
      type: type,
      origin: ConversationMessageOrigin.backend,
      text: text.trim(),
      createdAt: createdAt,
      data: data,
    );
  }

  /// Reads a saved message. Missing optional fields get safe defaults, but a
  /// broken ID, turn, sequence or text is rejected.
  factory ConversationMessage.fromFirestore({
    required String id,
    required Map<String, dynamic> data,
  }) {
    final turnIdValue = data['turnId'];
    final sequenceValue = data['sequence'];
    final textValue = data['text'];

    if (id.trim().isEmpty || id.contains('/')) {
      throw const FormatException('The stored message identifier is invalid.');
    }

    if (turnIdValue is! String ||
        turnIdValue.trim().isEmpty ||
        turnIdValue.contains('/')) {
      throw const FormatException('The stored turn identifier is invalid.');
    }

    final sequence = integerValue(sequenceValue);

    if (sequence == null || sequence < 0) {
      throw const FormatException('The stored message sequence is invalid.');
    }

    if (textValue is! String || textValue.trim().isEmpty) {
      throw const FormatException('The stored message text is invalid.');
    }

    final author = _readStoredEnum(
      data['author'],
      ConversationMessageAuthor.values,
      ConversationMessageAuthor.assistant,
    );

    final type = _readStoredEnum(
      data['type'],
      ConversationMessageType.values,
      ConversationMessageType.text,
    );

    final defaultOrigin = author == ConversationMessageAuthor.traveller
        ? ConversationMessageOrigin.client
        : ConversationMessageOrigin.backend;

    final origin = _readStoredEnum(
      data['origin'],
      ConversationMessageOrigin.values,
      defaultOrigin,
    );

    final deliveryStatus = _readStoredEnum(
      data['deliveryStatus'],
      ConversationMessageDeliveryStatus.values,
      ConversationMessageDeliveryStatus.delivered,
    );

    final message = ConversationMessage(
      id: id.trim(),
      turnId: turnIdValue.trim(),
      sequence: sequence,
      author: author,
      type: type,
      origin: origin,
      text: textValue.trim(),
      createdAt: _readStoredDateTime(data['createdAt'], fieldName: 'createdAt'),
      editedAt: data['editedAt'] == null
          ? null
          : _readStoredDateTime(data['editedAt'], fieldName: 'editedAt'),
      deliveryStatus: deliveryStatus,
      data: mapValue(data['data']) ?? const <String, dynamic>{},
      requestId: data['requestId'] is String
          ? data['requestId'] as String
          : null,
      contextRevision: integerValue(data['contextRevision']),
    );

    if (!message.isValid) {
      throw const FormatException(
        'The stored conversation message is invalid.',
      );
    }

    return message;
  }

  final String id;
  final String? requestId;
  final int? contextRevision;

  final String turnId;

  final int sequence;

  final ConversationMessageAuthor author;
  final ConversationMessageType type;
  final ConversationMessageOrigin origin;

  final String text;
  final DateTime createdAt;
  final DateTime? editedAt;

  final ConversationMessageDeliveryStatus deliveryStatus;

  final Map<String, dynamic> data;

  /// The text to show in the chat. It rewords older replies that still contain
  /// a traveller count or technical buffer names.
  String get displayText {
    if (isFromTraveller) return text;
    return text
        .replaceAllMapped(
          RegExp(
            r'^• Travellers: \d+ travellers?(?:, *([^\n]*)|\n|$)',
            multiLine: true,
          ),
          (match) => match[1] == null ? '' : '• Travellers: ${match[1]}',
        )
        .replaceAllMapped(
          RegExp(
            r'\b(?:time buffers|reserved buffers?|travel buffer|stop buffer)\b',
            caseSensitive: false,
          ),
          (match) => match[0]![0] == match[0]![0].toUpperCase()
              ? 'Extra time for delays'
              : 'extra time for delays',
        );
  }

  /// Whether the traveller wrote this message.
  bool get isFromTraveller {
    return author == ConversationMessageAuthor.traveller;
  }

  /// Whether the assistant wrote this message.
  bool get isFromAssistant {
    return author == ConversationMessageAuthor.assistant;
  }

  /// Whether the traveller changed this message after sending it.
  bool get isEdited {
    return editedAt != null;
  }

  /// Whether this message could not be delivered.
  bool get hasFailed {
    return deliveryStatus == ConversationMessageDeliveryStatus.failed;
  }

  /// Only the traveller's own text messages can be edited.
  bool get canEdit {
    return isFromTraveller && type == ConversationMessageType.text;
  }

  /// The place cards saved with this message, read once when first needed.
  late final List<RecommendationGroup> recommendationGroups =
      _readRecommendationGroups();

  /// Reads the saved place cards. A damaged group is skipped so the others
  /// still appear.
  List<RecommendationGroup> _readRecommendationGroups() {
    final groups = <RecommendationGroup>[];

    for (final groupMap in mapList(data['recommendationGroups'])) {
      try {
        final group = RecommendationGroup.fromJson(groupMap);

        if (group.isValid) {
          groups.add(group);
        }
      } on FormatException {
        continue;
      }
    }

    return List<RecommendationGroup>.unmodifiable(groups);
  }

  /// Whether this message has at least one group of place cards to show.
  bool get hasRecommendationGroups {
    return recommendationGroups.isNotEmpty;
  }

  /// Whether the IDs, sequence and text are usable. A slash would break
  /// the Firestore path.
  bool get isValid {
    return id.trim().isNotEmpty &&
        !id.contains('/') &&
        turnId.trim().isNotEmpty &&
        !turnId.contains('/') &&
        sequence >= 0 &&
        text.trim().isNotEmpty;
  }
}

/// Finds the enum value with the saved name, or uses the fallback for unknown
/// names from other versions.
T _readStoredEnum<T extends Enum>(
  dynamic value,
  List<T> supportedValues,
  T fallback,
) {
  return value is String
      ? supportedValues.asNameMap()[value.trim()] ?? fallback
      : fallback;
}

/// Accepts a Firestore timestamp, a date or ISO text, because messages reach
/// the app in all three forms.
DateTime _readStoredDateTime(dynamic value, {required String fieldName}) {
  if (value is Timestamp) {
    return value.toDate();
  }

  if (value is DateTime) {
    return value;
  }

  if (value is String) {
    final parsedValue = DateTime.tryParse(value);

    if (parsedValue != null) {
      return parsedValue;
    }
  }

  throw FormatException('The stored $fieldName value is invalid.');
}
