// Reads and updates the traveller's chats in Firestore.

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:trip_logic/models/chat_title.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/conversation_turn_request.dart';
import 'package:trip_logic/models/conversation_turn_response.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/services/failure_log.dart';

class ConversationStoreException implements Exception {
  const ConversationStoreException(this.message);

  final String message;

  /// Returns only the message, because it can be shown to the traveller
  /// as it is.
  @override
  String toString() => message;
}

class PreparedConversationTurn {
  const PreparedConversationTurn({
    required this.requestId,
    required this.chatId,
    required this.turnId,
    required this.travellerMessageId,
    required this.travellerMessageSequence,
    required this.expectedContextRevision,
    required this.text,
    required this.clientCreatedAt,
  });

  final String requestId;
  final String chatId;
  final String turnId;
  final String travellerMessageId;
  final int travellerMessageSequence;
  final int expectedContextRevision;
  final String text;
  final DateTime clientCreatedAt;

  /// Turns the saved message into a request for the server, using the same IDs
  /// in both places.
  ConversationTurnRequest toRequest({
    ConversationDeviceLocation? deviceLocation,
    String? waitingLocationText,
  }) {
    return ConversationTurnRequest.newMessage(
      waitingLocationText: waitingLocationText,
      requestId: requestId,
      chatId: chatId,
      travellerMessageId: travellerMessageId,
      turnId: turnId,
      travellerMessageSequence: travellerMessageSequence,
      text: text,
      expectedContextRevision: expectedContextRevision,
      clientCreatedAt: clientCreatedAt,
      deviceLocation: deviceLocation,
    );
  }
}

class StoredConversationSummary {
  const StoredConversationSummary({
    required this.id,
    required this.title,
    required this.pinned,
    required this.contextRevision,
    required this.lastSequence,
    required this.lastMessageText,
    required this.updatedAt,
    required this.context,
    required this.nextAction,
    this.titleManuallyRenamed = false,
    this.titleAutomaticallyAssigned = false,
    this.pendingEdit = false,
    this.requestProgress,
  });

  final String id;
  final String title;
  final bool pinned;
  final int contextRevision;
  final int lastSequence;
  final String lastMessageText;
  final DateTime updatedAt;
  final TravelContext context;
  final ConversationNextAction nextAction;
  final bool titleManuallyRenamed;
  final bool titleAutomaticallyAssigned;
  final bool pendingEdit;
  final String? requestProgress;

  /// Reads the details of a saved chat for the chat list. Missing optional
  /// fields get defaults, so older chats still open.
  factory StoredConversationSummary.fromDocument(
    DocumentSnapshot<Map<String, dynamic>> document,
  ) {
    final data = document.data() ?? const <String, dynamic>{};

    final storedTitle = data['title'];
    final storedLastMessage = data['lastMessageText'];
    final revision = _readNonNegativeInteger(
      data['contextRevision'],
      fieldName: 'contextRevision',
      fallback: 0,
    );
    final rawContext = data['travelContext'];

    return StoredConversationSummary(
      id: document.id,
      title: storedTitle is String && storedTitle.trim().isNotEmpty
          ? storedTitle.trim()
          : 'New Chat',
      pinned: data['pinned'] == true,
      titleManuallyRenamed: data['titleManuallyRenamed'] == true,
      titleAutomaticallyAssigned: data['titleAutomaticallyAssigned'] == true,
      pendingEdit: data['pendingEdit'] is String,
      requestProgress: data['requestProgress'] is String
          ? data['requestProgress'] as String
          : null,
      contextRevision: revision,
      context: TravelContext.fromJson({
        if (rawContext is Map) ...Map<String, dynamic>.from(rawContext),
        'revision': revision,
      }),
      nextAction: ConversationNextAction.values.firstWhere(
        (action) => action.name == data['nextAction'],
        orElse: () => ConversationNextAction.none,
      ),
      lastSequence: _readInteger(
        data['lastSequence'],
        fieldName: 'lastSequence',
        fallback: -1,
        minimum: -1,
      ),
      lastMessageText: storedLastMessage is String
          ? storedLastMessage.trim()
          : '',
      updatedAt: _readFirestoreDateTime(data['updatedAt']),
    );
  }
}

class ConversationStoreService {
  ConversationStoreService({FirebaseFirestore? firestore})
    : _firestore = firestore ?? FirebaseFirestore.instance;

  final FirebaseFirestore _firestore;

  /// Reserves an ID for a new chat without writing anything yet.
  String allocateChatId(String uid) => _chatReferences(uid).doc().id;

  /// Reads the chat straight from the server, not from the phone's copy.
  /// Returns null for a chat that no longer exists.
  Future<StoredConversationSummary?> readCurrentSummary(
    String uid,
    String chatId,
  ) async {
    final doc = await _chatReferences(
      uid,
    ).doc(chatId).get(const GetOptions(source: Source.server));
    if (!doc.exists || doc.data()?['deletedAt'] != null) return null;
    return StoredConversationSummary.fromDocument(doc);
  }

  /// Reserves an ID for an edit, so the same edit is never applied twice.
  String allocateEditId(String uid, String chatId) =>
      _chatReferences(uid).doc(chatId).collection('requests').doc().id;

  /// Saves an empty chat while its first message waits for the phone's
  /// location. A sequence of -1 marks it as having no messages.
  Future<void> createGpsDraftChat(
    String uid,
    String chatId,
    String title,
  ) async {
    final now = Timestamp.now();
    await _chatReferences(uid).doc(chatId).set({
      'uid': uid,
      'title': title,
      'titleManuallyRenamed': false,
      'titleAutomaticallyAssigned': false,
      'pinned': false,
      'contextRevision': 0,
      'travelContext': null,
      'nextAction': 'none',
      'lastSequence': -1,
      'lastMessageText': '',
      'createdAt': now,
      'updatedAt': now,
    });
  }

  /// Points to the chats that belong to this account.
  CollectionReference<Map<String, dynamic>> _chatReferences(String uid) =>
      _firestore.collection('users').doc(uid).collection('chats');

  /// Follows the chat list, with pinned chats first and then the
  /// most recent ones.
  Stream<List<StoredConversationSummary>> watchChats({required String uid}) {
    final normalizedUid = uid.trim();

    if (normalizedUid.isEmpty) {
      return Stream<List<StoredConversationSummary>>.error(
        const ConversationStoreException('A signed-in traveller is required.'),
      );
    }

    return _chatReferences(normalizedUid)
        .orderBy('updatedAt', descending: true)
        .snapshots()
        .map((snapshot) {
          final chats = snapshot.docs
              .map(StoredConversationSummary.fromDocument)
              .toList();

          chats.sort((first, second) {
            if (first.pinned && !second.pinned) {
              return -1;
            }

            if (!first.pinned && second.pinned) {
              return 1;
            }

            return second.updatedAt.compareTo(first.updatedAt);
          });

          return chats;
        });
  }

  /// Follows the messages of one chat. This is not an async* function, which
  /// would keep the database connection open after leaving the chat until
  /// the next change.
  Stream<ConversationTranscriptSnapshot> watchMessages({
    required String uid,
    required String chatId,
  }) {
    final normalizedUid = uid.trim();
    final normalizedChatId = chatId.trim();

    if (normalizedUid.isEmpty) {
      return Stream.error(
        const ConversationStoreException('A signed-in traveller is required.'),
      );
    }

    if (normalizedChatId.isEmpty || normalizedChatId.contains('/')) {
      return Stream.error(
        const ConversationStoreException(
          'The conversation identifier is invalid.',
        ),
      );
    }

    return _chatReferences(normalizedUid)
        .doc(normalizedChatId)
        .collection('messages')
        .orderBy('sequence')
        .snapshots(includeMetadataChanges: true)
        .map(
          (snapshot) => ConversationTranscriptSnapshot(
            messages: [
              for (final document in snapshot.docs)
                ConversationMessage.fromFirestore(
                  id: document.id,
                  data: document.data(),
                ),
            ],
            isFromCache: snapshot.metadata.isFromCache,
          ),
        )
        .handleError(
          (Object error) => throw switch (error) {
            FormatException() => const ConversationStoreException(
              'A saved message could not be read.',
            ),
            FirebaseException() => const ConversationStoreException(
              'Unable to synchronize conversation messages.',
            ),
            _ => error,
          },
        );
  }

  /// Saves a name chosen by the traveller and marks it, so automatic names
  /// never replace it.
  Future<void> updateChatTitle({
    required String uid,
    required String chatId,
    required String title,
  }) async {
    final normalizedUid = uid.trim();
    final normalizedChatId = chatId.trim();
    final normalizedTitle = validChatTitle(title);

    if (normalizedUid.isEmpty) {
      throw const ConversationStoreException(
        'A signed-in traveller is required.',
      );
    }

    if (normalizedChatId.isEmpty || normalizedChatId.contains('/')) {
      throw const ConversationStoreException(
        'The conversation identifier is invalid.',
      );
    }

    if (normalizedTitle == null) {
      throw const ConversationStoreException(chatTitleRule);
    }

    try {
      await _chatReferences(normalizedUid).doc(normalizedChatId).update({
        'title': normalizedTitle,
        'titleManuallyRenamed': true,
        'updatedAt': Timestamp.fromDate(DateTime.now().toUtc()),
      });
    } on FirebaseException catch (error) {
      logFailure('Unable to rename the conversation.', error);
      throw const ConversationStoreException('Unable to rename the conversation.');
    }
  }

  /// Saves whether a chat is pinned.
  Future<void> setChatPinned({
    required String uid,
    required String chatId,
    required bool pinned,
  }) async {
    final normalizedUid = uid.trim();
    final normalizedChatId = chatId.trim();

    if (normalizedUid.isEmpty) {
      throw const ConversationStoreException(
        'A signed-in traveller is required.',
      );
    }

    if (normalizedChatId.isEmpty || normalizedChatId.contains('/')) {
      throw const ConversationStoreException(
        'The conversation identifier is invalid.',
      );
    }

    try {
      await _chatReferences(normalizedUid).doc(normalizedChatId).update({
        'pinned': pinned,
        'updatedAt': Timestamp.fromDate(DateTime.now().toUtc()),
      });
    } on FirebaseException catch (error) {
      logFailure('Unable to update the conversation pin.', error);
      throw const ConversationStoreException('Unable to update the conversation pin.');
    }
  }

  /// Saves the message and a "Thinking..." placeholder in one step, creating
  /// the chat if needed. The app only writes this placeholder, and the backend
  /// alone writes the result and final status.
  Future<PreparedConversationTurn> prepareTravellerMessage({
    required String uid,
    required String text,
    String? chatId,
    bool createChat = false,
    String initialTitle = 'New Chat',
  }) async {
    final normalizedUid = uid.trim();
    final normalizedText = text.trim();
    final normalizedChatId = chatId?.trim();
    final normalizedTitle = initialTitle.trim();

    if (normalizedUid.isEmpty) {
      throw const ConversationStoreException(
        'A signed-in traveller is required.',
      );
    }

    if (normalizedText.isEmpty) {
      throw const ConversationStoreException(
        'The traveller message cannot be empty.',
      );
    }

    if (normalizedChatId?.contains('/') == true) {
      throw const ConversationStoreException(
        'The conversation identifier is invalid.',
      );
    }

    final isNewChat =
        createChat || normalizedChatId == null || normalizedChatId.isEmpty;

    final chatsReference = _chatReferences(normalizedUid);

    final chatReference = normalizedChatId == null || normalizedChatId.isEmpty
        ? chatsReference.doc()
        : chatsReference.doc(normalizedChatId);

    final messageReference = chatReference.collection('messages').doc();
    final loadingReference = chatReference
        .collection('messages')
        .doc('loading_${messageReference.id}');

    final requestId = chatReference.collection('requests').doc().id;

    final turnId = 'turn_${messageReference.id}';

    final createdAt = DateTime.now().toUtc();
    final firestoreCreatedAt = Timestamp.fromDate(createdAt);

    try {
      return await _firestore.runTransaction<PreparedConversationTurn>((
        transaction,
      ) async {
        final chatSnapshot = await transaction.get(chatReference);

        var contextRevision = 0;
        var lastSequence = -1;

        if (chatSnapshot.exists) {
          if (isNewChat ||
              chatSnapshot.data()?.containsKey('deletedAt') == true) {
            throw const ConversationStoreException(
              'The conversation is no longer available.',
            );
          }
          final chatData = chatSnapshot.data() ?? const <String, dynamic>{};
          if (chatData.containsKey('pendingEdit')) {
            throw const ConversationStoreException(
              'A conversation edit is being saved.',
            );
          }

          final storedUid = chatData['uid'];

          if (storedUid is String &&
              storedUid.trim().isNotEmpty &&
              storedUid != normalizedUid) {
            throw const ConversationStoreException(
              'You do not have access to this conversation.',
            );
          }

          contextRevision = _readNonNegativeInteger(
            chatData['contextRevision'],
            fieldName: 'contextRevision',
            fallback: 0,
          );

          lastSequence = _readInteger(
            chatData['lastSequence'],
            fieldName: 'lastSequence',
            fallback: -1,
            minimum: -1,
          );
        } else if (!isNewChat) {
          throw const ConversationStoreException(
            'The selected conversation no longer exists.',
          );
        }

        final travellerSequence = lastSequence + 1;

        final chatUpdate = <String, dynamic>{
          'uid': normalizedUid,
          'lastMessageText': normalizedText,
          'lastMessageAt': firestoreCreatedAt,
          'lastSequence': travellerSequence + 1,
          'lastTurnId': turnId,
          'updatedAt': firestoreCreatedAt,
        };

        if (isNewChat) {
          transaction.set(chatReference, {
            ...chatUpdate,
            'title': normalizedTitle.isEmpty ? 'New Chat' : normalizedTitle,
            'titleManuallyRenamed': false,
            'titleAutomaticallyAssigned': false,
            'pinned': false,
            'contextRevision': 0,
            'travelContext': null,
            'nextAction': 'none',
            'createdAt': firestoreCreatedAt,
          });
        } else {
          transaction.update(chatReference, chatUpdate);
        }

        transaction.set(messageReference, {
          'turnId': turnId,
          'sequence': travellerSequence,
          'author': 'traveller',
          'type': 'text',
          'origin': 'client',
          'text': normalizedText,
          'createdAt': firestoreCreatedAt,
          'editedAt': null,
          'deliveryStatus': 'pending',
          'data': const <String, dynamic>{},
          'contextRevision': contextRevision,
          'requestId': requestId,
        });

        transaction.set(loadingReference, {
          'turnId': turnId,
          'sequence': travellerSequence + 1,
          'author': 'assistant',
          'type': 'loading',
          'origin': 'client',
          'text': 'Thinking...',
          'createdAt': firestoreCreatedAt,
          'deliveryStatus': 'pending',
          'requestId': requestId,
          'contextRevision': contextRevision,
        });

        return PreparedConversationTurn(
          requestId: requestId,
          chatId: chatReference.id,
          turnId: turnId,
          travellerMessageId: messageReference.id,
          travellerMessageSequence: travellerSequence,
          expectedContextRevision: contextRevision,
          text: normalizedText,
          clientCreatedAt: createdAt,
        );
      });
    } on ConversationStoreException {
      rethrow;
    } on FirebaseException catch (error) {
      logFailure('Unable to prepare the conversation message.', error);
      throw const ConversationStoreException('Unable to prepare the conversation message.');
    }
  }
}

class ConversationTranscriptSnapshot {
  const ConversationTranscriptSnapshot({
    required this.messages,
    required this.isFromCache,
  });

  final List<ConversationMessage> messages;
  final bool isFromCache;

  /// The messages in order, without "Thinking..." for turns that already
  /// have a reply.
  List<ConversationMessage> get orderedMessages =>
      mergeConversationMessages(const [], messages);
}

/// Reads a whole number that cannot be below zero.
int _readNonNegativeInteger(
  dynamic value, {
  required String fieldName,
  required int fallback,
}) {
  return _readInteger(
    value,
    fieldName: fieldName,
    fallback: fallback,
    minimum: 0,
  );
}

/// Reads a whole number, using the fallback when it is missing and failing when
/// it is too small or not whole.
int _readInteger(
  dynamic value, {
  required String fieldName,
  required int fallback,
  required int minimum,
}) {
  if (value == null) {
    return fallback;
  }

  int? result;

  if (value is int) {
    result = value;
  } else if (value is num && value.isFinite && value == value.toInt()) {
    result = value.toInt();
  }

  if (result == null || result < minimum) {
    throw ConversationStoreException('The stored $fieldName value is invalid.');
  }

  return result;
}

/// Reads a date in UTC. A missing one becomes 1970, which places the chat at
/// the end of the list.
DateTime _readFirestoreDateTime(dynamic value) {
  if (value is Timestamp) {
    return value.toDate().toUtc();
  }

  if (value is DateTime) {
    return value.toUtc();
  }

  return DateTime.fromMillisecondsSinceEpoch(0, isUtc: true);
}
