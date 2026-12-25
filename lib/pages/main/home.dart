// Shows the chat screen, the side menu and the saved chats.

import 'dart:async';
import 'dart:math' as math;

import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/models/chat_title.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/conversation_turn_request.dart';
import 'package:trip_logic/models/conversation_turn_response.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/pages/main/profile.dart';
import 'package:trip_logic/services/api_service.dart';
import 'package:trip_logic/services/conversation_store_service.dart';
import 'package:trip_logic/services/device_location_service.dart';
import 'package:trip_logic/services/failure_log.dart';
import 'package:trip_logic/services/gps_chat_intent.dart';
import 'package:trip_logic/services/itinerary_navigation.dart';
import 'package:trip_logic/services/open_conversation_transcript.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/widgets/recommendation_group_view.dart';
import 'package:trip_logic/widgets/profile_avatar_background.dart';
import 'package:trip_logic/widgets/edit_conversation_message_dialog.dart';
import 'package:trip_logic/widgets/itinerary_text_view.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// Whether the message text should appear. Place cards already say the same, so
/// their text is hidden unless it holds an extra notice.
bool shouldRenderConversationMessageText(ConversationMessage message) {
  return message.type == ConversationMessageType.itinerary ||
      message.data['showRecommendationNotice'] == true ||
      !message.hasRecommendationGroups;
}

class _ChatEntry {
  _ChatEntry(this.title)
    : id = null,
      travelContext = const TravelContext(),
      pinned = false,
      messages = <ConversationMessage>[];

  String title;
  String? id;
  TravelContext travelContext;
  ConversationNextAction nextAction = ConversationNextAction.none;
  String? requestProgress;
  bool hasServerTranscript = false;
  DateTime? updatedAt;
  String preview = '';
  PendingGpsRequest? pendingGps;
  String? gpsExplanation;
  bool pinned;
  bool titleManuallyRenamed = false;
  bool titleAutomaticallyAssigned = false;
  bool pendingEdit = false;

  bool emptyDraft = false;
  final List<ConversationMessage> messages;

  /// The name for the chat list. A chat that only waits for the phone's
  /// location says so until it is renamed.
  String get displayTitle => emptyDraft && !titleManuallyRenamed
      ? 'Waiting for your location'
      : title;

  /// Whether this chat already has a place to search around.
  bool get hasSearchArea => _hasSearchArea(travelContext);
}

/// Whether the trip has a starting point or a searched area, so "nearby" can
/// refer to it.
bool _hasSearchArea(TravelContext context) =>
    context.hasStartingLocation ||
    context.requestGroups.any((group) => group.hasSearchLocation);

class HomePage extends StatefulWidget {
  const HomePage({super.key});

  /// Creates the state that holds the chats and the message being typed.
  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  final List<_ChatEntry> _chatHistory = [_ChatEntry('New Chat')];
  int _selectedChatIndex = 0;
  late final ApiService _apiService;
  late final ConversationStoreService _conversationStoreService;
  final _gpsIntents = GpsChatIntentStore();
  final _deviceLocation = const DeviceLocationService();
  bool _gpsInProgress = false;
  StreamSubscription<List<StoredConversationSummary>>? _chatSubscription;
  final _transcript = OpenConversationTranscript();
  bool _isSendingMessage = false;
  String? _activeTurnId;
  _ChatEntry? _sendingChat;

  Set<String> _earlierTurnIds = {};

  final Set<String> _answeredTurnIds = {};
  _ChatEntry? _editingChat;
  _ChatEntry? _shownChat;
  final _resumingEdits = <String>{};
  late final AppLifecycleListener _appLifecycle;
  late final ScrollController _scrollController;
  late final TextEditingController _messageController;
  Timer? _drawerFeedbackTimer;
  String? _drawerFeedbackMessage;
  AppStatus? _drawerFeedbackStatus;
  IconData? _drawerFeedbackIcon;

  /// Starts the services and the chat list. When the app returns to the front,
  /// it also continues an unfinished edit or location request.
  @override
  void initState() {
    super.initState();

    _apiService = ApiService();
    _conversationStoreService = ConversationStoreService();

    _scrollController = ScrollController();
    _messageController = TextEditingController();
    _appLifecycle = AppLifecycleListener(
      onResume: () {
        final entry = _selectedChat;
        final user = FirebaseAuth.instance.currentUser;
        if (entry.id != null && user != null) {
          _watchSelectedTranscript();
          unawaited(_resumePendingEdit(entry, user.uid));
          unawaited(_restoreGps(entry, user.uid));
        }
      },
    );

    _startWatchingChats();
  }

  /// Stops all listeners and timers when the traveller leaves the chat page.
  @override
  void dispose() {
    _appLifecycle.dispose();
    _chatSubscription?.cancel();
    _transcript.stop();
    _drawerFeedbackTimer?.cancel();
    _apiService.close();

    _scrollController.dispose();
    _messageController.dispose();
    super.dispose();
  }

  /// Keeps the chat list up to date with Firestore. Updates for an account that
  /// has since signed out are ignored.
  void _startWatchingChats() {
    final user = FirebaseAuth.instance.currentUser;

    if (user == null) {
      return;
    }

    _chatSubscription = _conversationStoreService
        .watchChats(uid: user.uid)
        .listen(
          (chats) {
            if (FirebaseAuth.instance.currentUser?.uid == user.uid) {
              _applyStoredChats(chats);
            }
          },
          onError: (Object error, StackTrace stackTrace) {
            logFailure('Unable to watch saved chats', error, stackTrace);
          },
        );
  }

  /// Updates the chat list from Firestore without losing the open chat or
  /// unsaved chats. Unanswered location requests leave empty chats, so only the
  /// latest one from the past day is listed.
  void _applyStoredChats(List<StoredConversationSummary> storedChats) {
    if (!mounted) {
      return;
    }

    final currentlySelectedEntry = _selectedChat;
    final currentlySelectedId = currentlySelectedEntry.id;
    final wasPendingEdit = currentlySelectedEntry.pendingEdit;

    final existingEntriesById = <String, _ChatEntry>{
      for (final entry in _chatHistory)
        if (entry.id != null) entry.id!: entry,
    };

    final unsavedChats = _chatHistory.where((entry) => entry.id == null);
    final mergedEntries = <_ChatEntry>[];
    StoredConversationSummary? latestDraft;
    for (final chat in storedChats) {
      if (chat.lastSequence < 0 &&
          DateTime.now().difference(chat.updatedAt) <
              const Duration(days: 1) &&
          (latestDraft == null ||
              chat.updatedAt.isAfter(latestDraft.updatedAt))) {
        latestDraft = chat;
      }
    }
    for (final storedChat in storedChats) {
      if (storedChat.lastSequence < 0 &&
          storedChat.id != currentlySelectedId &&
          storedChat.id != latestDraft?.id) {
        continue;
      }
      final entry =
          existingEntriesById[storedChat.id] ?? _ChatEntry(storedChat.title);
      _applySummary(entry, storedChat);
      mergedEntries.add(entry);
    }
    if (_sendingChat case final sendingChat?) {
      if (sendingChat.id != null &&
          sendingChat.updatedAt == null &&
          !mergedEntries.contains(sendingChat)) {
        mergedEntries.add(sendingChat);
      }
    }

    mergedEntries.addAll(unsavedChats);

    if (mergedEntries.isEmpty) {
      mergedEntries.add(_ChatEntry('New Chat'));
    }

    var newSelectedIndex = -1;

    if (currentlySelectedId != null) {
      newSelectedIndex = mergedEntries.indexWhere(
        (entry) => entry.id == currentlySelectedId,
      );
    } else {
      newSelectedIndex = mergedEntries.indexOf(currentlySelectedEntry);
    }

    if (newSelectedIndex < 0) {
      newSelectedIndex = 0;
    }

    setState(() {
      _chatHistory
        ..clear()
        ..addAll(mergedEntries);

      _selectedChatIndex = newSelectedIndex;
    });
    if (!identical(currentlySelectedEntry, _selectedChat) ||
        wasPendingEdit != _selectedChat.pendingEdit) {
      _watchSelectedTranscript();
    }
  }

  /// Scrolls to the newest message. The list only estimates the height of
  /// messages it has not laid out, so this repeats until the real end is
  /// reached or the traveller scrolls.
  void _scrollToLatestMessage() {
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!_scrollController.hasClients) {
        return;
      }

      var end = _scrollController.position.maxScrollExtent;
      await _scrollController.animateTo(
        end,
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );

      while (_scrollController.hasClients &&
          _scrollController.offset == end &&
          _scrollController.position.extentAfter >= 1) {
        end = _scrollController.position.maxScrollExtent;
        _scrollController.jumpTo(end);
        await WidgetsBinding.instance.endOfFrame;
      }
    });
  }

  /// Opens the profile, then the recent chat that was tapped there, if any.
  Future<void> _openProfile() async {
    final id = await Navigator.of(context).push<String>(
      PageRouteBuilder<String>(
        pageBuilder: (_, _, _) => const ProfilePage(),
        transitionDuration: Duration.zero,
        reverseTransitionDuration: Duration.zero,
        opaque: true,
      ),
    );
    if (!mounted) return;
    setState(() {});
    if (id == null) return;
    final index = _chatHistory.indexWhere((entry) => entry.id == id);
    if (index != -1) {
      _scaffoldKey.currentState?.closeDrawer();
      await _openStoredChat(_chatHistory[index]);
    }
  }

  /// Opens the chat search with all saved chats, then the chat that was chosen.
  Future<void> _openSearch() async {
    final id = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => ChatSearchPage(
          chatHistory: [
            for (final entry in _chatHistory)
              if (entry.id != null)
                SavedChatSearchEntry(
                  entry.id!,
                  entry.displayTitle,
                  entry.preview,
                  entry.updatedAt,
                ),
          ],
          selectedChatId: _selectedChat.id,
        ),
      ),
    );
    if (!mounted || id == null) return;
    final index = _chatHistory.indexWhere((entry) => entry.id == id);
    if (index != -1) {
      _scaffoldKey.currentState?.closeDrawer();
      await _openStoredChat(_chatHistory[index]);
    }
  }

  /// Opens the side menu.
  void _openMenu() {
    _scaffoldKey.currentState?.openDrawer();
  }

  /// Whether the chat has a real name rather than a placeholder such
  /// as "New Chat".
  bool _hasMeaningfulChatTitle(_ChatEntry entry) {
    if (entry.titleManuallyRenamed || entry.titleAutomaticallyAssigned) {
      return true;
    }
    final title = entry.title.trim().toLowerCase();

    return title.isNotEmpty &&
        title != 'new chat' &&
        title != 'new trip' &&
        !title.startsWith('new chat ') &&
        !title.startsWith('new trip ');
  }

  /// The chat that is open now.
  _ChatEntry get _selectedChat {
    return _chatHistory[_selectedChatIndex];
  }

  /// The messages of the open chat.
  List<ConversationMessage> get _selectedMessages {
    return _selectedChat.messages;
  }

  /// Whether the send button works. It waits while another message, an edit or
  /// a location request is still running.
  bool get _canSendMessage {
    return !_isSendingMessage &&
        !_selectedChat.pendingEdit &&
        !_gpsInProgress &&
        _messageController.text.trim().isNotEmpty;
  }

  /// Sends the typed message, or asks for the phone's location first when the
  /// message needs it.
  Future<void> _handleSendPressed() async {
    if (!_canSendMessage) {
      return;
    }

    final user = FirebaseAuth.instance.currentUser;

    if (user == null) {
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(
          const SnackBar(
            content: Text('Please sign in before sending a message.'),
            behavior: SnackBarBehavior.floating,
          ),
        );

      return;
    }

    final messageText = _messageController.text.trim();
    final selectedChat = _selectedChat;
    if (requestsCurrentGps(messageText, hasArea: selectedChat.hasSearchArea)) {
      await _requestGps(selectedChat, user.uid, messageText);
      return;
    }
    await _sendConversationMessage(selectedChat, user.uid, messageText);
  }

  /// Saves a request that needs the phone's location before asking for it, so
  /// it survives if Android closes the app. A new chat gets its ID early, so
  /// the chat list keeps it.
  Future<void> _requestGps(_ChatEntry entry, String uid, String text) async {
    setState(() => _gpsInProgress = true);
    try {
      final chatId = entry.id ?? _conversationStoreService.allocateChatId(uid);
      final pending = PendingGpsRequest(chatId, text);
      await _gpsIntents.save(uid, pending);
      if (entry.id == null) {
        entry.id = chatId;
        try {
          await _conversationStoreService.createGpsDraftChat(
            uid,
            chatId,
            entry.title,
          );
        } catch (_) {
          entry.id = null;
          await _gpsIntents.clear(uid, chatId);
          rethrow;
        }
      }
      if (!mounted || FirebaseAuth.instance.currentUser?.uid != uid) return;
      setState(() {
        entry.pendingGps = pending;
        entry.gpsExplanation = null;
        if (identical(_selectedChat, entry) &&
            _messageController.text.trim() == text) {
          _messageController.clear();
        }
      });
      _watchSelectedTranscript();
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Your request was not sent. Check your internet connection and try again.',
            ),
          ),
        );
      }
      return;
    } finally {
      if (mounted) setState(() => _gpsInProgress = false);
    }
    await _completeGps(entry, uid, requestPermission: true);
  }

  /// Brings back a location request that was still waiting when the chat
  /// was left. After a timeout or a failed fix, the traveller decides when
  /// to try again.
  Future<void> _restoreGps(_ChatEntry entry, String uid) async {
    final chatId = entry.id;
    if (chatId == null ||
        entry.pendingEdit ||
        _gpsInProgress ||
        _isSendingMessage) {
      return;
    }
    PendingGpsRequest? pending;
    try {
      pending = await _gpsIntents.read(uid, chatId);
    } catch (_) {
      return;
    }
    if (!mounted ||
        !identical(_selectedChat, entry) ||
        _gpsInProgress ||
        _isSendingMessage ||
        FirebaseAuth.instance.currentUser?.uid != uid) {
      return;
    }
    setState(() => entry.pendingGps = pending);
    if (pending != null &&
        pending.failure != LocationFailureReason.timeout &&
        pending.failure != LocationFailureReason.unavailable) {
      await _completeGps(entry, uid, requestPermission: false);
    }
  }

  /// Gets the location and sends the waiting request with it. The result is
  /// dropped if the traveller has changed chat, account or app meanwhile.
  Future<void> _completeGps(
    _ChatEntry entry,
    String uid, {
    required bool requestPermission,
  }) async {
    final pending = entry.pendingGps;
    if (!mounted ||
        pending == null ||
        entry.pendingEdit ||
        _gpsInProgress ||
        _isSendingMessage ||
        !identical(_selectedChat, entry) ||
        FirebaseAuth.instance.currentUser?.uid != uid ||
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
      return;
    }
    setState(() => _gpsInProgress = true);
    try {
      final fix = await _deviceLocation.getCurrentLocation(
        requestPermission: requestPermission,
      );
      if (!mounted ||
          !identical(_selectedChat, entry) ||
          !identical(entry.pendingGps, pending) ||
          entry.pendingEdit ||
          FirebaseAuth.instance.currentUser?.uid != uid ||
          WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
        return;
      }
      await _sendConversationMessage(
        entry,
        uid,
        pending.text,
        deviceLocation: ConversationDeviceLocation(
          latitude: fix.latitude,
          longitude: fix.longitude,
          accuracyMetres: fix.accuracyMeters,
          capturedAt: fix.timestamp,
          approximate: fix.approximate,
        ),
      );
    } on LocationServiceException catch (error) {
      final reason =
          !requestPermission &&
              error.reason == LocationFailureReason.permissionDenied &&
              pending.failure == LocationFailureReason.permissionDeniedForever
          ? LocationFailureReason.permissionDeniedForever
          : error.reason;
      final updated = pending.withFailure(reason);
      if (mounted &&
          identical(entry.pendingGps, pending) &&
          FirebaseAuth.instance.currentUser?.uid == uid) {
        setState(() {
          entry.pendingGps = updated;
          entry.gpsExplanation = null;
        });
      } else {
        return;
      }
      try {
        await _gpsIntents.save(uid, updated);
      } catch (_) {
        if (mounted) {
          setState(
            () => entry.gpsExplanation =
                'Your location request could not be saved. Please try again.',
          );
        }
      }
    } finally {
      if (mounted) setState(() => _gpsInProgress = false);
    }
  }

  /// Opens the phone's location or app settings. The waiting request is kept
  /// even if Android cannot open them.
  Future<void> _openGpsSettings(
    _ChatEntry entry, {
    required bool appSettings,
  }) async {
    var opened = false;
    try {
      opened = await (appSettings
          ? _deviceLocation.openAppSettings()
          : _deviceLocation.openLocationSettings());
    } catch (_) {
    }
    if (mounted && !opened && identical(_selectedChat, entry)) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Unable to open settings.')));
    }
  }

  /// Whether to show the Google Maps button. Only the newest itinerary for the
  /// current trip details may offer it.
  bool _canOfferNavigation(ConversationMessage message) {
    final entry = _selectedChat;
    return entry.hasServerTranscript &&
        !entry.pendingEdit &&
        !_isSendingMessage &&
        _editingChat == null &&
        ItineraryNavigation.currentPlan(
              message,
              entry.travelContext.revision,
            ) !=
            null &&
        !entry.messages.any((item) => item.sequence > message.sequence);
  }

  /// Lets the traveller choose a part of the route and opens it in Google Maps,
  /// after checking that the plan is still current.
  Future<void> _openItineraryNavigation(
    ConversationMessage message,
    Map plan,
  ) async {
    final entry = _selectedChat;
    final uid = FirebaseAuth.instance.currentUser?.uid;
    final chatId = entry.id;
    if (uid == null || chatId == null || !_canOfferNavigation(message)) return;
    final legs = ItineraryNavigation.legs(plan);
    final mode = ItineraryNavigation.modeLabel(plan);
    if (legs.isEmpty || mode == null) return;
    final chosen = await showDialog<MapsLeg>(
      context: context,
      builder: (context) {
        final theme = Theme.of(context);
        final colors = theme.colorScheme;
        return SimpleDialog(
          titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
          contentPadding: const EdgeInsets.fromLTRB(12, 14, 12, 16),
          title: const TripDialogHeader(
            icon: Icons.map_outlined,
            title: 'Ready to open Google Maps?',
          ),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 14),
              child: Text(
                'Google Maps will open with $mode selected. It calculates its own directions. Review the itinerary and its warnings before leaving.',
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: colors.onSurfaceVariant,
                ),
              ),
            ),
            for (final leg in legs)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 3),
                child: SimpleDialogOption(
                  padding: EdgeInsets.zero,
                  onPressed: () => Navigator.pop(context, leg),
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 12,
                    ),
                    decoration: BoxDecoration(
                      color: AppTheme.controlSurface(colors),
                      borderRadius: AppRadii.mediumAll,
                    ),
                    child: Row(
                      children: [
                        const TripIconTile(
                          icon: Icons.navigation_rounded,
                          size: 36,
                          color: AppTheme.onAccent,
                          background: AppTheme.accent,
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Text(
                            'Open ${leg.label}',
                            style: theme.textTheme.titleSmall,
                          ),
                        ),
                        Icon(
                          Icons.chevron_right_rounded,
                          color: colors.onSurfaceVariant,
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: SimpleDialogOption(
                onPressed: () => Navigator.pop(context),
                child: Center(
                  child: Text(
                    'Cancel',
                    style: theme.textTheme.labelLarge?.copyWith(
                      color: colors.onSurfaceVariant,
                    ),
                  ),
                ),
              ),
            ),
          ],
        );
      },
    );
    if (chosen == null || !mounted || !identical(entry, _selectedChat)) return;
    String? error;
    try {
      final current = await _conversationStoreService.readCurrentSummary(
        uid,
        chatId,
      );
      if (!mounted ||
          !identical(entry, _selectedChat) ||
          FirebaseAuth.instance.currentUser?.uid != uid) {
        return;
      }
      if (!_canOfferNavigation(message) ||
          current == null ||
          current.pendingEdit ||
          current.contextRevision != plan['revision'] ||
          current.lastSequence != message.sequence) {
        error =
            'The trip changed. Review the current itinerary before opening Maps.';
      } else if (!await ItineraryNavigation.open(chosen.url)) {
        error = 'Google Maps is unavailable on this device.';
      }
    } catch (_) {
      error = 'Unable to verify and open this itinerary in Google Maps.';
    }
    if (mounted && error != null) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(error)));
    }
  }

  /// Saves a message, sends it to the backend and shows the reply. If the
  /// location cannot be refreshed, the first one is used, and a named place
  /// ends any wait for GPS.
  Future<void> _sendConversationMessage(
    _ChatEntry selectedChat,
    String uid,
    String messageText, {
    ConversationDeviceLocation? deviceLocation,
  }) async {
    PreparedConversationTurn? preparedTurn;
    final createChat = selectedChat.id == null;
    final chatId =
        selectedChat.id ?? _conversationStoreService.allocateChatId(uid);

    setState(() {
      selectedChat.id = chatId;
      _earlierTurnIds = {
        for (final message in selectedChat.messages) message.turnId,
      };
      _sendingChat = selectedChat;
      _isSendingMessage = true;
      if (deviceLocation == null) _messageController.clear();
    });

    try {
      final turn = await _conversationStoreService.prepareTravellerMessage(
        uid: uid,
        text: messageText,
        chatId: chatId,
        createChat: createChat,
        initialTitle: selectedChat.title,
      );
      preparedTurn = turn;
      if (deviceLocation != null) {
        try {
          await _gpsIntents.clear(uid, chatId);
        } catch (_) {
        } finally {
          selectedChat.pendingGps = null;
        }
      }
      if (!mounted || FirebaseAuth.instance.currentUser?.uid != uid) return;

      setState(() {
        _activeTurnId = turn.turnId;
      });
      if (identical(_selectedChat, selectedChat)) _watchSelectedTranscript();
      final waiting = selectedChat.pendingGps;
      final response = await _apiService.processConversationTurn(
        turn.toRequest(
          deviceLocation: deviceLocation,
          waitingLocationText: waiting?.text,
        ),
      );
      _answeredTurnIds.add(turn.turnId);
      if (waiting != null && _hasSearchArea(response.context)) {
        await _clearGpsIntent(selectedChat, uid, chatId);
      }
    } catch (_) {
      if (!mounted) return;
      if (preparedTurn == null) {
        setState(() {
          if (createChat && selectedChat.updatedAt == null) {
            selectedChat.id = null;
          }
          if (deviceLocation == null &&
              identical(_selectedChat, selectedChat)) {
            _messageController.text = messageText;
            _messageController.selection = TextSelection.collapsed(
              offset: messageText.length,
            );
          }
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Your message was not sent. Check your internet connection and try again.',
            ),
          ),
        );
      }
    } finally {
      if (mounted) {
        setState(() {
          _activeTurnId = null;
          _sendingChat = null;
          _isSendingMessage = false;
        });
        if (identical(_selectedChat, selectedChat)) _scrollToLatestMessage();
      }
    }
  }

  /// Whether a reply for this turn is still on its way, so it must not be shown
  /// as unconfirmed. This includes the moment while a new message is being
  /// saved, before its turn ID is known.
  bool _isTurnInFlight(String turnId) =>
      turnId == _activeTurnId ||
      _answeredTurnIds.contains(turnId) ||
      (_isSendingMessage &&
          identical(_sendingChat, _selectedChat) &&
          !_earlierTurnIds.contains(turnId));

  /// Finds a saved message that never got its reply, for example because the
  /// app was closed, so the traveller can continue it.
  ConversationMessage? _pendingTurn(_ChatEntry entry) {
    if (entry.messages.length < 2 || entry.pendingEdit) return null;
    final loading = entry.messages.last;
    final traveller = entry.messages[entry.messages.length - 2];
    if (loading.type != ConversationMessageType.loading ||
        loading.turnId != traveller.turnId ||
        !traveller.isFromTraveller ||
        traveller.deliveryStatus != ConversationMessageDeliveryStatus.pending ||
        traveller.requestId == null ||
        _isTurnInFlight(traveller.turnId) ||
        traveller.contextRevision != entry.travelContext.revision) {
      return null;
    }
    return traveller;
  }

  /// Sends an unanswered message again with its original IDs, so the backend
  /// does not process it twice.
  Future<void> _continuePendingTurn(ConversationMessage traveller) async {
    final entry = _selectedChat;
    final uid = FirebaseAuth.instance.currentUser?.uid;
    final chatId = entry.id;
    if (_isSendingMessage || uid == null || chatId == null) return;
    setState(() {
      _sendingChat = entry;
      _isSendingMessage = true;
      _activeTurnId = traveller.turnId;
    });
    try {
      ConversationDeviceLocation? location;
      if (requestsCurrentGps(traveller.text, hasArea: entry.hasSearchArea)) {
        final fix = await _deviceLocation.getCurrentLocation();
        location = ConversationDeviceLocation(
          latitude: fix.latitude,
          longitude: fix.longitude,
          capturedAt: fix.timestamp,
          accuracyMetres: fix.accuracyMeters,
          approximate: fix.approximate,
        );
      }
      if (!mounted ||
          FirebaseAuth.instance.currentUser?.uid != uid ||
          !identical(_selectedChat, entry)) {
        return;
      }
      await _apiService.processConversationTurn(
        ConversationTurnRequest.newMessage(
          requestId: traveller.requestId!,
          travellerMessageId: traveller.id,
          turnId: traveller.turnId,
          travellerMessageSequence: traveller.sequence,
          expectedContextRevision: traveller.contextRevision!,
          chatId: chatId,
          text: traveller.text,
          deviceLocation: location,
          clientCreatedAt: traveller.createdAt,
        ),
      );
      _answeredTurnIds.add(traveller.turnId);
    } catch (error) {
      if (mounted && identical(_selectedChat, entry)) {
        final message = error is ApiException
            ? error.message
            : error is LocationServiceException
            ? error.message
            : 'This request could not continue. Check your internet connection and try again.';
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(message)));
      }
    } finally {
      if (mounted) {
        setState(() {
          _sendingChat = null;
          _isSendingMessage = false;
          _activeTurnId = null;
        });
      }
    }
  }

  /// Explains why a location request is waiting and offers the matching way
  /// forward, such as opening the settings.
  Widget _pendingGpsNotice(_ChatEntry entry) {
    final pending = entry.pendingGps!;
    final failure = pending.failure;
    final message =
        entry.gpsExplanation ??
        switch (failure) {
          LocationFailureReason.serviceDisabled =>
            'Device location is off. Turn it on to continue this GPS request.',
          LocationFailureReason.permissionDenied =>
            'Location permission was denied. It is required to use your current GPS location.',
          LocationFailureReason.permissionDeniedForever =>
            'Location permission is required. Allow location access in the app settings to continue.',
          LocationFailureReason.timeout =>
            'The device did not provide a location in time. Your GPS request is still saved.',
          LocationFailureReason.unavailable =>
            'Your current location could not be found. Your GPS request is still saved.',
          LocationFailureReason.approximateUnavailable =>
            'Your approximate location could not be found. Your GPS request is still saved. You can review location access in the app settings.',
          null => 'Waiting for your current device location…',
        };
    final theme = Theme.of(context);
    final waiting = failure == null;
    return _ChatStatusCard(
      leading: waiting
          ? const SizedBox.square(
              dimension: 40,
              child: Padding(
                padding: EdgeInsets.all(10),
                child: CircularProgressIndicator(strokeWidth: 2.4),
              ),
            )
          : TripIconTile(
              icon: Icons.location_off_outlined,
              size: 40,
              color: AppStatus.warning.background(theme.brightness),
              background: AppStatus.warning
                  .background(theme.brightness)
                  .withValues(alpha: .14),
            ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Semantics(
            liveRegion: true,
            child: Text(message, style: theme.textTheme.bodyMedium),
          ),
          if (failure != null)
            Wrap(
              spacing: 4,
              children: [
                TextButton.icon(
                  onPressed:
                      _gpsInProgress || _isSendingMessage || entry.pendingEdit
                      ? null
                      : () {
                          final uid = FirebaseAuth.instance.currentUser?.uid;
                          if (uid != null) {
                            unawaited(
                              _completeGps(entry, uid, requestPermission: true),
                            );
                          }
                        },
                  icon: const Icon(Icons.my_location_rounded, size: 18),
                  label: const Text('Retry'),
                ),
                if (failure == LocationFailureReason.permissionDeniedForever ||
                    failure == LocationFailureReason.approximateUnavailable)
                  TextButton.icon(
                    onPressed: () => _openGpsSettings(entry, appSettings: true),
                    icon: const Icon(Icons.settings_outlined, size: 18),
                    label: const Text('Open App Settings'),
                  ),
                if (failure == LocationFailureReason.serviceDisabled)
                  TextButton.icon(
                    onPressed: () =>
                        _openGpsSettings(entry, appSettings: false),
                    icon: const Icon(Icons.location_on_outlined, size: 18),
                    label: const Text('Open Location Settings'),
                  ),
              ],
            ),
        ],
      ),
    );
  }

  /// Copies the saved details into the chat entry unless they are older than
  /// what is shown. Messages of a chat with an unfinished edit are hidden,
  /// because they may be out of date.
  void _applySummary(_ChatEntry entry, StoredConversationSummary summary) {
    if (summary.contextRevision < entry.travelContext.revision) return;
    entry
      ..id = summary.id
      ..title = summary.title
      ..titleManuallyRenamed = summary.titleManuallyRenamed
      ..titleAutomaticallyAssigned = summary.titleAutomaticallyAssigned
      ..pendingEdit = summary.pendingEdit
      ..pinned = summary.pinned
      ..emptyDraft = summary.lastSequence < 0
      ..travelContext = summary.context
      ..nextAction = summary.nextAction
      ..requestProgress = summary.requestProgress
      ..preview = summary.lastMessageText
      ..updatedAt = summary.updatedAt;
    if (summary.pendingEdit) {
      entry.hasServerTranscript = true;
      entry.messages.clear();
    }
  }

  /// Opens a saved chat and continues any edit or location request that was
  /// left unfinished in it.
  Future<void> _openStoredChat(
    _ChatEntry entry, {
    bool closeDrawer = false,
  }) async {
    if (closeDrawer) Navigator.of(context).pop();
    final index = _chatHistory.indexOf(entry);
    if (index < 0) return;
    setState(() => _selectedChatIndex = index);
    _watchSelectedTranscript();
    final user = FirebaseAuth.instance.currentUser;
    if (entry.id != null && user != null) {
      if (entry.pendingEdit) {
        await _resumePendingEdit(entry, user.uid);
        return;
      }
      await _restoreGps(entry, user.uid);
    }
  }

  /// Follows the messages of the open chat. A chat that was just opened starts
  /// at its newest message, because the list would keep the scroll position of
  /// the previous one.
  void _watchSelectedTranscript() {
    final entry = _selectedChat;
    if (!identical(entry, _shownChat)) {
      _shownChat = entry;
      if (entry.messages.isNotEmpty) _scrollToLatestMessage();
    }
    final chatId = entry.id;
    final uid = FirebaseAuth.instance.currentUser?.uid;
    if (chatId == null || uid == null || entry.pendingEdit) {
      _transcript.stop();
      return;
    }
    /// Whether this chat and account are still the ones on screen, so a late
    /// update cannot reach another chat.
    bool isCurrent() =>
        mounted &&
        identical(_selectedChat, entry) &&
        entry.id == chatId &&
        !entry.pendingEdit &&
        FirebaseAuth.instance.currentUser?.uid == uid;

    _transcript.watch(
      uid: uid,
      chatId: chatId,
      snapshots: () =>
          _conversationStoreService.watchMessages(uid: uid, chatId: chatId),
      onSnapshot: (snapshot) {
        if (!isCurrent() ||
            (snapshot.isFromCache && entry.hasServerTranscript)) {
          return;
        }
        final scroll =
            entry.messages.isEmpty ||
            !_scrollController.hasClients ||
            _scrollController.position.extentAfter < 100;
        final messages = snapshot.orderedMessages;
        setState(() {
          entry.hasServerTranscript |= !snapshot.isFromCache;
          entry.messages
            ..clear()
            ..addAll(messages);
        });
        if (scroll) _scrollToLatestMessage();
      },
      onError: () {
        if (!isCurrent() || identical(_editingChat, entry)) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: const Text(
              'This chat could not be updated. Check your internet connection.',
            ),
            action: SnackBarAction(
              label: 'Retry',
              onPressed: () {
                if (isCurrent()) _watchSelectedTranscript();
              },
            ),
          ),
        );
      },
    );
  }

  /// Lets the traveller change a sent message and asks the backend to plan
  /// again from there. Nothing is sent if the chat changed while the
  /// dialog was open.
  Future<void> _editMessage(ConversationMessage message) async {
    final entry = _selectedChat;
    final chatId = entry.id;
    final uid = FirebaseAuth.instance.currentUser?.uid;
    if (_isSendingMessage ||
        _gpsInProgress ||
        entry.pendingEdit ||
        !message.canEdit ||
        chatId == null ||
        uid == null) {
      return;
    }
    final revision = entry.travelContext.revision;
    final replacement = await showEditConversationMessageDialog(
      context,
      message,
    );
    if (replacement == null ||
        !mounted ||
        !identical(_selectedChat, entry) ||
        FirebaseAuth.instance.currentUser?.uid != uid) {
      return;
    }
    if (_isSendingMessage ||
        _gpsInProgress ||
        entry.pendingEdit ||
        entry.travelContext.revision != revision ||
        !entry.messages.any(
          (candidate) =>
              candidate.id == message.id &&
              candidate.turnId == message.turnId &&
              candidate.text == message.text,
        )) {
      _showMessage('The conversation changed. Reopen the edit and try again.');
      return;
    }
    final requestId = _conversationStoreService.allocateEditId(uid, chatId);
    final request = ConversationTurnRequest.editMessage(
      requestId: requestId,
      chatId: chatId,
      travellerMessageId: message.id,
      turnId: 'turn_$requestId',
      travellerMessageSequence: message.sequence,
      replacementText: replacement,
      expectedContextRevision: revision,
    );
    setState(() {
      _isSendingMessage = true;
      _editingChat = entry;
    });
    try {
      await _apiService.processConversationTurn(request);
      await _clearGpsIntent(entry, uid, chatId);
    } on ApiException catch (error) {
      if (mounted && identical(_selectedChat, entry)) {
        _showMessage(error.message);
      }
    } finally {
      if (mounted) {
        setState(() {
          _isSendingMessage = false;
          _editingChat = null;
        });
        if (identical(_selectedChat, entry)) _watchSelectedTranscript();
      }
    }
  }

  /// Asks the backend to finish an edit that was interrupted. Each chat has
  /// only one such request at a time.
  Future<void> _resumePendingEdit(_ChatEntry entry, String uid) async {
    final chatId = entry.id;
    if (!entry.pendingEdit ||
        chatId == null ||
        identical(_editingChat, entry) ||
        FirebaseAuth.instance.currentUser?.uid != uid ||
        !_resumingEdits.add(chatId)) {
      return;
    }
    try {
      await _apiService.resumeConversationEdit(chatId);
      await _clearGpsIntent(entry, uid, chatId);
    } on ApiException catch (error) {
      if (mounted && identical(_selectedChat, entry)) {
        _showMessage(error.message);
      }
    } finally {
      _resumingEdits.remove(chatId);
    }
  }

  /// Forgets a waiting location request. A failure of the phone's storage is
  /// ignored, because it cannot undo what was already saved.
  Future<void> _clearGpsIntent(
    _ChatEntry entry,
    String uid,
    String chatId,
  ) async {
    try {
      await _gpsIntents.clear(uid, chatId);
    } catch (_) {
    }
    if (mounted) setState(() => entry.pendingGps = null);
  }

  /// Shows an empty chat, reusing an unused one instead of adding another.
  void _startNewChat() {
    final existingBlankIndex = _chatHistory.indexWhere(
      (entry) =>
          entry.id == null &&
          entry.messages.isEmpty &&
          !_hasMeaningfulChatTitle(entry),
    );

    setState(() {
      if (existingBlankIndex >= 0) {
        _selectedChatIndex = existingBlankIndex;
      } else {
        _chatHistory.insert(0, _ChatEntry('New Chat'));
        _selectedChatIndex = 0;
      }
    });

    _watchSelectedTranscript();
    Navigator.of(context).pop();
  }

  /// Deletes a chat on the server and then from the list. Its live connection
  /// stops first, because a deleted chat can no longer be read, which would
  /// look like lost internet.
  Future<void> _deleteChat(int index, {bool fromDrawer = false}) async {
    if (index < 0 || index >= _chatHistory.length) {
      return;
    }

    final chatEntry = _chatHistory[index];
    final chatId = chatEntry.id;

    if (chatId != null) {
      final user = FirebaseAuth.instance.currentUser;

      if (user == null) {
        if (!mounted) {
          return;
        }

        _showMessage('Unable to delete the conversation.', inDrawer: fromDrawer);
        return;
      }

      if (identical(_selectedChat, chatEntry)) _transcript.stop();
      try {
        await _apiService.deleteConversation(chatId);
      } catch (error, stackTrace) {
        logFailure('Unable to delete saved chat', error, stackTrace);

        if (!mounted) {
          return;
        }
        if (identical(_selectedChat, chatEntry)) _watchSelectedTranscript();

        _showMessage('Unable to delete the conversation.', inDrawer: fromDrawer);

        return;
      }
    }

    if (!mounted) {
      return;
    }

    final currentIndex = chatId == null
        ? _chatHistory.indexOf(chatEntry)
        : _chatHistory.indexWhere((entry) => entry.id == chatId);

    final selectedEntry = _selectedChat;
    final deletedSelectedChat = identical(selectedEntry, chatEntry);

    setState(() {
      if (currentIndex >= 0) {
        _chatHistory.removeAt(currentIndex);
      } else {
        _chatHistory.removeWhere(
          (entry) => identical(entry, chatEntry) || entry.id == chatId,
        );
      }

      if (_chatHistory.isEmpty) {
        _chatHistory.add(_ChatEntry('New Chat'));
        _selectedChatIndex = 0;
        return;
      }

      if (deletedSelectedChat) {
        _selectedChatIndex = currentIndex < _chatHistory.length
            ? currentIndex
            : _chatHistory.length - 1;
        return;
      }

      final selectedChatId = selectedEntry.id;

      if (selectedChatId != null) {
        _selectedChatIndex = _chatHistory.indexWhere(
          (entry) => entry.id == selectedChatId,
        );
      } else {
        _selectedChatIndex = _chatHistory.indexOf(selectedEntry);
      }

      if (_selectedChatIndex < 0) {
        _selectedChatIndex = 0;
      }
    });

    if (!mounted) {
      return;
    }

    _watchSelectedTranscript();
    _showSuccessMessage('Conversation deleted.', inDrawer: fromDrawer);
  }

  /// Asks for confirmation before a chat is deleted.
  Future<bool> _confirmDeleteChat(int index) async {
    if (index < 0 || index >= _chatHistory.length) return false;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        final theme = Theme.of(context);
        return AlertDialog(
          titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
          contentPadding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
          actionsPadding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
          title: TripDialogHeader(
            icon: Icons.delete_outline_rounded,
            title: 'Delete chat',
            accentColor: theme.colorScheme.error,
          ),
          content: const Text('Are you sure you want to delete this chat?'),
          actions: [
            TextButton(
              style: TextButton.styleFrom(
                foregroundColor: theme.colorScheme.onSurface,
              ),
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: theme.colorScheme.error,
                foregroundColor: theme.colorScheme.onError,
              ),
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text('Delete'),
            ),
          ],
        );
      },
    );
    return confirmed ?? false;
  }

  /// Offers to rename, pin or delete a chat and carries out the choice.
  Future<void> _showChatActionsPopup(
    int index, {
    bool fromDrawer = false,
  }) async {
    if (index < 0 || index >= _chatHistory.length) return;
    final chatEntry = _chatHistory[index];

    final result = await showDialog<String>(
      context: context,
      builder: (context) {
        final theme = Theme.of(context);
        final colorScheme = theme.colorScheme;
        return Dialog(
          insetPadding: const EdgeInsets.symmetric(
            horizontal: 20,
            vertical: 24,
          ),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 380),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(22, 24, 22, 18),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const TripDialogHeader(
                    icon: Icons.chat_bubble_outline_rounded,
                    title: 'Chat actions',
                  ),
                  const SizedBox(height: 14),
                  Text(
                    'Choose what you want to do with this conversation.',
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: colorScheme.onSurfaceVariant,
                    ),
                  ),
                  const SizedBox(height: 14),
                  _DialogActionTile(
                    icon: Icons.edit_outlined,
                    label: 'Rename',
                    onTap: () => Navigator.of(context).pop('rename'),
                  ),
                  const SizedBox(height: 8),
                  _DialogActionTile(
                    icon: chatEntry.pinned
                        ? Icons.push_pin_rounded
                        : Icons.push_pin_outlined,
                    label: chatEntry.pinned ? 'Unpin' : 'Pin',
                    onTap: () => Navigator.of(
                      context,
                    ).pop(chatEntry.pinned ? 'unpin' : 'pin'),
                  ),
                  const SizedBox(height: 8),
                  _DialogActionTile(
                    icon: Icons.delete_outline,
                    label: 'Delete',
                    destructive: true,
                    onTap: () => Navigator.of(context).pop('delete'),
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );

    if (result == null) return;
    switch (result) {
      case 'rename':
        _renameChat(index, fromDrawer: fromDrawer);
        break;
      case 'pin':
      case 'unpin':
        _pinChat(index, fromDrawer: fromDrawer);
        break;
      case 'delete':
        if (await _confirmDeleteChat(index)) {
          await _deleteChat(index, fromDrawer: fromDrawer);
        }
        break;
    }
  }

  /// Pins or unpins a chat at once and puts it back if saving fails.
  Future<void> _pinChat(int index, {bool fromDrawer = false}) async {
    if (index < 0 || index >= _chatHistory.length) {
      return;
    }

    final chatEntry = _chatHistory[index];
    final previousPinnedValue = chatEntry.pinned;
    final newPinnedValue = !previousPinnedValue;
    final selectedChatId = _selectedChat.id;
    final selectedChatEntry = _selectedChat;

    /// Moves pinned chats to the top while keeping the same chat open.
    void updateLocalPinnedValue(bool pinned) {
      if (!mounted) {
        return;
      }

      setState(() {
        chatEntry.pinned = pinned;

        _chatHistory.sort((first, second) {
          if (first.pinned && !second.pinned) {
            return -1;
          }

          if (!first.pinned && second.pinned) {
            return 1;
          }

          return 0;
        });

        if (selectedChatId != null) {
          _selectedChatIndex = _chatHistory.indexWhere(
            (entry) => entry.id == selectedChatId,
          );
        } else {
          _selectedChatIndex = _chatHistory.indexOf(selectedChatEntry);
        }

        if (_selectedChatIndex < 0) {
          _selectedChatIndex = 0;
        }
      });
    }

    updateLocalPinnedValue(newPinnedValue);

    final chatId = chatEntry.id;

    if (chatId == null) {
      return;
    }

    final user = FirebaseAuth.instance.currentUser;

    if (user == null) {
      updateLocalPinnedValue(previousPinnedValue);
      return;
    }

    try {
      await _conversationStoreService.setChatPinned(
        uid: user.uid,
        chatId: chatId,
        pinned: newPinnedValue,
      );
    } catch (error, stackTrace) {
      logFailure('Unable to update chat pin', error, stackTrace);

      updateLocalPinnedValue(previousPinnedValue);

      if (!mounted) {
        return;
      }

      _showMessage('Unable to update the conversation pin.', inDrawer: fromDrawer);
      return;
    }

    if (!mounted) {
      return;
    }

    _showSuccessMessage(
      newPinnedValue ? 'Conversation pinned.' : 'Conversation unpinned.',
      inDrawer: fromDrawer,
    );
  }

  /// Asks for a new chat name and saves it. The old name returns
  /// if saving fails.
  Future<void> _renameChat(int index, {bool fromDrawer = false}) async {
    if (index < 0 || index >= _chatHistory.length) {
      return;
    }

    final chatEntry = _chatHistory[index];
    final controller = TextEditingController(text: chatEntry.title);

    final newTitle = await showDialog<String?>(
      context: context,
      builder: (context) {
        final theme = Theme.of(context);
        final colorScheme = theme.colorScheme;
        String? problem;
        return StatefulBuilder(
          builder: (context, setDialogState) {
            /// Closes the dialog with a valid name, or shows the naming rule.
            void save() {
              final title = validChatTitle(controller.text);
              if (title == null) {
                setDialogState(() => problem = chatTitleRule);
              } else {
                Navigator.of(context).pop(title);
              }
            }

            return Dialog(
              insetPadding: const EdgeInsets.symmetric(
                horizontal: 20,
                vertical: 24,
              ),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 380),
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(22, 24, 22, 18),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const TripDialogHeader(
                        icon: Icons.edit_outlined,
                        title: 'Rename chat',
                      ),
                      const SizedBox(height: 14),
                      Text(
                        'Give this conversation a clearer name.',
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: colorScheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: 16),
                      TextField(
                        controller: controller,
                        autofocus: true,
                        textInputAction: TextInputAction.done,
                        inputFormatters: [
                          LengthLimitingTextInputFormatter(100),
                        ],
                        onChanged: (_) {
                          if (problem != null) {
                            setDialogState(() => problem = null);
                          }
                        },
                        onSubmitted: (_) => save(),
                        decoration: InputDecoration(
                          hintText: 'Chat name',
                          errorText: problem,
                          prefixIcon: const Icon(
                            Icons.chat_bubble_outline_rounded,
                          ),
                        ),
                      ),
                      const SizedBox(height: 18),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.end,
                        children: [
                          TextButton(
                            style: TextButton.styleFrom(
                              foregroundColor: theme.colorScheme.onSurface,
                            ),
                            onPressed: () => Navigator.of(context).pop(),
                            child: const Text('Cancel'),
                          ),
                          const SizedBox(width: 8),
                          FilledButton(
                            onPressed: save,
                            child: const Text('Save'),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            );
          },
        );
      },
    );

    if (newTitle == null || !mounted) return;

    final previousTitle = chatEntry.title;

    setState(() {
      chatEntry.title = newTitle;
    });

    final chatId = chatEntry.id;

    if (chatId == null) {
      return;
    }

    final user = FirebaseAuth.instance.currentUser;

    if (user == null) {
      setState(() {
        chatEntry.title = previousTitle;
      });

      return;
    }

    try {
      await _conversationStoreService.updateChatTitle(
        uid: user.uid,
        chatId: chatId,
        title: newTitle,
      );

      if (!mounted) {
        return;
      }

      _showSuccessMessage('Conversation renamed.', inDrawer: fromDrawer);
    } catch (error, stackTrace) {
      logFailure('Unable to rename saved chat', error, stackTrace);

      if (!mounted) {
        return;
      }

      setState(() {
        chatEntry.title = previousTitle;
      });

      _showMessage('Unable to rename the conversation.', inDrawer: fromDrawer);
    }
  }

  /// Shows a short message at the bottom of the page. An open side menu would
  /// cover it, so the menu shows its own copy instead.
  void _showSnackBar(
    String message,
    AppStatus status,
    IconData icon, {
    Duration duration = const Duration(seconds: 4),
    bool inDrawer = false,
  }) {
    if (!mounted) {
      return;
    }

    if (!inDrawer) {
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(
          tripStatusSnackBar(
            context,
            message: message,
            status: status,
            icon: icon,
            duration: duration,
          ),
        );
      return;
    }

    _drawerFeedbackTimer?.cancel();

    setState(() {
      _drawerFeedbackMessage = message;
      _drawerFeedbackStatus = status;
      _drawerFeedbackIcon = icon;
    });

    _drawerFeedbackTimer = Timer(duration, () {
      if (!mounted) {
        return;
      }

      setState(() {
        _drawerFeedbackMessage = null;
      });
    });
  }

  /// Shows an error message.
  void _showMessage(String message, {bool inDrawer = false}) {
    _showSnackBar(
      message,
      AppStatus.error,
      Icons.error_outline_rounded,
      inDrawer: inDrawer,
    );
  }

  /// Shows a message that something worked.
  void _showSuccessMessage(String message, {bool inDrawer = false}) {
    _showSnackBar(
      message,
      AppStatus.success,
      Icons.check_circle_outline_rounded,
      duration: const Duration(seconds: 3),
      inDrawer: inDrawer,
    );
  }

  /// One or two letters for the avatar, taken from the name or else from
  /// the email address.
  String get _profileInitials {
    final user = FirebaseAuth.instance.currentUser;
    final name = user?.displayName?.trim();
    if (name != null && name.isNotEmpty) {
      final parts = name.split(RegExp(r'\s+')).where((part) => part.isNotEmpty);
      if (parts.length >= 2) {
        return '${parts.first[0]}${parts.last[0]}'.toUpperCase();
      }
      return parts.first.substring(0, 1).toUpperCase();
    }

    final email = user?.email?.trim() ?? '';
    if (email.isNotEmpty) {
      return email[0].toUpperCase();
    }

    return 'U';
  }

  /// The traveller's first name for the greeting, if the account has a name.
  String? get _firstName {
    final name = FirebaseAuth.instance.currentUser?.displayName?.trim();
    if (name == null || name.isEmpty) return null;
    return name.split(RegExp(r'\s+')).first;
  }

  /// Draws the round avatar with the traveller's initials and chosen colour.
  Widget _buildAvatar(ThemeData theme, double size) {
    return SizedBox.square(
      dimension: size,
      child: ProfileAvatarBackground(
        uid: FirebaseAuth.instance.currentUser?.uid,
        child: Center(
          child: Text(
            _profileInitials,
            style: theme.textTheme.labelLarge?.copyWith(
              color: theme.colorScheme.onSurface,
              fontWeight: FontWeight.w800,
            ),
          ),
        ),
      ),
    );
  }

  /// What a screen reader says after a message is sent: that the reply is being
  /// prepared, then the reply itself. An itinerary is only named, because it is
  /// too long to read out in full.
  String get _replyAnnouncement {
    final message = _selectedMessages.lastOrNull;
    if (message == null ||
        message.isFromTraveller ||
        !_isTurnInFlight(message.turnId)) {
      return '';
    }
    return switch (message.type) {
      ConversationMessageType.loading => 'Thinking...',
      ConversationMessageType.itinerary => 'Itinerary',
      _ => message.displayText,
    };
  }

  /// Builds one message with its bubble, badge, place cards and actions.
  /// The text is its own element for screen readers, so they read it as
  /// well as the badge.
  Widget _buildMessage(
    ConversationMessage message,
    ThemeData theme,
    double screenWidth,
  ) {
    final colorScheme = theme.colorScheme;
    final fromTraveller = message.isFromTraveller;
    final activeLoading =
        message.type == ConversationMessageType.loading &&
        _isTurnInFlight(message.turnId);
    final showText =
        !activeLoading && shouldRenderConversationMessageText(message);
    final textColor = fromTraveller
        ? AppTheme.onTravellerBubble(colorScheme)
        : colorScheme.onSurface;
    final mutedColor = fromTraveller
        ? textColor.withValues(alpha: .9)
        : colorScheme.onSurfaceVariant;
    final badge = fromTraveller || !showText
        ? null
        : _messageTypeBadge(message.type);
    final accentStatus = switch (message.type) {
      ConversationMessageType.warning => AppStatus.warning,
      ConversationMessageType.error => AppStatus.error,
      _ => null,
    };
    final widthFactor = message.hasRecommendationGroups ? 0.94 : 0.80;
    final maxWidth = screenWidth * widthFactor - (fromTraveller ? 0 : 38);

    final content = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (badge case (final label, final icon, final tone)) ...[
          Semantics(
            container: true,
            child: TripTag(label: label, icon: icon, tone: tone, dense: true),
          ),
          const SizedBox(height: 8),
        ],
        if (fromTraveller && message.isEdited)
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(Icons.edit_outlined, size: 13, color: mutedColor),
                const SizedBox(width: 4),
                Text(
                  'Edited',
                  style: theme.textTheme.labelSmall?.copyWith(
                    color: mutedColor,
                  ),
                ),
              ],
            ),
          ),
        if (activeLoading)
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              _TypingDots(color: colorScheme.secondary),
              const SizedBox(width: 10),
              Text(
                'Thinking...',
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: colorScheme.onSurfaceVariant,
                  fontStyle: FontStyle.italic,
                ),
              ),
            ],
          )
        else if (showText &&
            !fromTraveller &&
            message.type == ConversationMessageType.itinerary)
          ItineraryTextView(text: message.displayText)
        else if (showText)
          Semantics(
            container: true,
            child: Text(
              message.type == ConversationMessageType.loading
                  ? 'No response has been confirmed. Reopen this chat to check for a result.'
                  : message.displayText,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: textColor,
                height: 1.5,
              ),
            ),
          ),
        if (message.hasRecommendationGroups)
          for (final group in message.recommendationGroups)
            RecommendationGroupView(
              group: group,
              selectedPlaceIds: _selectedChat.travelContext.requestGroups
                  .where((entry) => entry.id == group.requestGroupId)
                  .expand((entry) => entry.selectedPlaceIds)
                  .toSet(),
            ),
        if (ItineraryNavigation.currentPlan(
              message,
              _selectedChat.travelContext.revision,
            )
            case final plan?
            when _canOfferNavigation(message)) ...[
          if (plan['travelMode'] == 'wheelchair')
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    Icons.accessible_rounded,
                    size: 18,
                    color: colorScheme.onSurfaceVariant,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'This wheelchair route stays in Trip Logic. Google Maps handoff does not support this travel mode.',
                      style: theme.textTheme.bodySmall,
                    ),
                  ),
                ],
              ),
            )
          else if (ItineraryNavigation.legs(plan).isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 14),
              child: FilledButton.icon(
                onPressed: () => _openItineraryNavigation(message, plan),
                icon: const Icon(Icons.navigation_rounded, size: 20),
                label: const Text('Open in Google Maps'),
              ),
            ),
        ],
        if (message.data['tripForecast'] case final List places
            when places.isNotEmpty)
          _TripForecastDetails(places: places),
        if (message.hasFailed ||
            (message.isFromTraveller &&
                message.deliveryStatus ==
                    ConversationMessageDeliveryStatus.pending &&
                !_isTurnInFlight(message.turnId))) ...[
          const SizedBox(height: 8),
          TripTag(
            label: message.hasFailed ? 'Not delivered' : 'Response unconfirmed',
            icon: message.hasFailed
                ? Icons.error_outline_rounded
                : Icons.schedule_rounded,
            tone: message.hasFailed ? TripTagTone.error : TripTagTone.warning,
            dense: true,
          ),
        ],
      ],
    );

    final bubble = Container(
      constraints: BoxConstraints(maxWidth: maxWidth),
      margin: const EdgeInsets.only(bottom: 12),
      padding: EdgeInsets.fromLTRB(
        16,
        12,
        16,
        message.hasRecommendationGroups ? 16 : 12,
      ),
      decoration: BoxDecoration(
        color: fromTraveller
            ? AppTheme.travellerBubble(colorScheme)
            : AppTheme.card(colorScheme),
        borderRadius: BorderRadius.only(
          topLeft: Radius.circular(fromTraveller ? 22 : 8),
          topRight: const Radius.circular(22),
          bottomLeft: const Radius.circular(22),
          bottomRight: Radius.circular(fromTraveller ? 8 : 22),
        ),
        border: fromTraveller
            ? null
            : Border.all(
                color:
                    accentStatus
                        ?.background(theme.brightness)
                        .withValues(alpha: .55) ??
                    AppTheme.subtleBorder(colorScheme),
              ),
        boxShadow: fromTraveller
            ? null
            : AppTheme.softShadow(colorScheme, strength: .45),
      ),
      child: content,
    );

    return Align(
      key: ValueKey(message.id),
      alignment: fromTraveller ? Alignment.centerRight : Alignment.centerLeft,
      child: TravellerMessageActions(
        onEdit:
            message.canEdit &&
                !_isSendingMessage &&
                !_gpsInProgress &&
                !_selectedChat.pendingEdit
            ? () => _editMessage(message)
            : null,
        child: fromTraveller
            ? bubble
            : Row(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const _AssistantAvatar(),
                  const SizedBox(width: 8),
                  Flexible(child: bubble),
                ],
              ),
      ),
    );
  }

  /// Builds the chat page with the side menu, messages and text box. The menu
  /// is built only when it opens, Android is told about it so Back closes it
  /// first, and typing redraws only the send button.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final statusBarTop = MediaQuery.paddingOf(context).top;
    final screenWidth = MediaQuery.sizeOf(context).width;
    final messagesTopPadding = statusBarTop + 86.0;
    final user = FirebaseAuth.instance.currentUser;
    final displayName = user?.displayName?.trim();
    final showWelcome =
        _selectedMessages.isEmpty && _selectedChat.id == null;

    /// Builds a small heading for a part of the side menu.
    Widget drawerSectionLabel(String label) => Padding(
      padding: const EdgeInsets.fromLTRB(24, 14, 24, 6),
      child: Text(
        label.toUpperCase(),
        style: theme.textTheme.labelSmall?.copyWith(
          color: colorScheme.onSurfaceVariant,
          letterSpacing: 1.1,
        ),
      ),
    );

    /// Builds a chat in the side menu. A tap opens it and a long press
    /// shows its actions.
    Widget buildDrawerChatTile(_ChatEntry chatEntry) {
      final actualIndex = _chatHistory.indexOf(chatEntry);
      final selected = actualIndex == _selectedChatIndex;
      final preview = chatEntry.preview.trim();
      final foreground = selected
          ? colorScheme.onPrimary
          : colorScheme.onSurfaceVariant;

      return Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 3),
        child: Material(
          color: selected ? colorScheme.primary : AppColors.transparent,
          borderRadius: AppRadii.mediumAll,
          clipBehavior: Clip.antiAlias,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onLongPressStart: (_) {
              _showChatActionsPopup(actualIndex, fromDrawer: true);
            },
            child: ListTile(
              selected: selected,
              selectedColor: colorScheme.onPrimary,
              leading: Icon(
                chatEntry.pinned
                    ? Icons.push_pin_rounded
                    : Icons.chat_bubble_outline_rounded,
                size: 20,
                color: foreground,
              ),
              minLeadingWidth: 20,
              horizontalTitleGap: 12,
              title: Text(
                chatEntry.displayTitle,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
              subtitle: preview.isEmpty
                  ? null
                  : Text(
                      preview,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: selected
                            ? colorScheme.onPrimary.withValues(alpha: .9)
                            : colorScheme.onSurfaceVariant,
                      ),
                    ),
              trailing: IconButton(
                tooltip: 'Chat actions',
                icon: Icon(Icons.more_horiz_rounded, color: foreground),
                onPressed: () =>
                    _showChatActionsPopup(actualIndex, fromDrawer: true),
              ),
              onTap: () {
                _openStoredChat(chatEntry, closeDrawer: true);
              },
              contentPadding: const EdgeInsets.only(left: 14, right: 4),
              shape: const RoundedRectangleBorder(
                borderRadius: AppRadii.mediumAll,
              ),
            ),
          ),
        ),
      );
    }

    return Scaffold(
      backgroundColor: colorScheme.surface,
      key: _scaffoldKey,
      onDrawerChanged: SystemNavigator.setFrameworkHandlesBack,
      drawer: Builder(
        builder: (context) {
          final visibleDrawerChats = _chatHistory
              .where((entry) => entry.id != null || _hasMeaningfulChatTitle(entry))
              .toList();

          final pinnedDrawerChats = visibleDrawerChats
              .where((entry) => entry.pinned)
              .toList();

          final recentDrawerChats = visibleDrawerChats
              .where((entry) => !entry.pinned)
              .toList();

          return Drawer(
            width: (screenWidth * .86).clamp(0.0, 340.0),
            shape: const RoundedRectangleBorder(
              borderRadius: BorderRadius.horizontal(
                right: Radius.circular(AppRadii.extraLarge),
              ),
            ),
            backgroundColor: colorScheme.surface,
            child: SafeArea(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Padding(
                    padding: const EdgeInsets.fromLTRB(20, 18, 16, 16),
                    child: Row(
                      children: [
                        const TripBrandMark(size: 44),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Text(
                            'Trip Logic',
                            style: theme.textTheme.headlineSmall,
                          ),
                        ),
                        TripCircleButton(
                          icon: Icons.search_rounded,
                          tooltip: 'Search chats',
                          onPressed: _openSearch,
                        ),
                      ],
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 16),
                    child: FilledButton.icon(
                      style: FilledButton.styleFrom(
                        backgroundColor: AppTheme.accent,
                        foregroundColor: AppTheme.onAccent,
                        minimumSize: const Size.fromHeight(52),
                      ),
                      onPressed: _startNewChat,
                      icon: const Icon(Icons.add_rounded, size: 22),
                      label: const Text('New chat'),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Expanded(
                    child: ListView(
                      padding: const EdgeInsets.only(bottom: 8),
                      children: [
                        if (pinnedDrawerChats.isNotEmpty) ...[
                          drawerSectionLabel('Pinned'),
                          ...pinnedDrawerChats.map(buildDrawerChatTile),
                          const SizedBox(height: 6),
                        ],
                        drawerSectionLabel('Recents'),
                        if (recentDrawerChats.isEmpty)
                          Padding(
                            padding: const EdgeInsets.fromLTRB(24, 4, 24, 14),
                            child: Text(
                              'No recent chats yet',
                              style: theme.textTheme.bodySmall,
                            ),
                          )
                        else
                          ...recentDrawerChats.map(buildDrawerChatTile),
                      ],
                    ),
                  ),
                  if (_drawerFeedbackMessage != null)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                      child: TripStatusBanner(
                        message: _drawerFeedbackMessage!,
                        status: _drawerFeedbackStatus ?? AppStatus.success,
                        icon: _drawerFeedbackIcon ?? Icons.info_outline_rounded,
                      ),
                    ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                    child: TripCard(
                      padding: const EdgeInsets.fromLTRB(12, 12, 10, 12),
                      radius: AppRadii.large,
                      onTap: _openProfile,
                      child: Row(
                        children: [
                          _buildAvatar(theme, 42),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  displayName != null && displayName.isNotEmpty
                                      ? displayName
                                      : 'Your profile',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: theme.textTheme.titleSmall,
                                ),
                                if (user?.email case final email?
                                    when email.isNotEmpty)
                                  Text(
                                    email,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: theme.textTheme.bodySmall,
                                  ),
                              ],
                            ),
                          ),
                          Icon(
                            Icons.chevron_right_rounded,
                            color: colorScheme.onSurfaceVariant,
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: _chatOverlayStyle(colorScheme),
        child: Stack(
          fit: StackFit.expand,
          children: [
            SafeArea(
              top: false,
              child: Column(
                children: [
                  Expanded(
                    child: showWelcome
                        ? _EmptyChatWelcome(
                            topPadding: messagesTopPadding,
                            firstName: _firstName,
                          )
                        : ListView.builder(
                            controller: _scrollController,
                            physics: const _ConversationScrollPhysics(),
                            padding: EdgeInsets.fromLTRB(
                              14,
                              messagesTopPadding,
                              14,
                              8,
                            ),
                            itemCount: _selectedMessages.length,
                            findChildIndexCallback: (key) {
                              final id = (key as ValueKey<String>).value;
                              final index = _selectedMessages.indexWhere(
                                (message) => message.id == id,
                              );
                              return index < 0 ? null : index;
                            },
                            itemBuilder: (_, index) => _buildMessage(
                              _selectedMessages[index],
                              theme,
                              screenWidth,
                            ),
                          ),
                  ),
                  if (_selectedChat.pendingEdit ||
                      identical(_editingChat, _selectedChat))
                    _ChatStatusCard(
                      leading: const SizedBox.square(
                        dimension: 40,
                        child: Padding(
                          padding: EdgeInsets.all(10),
                          child: CircularProgressIndicator(strokeWidth: 2.4),
                        ),
                      ),
                      trailing:
                          _selectedChat.pendingEdit && _editingChat == null
                          ? TextButton(
                              onPressed: () {
                                final uid =
                                    FirebaseAuth.instance.currentUser?.uid;
                                if (uid != null) {
                                  unawaited(
                                    _resumePendingEdit(_selectedChat, uid),
                                  );
                                }
                              },
                              child: const Text('Finish saving'),
                            )
                          : null,
                      child: Semantics(
                        liveRegion: true,
                        child: Text(
                          'Saving conversation edit…',
                          style: theme.textTheme.bodyMedium,
                        ),
                      ),
                    ),
                  if (_selectedChat.pendingGps != null)
                    _pendingGpsNotice(_selectedChat),
                  if (_pendingTurn(_selectedChat) case final pending?
                      when !_isSendingMessage)
                    _ChatStatusCard(
                      leading: const TripIconTile(
                        icon: Icons.history_rounded,
                        size: 40,
                      ),
                      trailing: TextButton(
                        onPressed: () => _continuePendingTurn(pending),
                        child: const Text('Resume request'),
                      ),
                      child: Semantics(
                        liveRegion: true,
                        child: Text(
                          'An earlier request is awaiting a result.',
                          style: theme.textTheme.bodyMedium,
                        ),
                      ),
                    )
                  else if (_selectedChat.messages.isNotEmpty &&
                      _selectedChat.messages.last.type !=
                          ConversationMessageType.loading)
                    if (_conversationStep(_selectedChat) case final hint?)
                      _NextStepHint(hint: hint),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(14, 10, 14, 14),
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        color: AppTheme.fieldSurface(colorScheme),
                        borderRadius: AppRadii.pillAll,
                        border: Border.all(
                          color: AppTheme.subtleBorder(colorScheme),
                        ),
                        boxShadow: AppTheme.softShadow(colorScheme),
                      ),
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(20, 6, 6, 6),
                        child: Row(
                          children: [
                            Expanded(
                              child: TextField(
                                controller: _messageController,
                                style: theme.textTheme.bodyMedium,
                                textInputAction: TextInputAction.send,
                                onSubmitted: (_) => _handleSendPressed(),
                                decoration: const InputDecoration(
                                  hintText: 'Type a message...',
                                  filled: false,
                                  border: InputBorder.none,
                                  enabledBorder: InputBorder.none,
                                  focusedBorder: InputBorder.none,
                                  disabledBorder: InputBorder.none,
                                  errorBorder: InputBorder.none,
                                  focusedErrorBorder: InputBorder.none,
                                  isDense: true,
                                  contentPadding: EdgeInsets.symmetric(
                                    vertical: 12,
                                  ),
                                ),
                              ),
                            ),
                            const SizedBox(width: 8),
                            ListenableBuilder(
                              listenable: _messageController,
                              builder: (context, _) => AnimatedContainer(
                                duration: const Duration(milliseconds: 200),
                                height: 48,
                                width: 48,
                                decoration: BoxDecoration(
                                  color: _canSendMessage
                                      ? AppTheme.accent
                                      : colorScheme.surfaceContainerHigh,
                                  shape: BoxShape.circle,
                                ),
                                child: IconButton(
                                  tooltip: 'Send message',
                                  icon: const Icon(
                                    Icons.arrow_upward_rounded,
                                    size: 22,
                                  ),
                                  color: AppTheme.onAccent,
                                  onPressed: _canSendMessage
                                      ? _handleSendPressed
                                      : null,
                                  padding: EdgeInsets.zero,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
            Positioned(
              right: 0,
              bottom: 0,
              child: _Announcement(_replyAnnouncement),
            ),
            Positioned(
              top: 0,
              left: 0,
              right: 0,
              child: Stack(
                children: [
                  Positioned.fill(
                    child: IgnorePointer(
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          gradient: LinearGradient(
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                            stops: const [0, .5, .72, 1],
                            colors: [
                              colorScheme.surface,
                              colorScheme.surface,
                              colorScheme.surface.withValues(alpha: .94),
                              colorScheme.surface.withValues(alpha: 0),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
                  Padding(
                    padding: EdgeInsets.fromLTRB(16, statusBarTop + 10, 16, 22),
                    child: Row(
                      children: [
                        TripCircleButton(
                          icon: Icons.menu_rounded,
                          tooltip: 'Open chats',
                          onPressed: _openMenu,
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.center,
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Text(
                                _selectedChat.title,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                textAlign: TextAlign.center,
                                style: theme.textTheme.titleLarge?.copyWith(
                                  fontSize: 18,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(width: 12),
                        TripCircleButton(
                          icon: Icons.more_vert_rounded,
                          tooltip: 'Chat actions',
                          onPressed: () =>
                              _showChatActionsPopup(_selectedChatIndex),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Chooses the label and icon for special messages. Plain text has none.
(String, IconData, TripTagTone)? _messageTypeBadge(
  ConversationMessageType type,
) => switch (type) {
  ConversationMessageType.confirmation => (
    'Trip summary',
    Icons.fact_check_outlined,
    TripTagTone.accent,
  ),
  ConversationMessageType.itinerary => (
    'Itinerary',
    Icons.route_rounded,
    TripTagTone.accent,
  ),
  ConversationMessageType.warning => (
    'Warning',
    Icons.warning_amber_rounded,
    TripTagTone.warning,
  ),
  ConversationMessageType.error => (
    'Error',
    Icons.error_outline_rounded,
    TripTagTone.error,
  ),
  _ => null,
};

class _AssistantAvatar extends StatelessWidget {
  const _AssistantAvatar();

  /// Draws the assistant's icon next to its messages. Screen readers skip it,
  /// because it adds no information.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final dark = colors.brightness == Brightness.dark;
    return ExcludeSemantics(
      child: Container(
        width: 30,
        height: 30,
        margin: const EdgeInsets.only(top: 2),
        decoration: BoxDecoration(
          color: dark ? AppTheme.accent : colors.primary,
          shape: BoxShape.circle,
        ),
        child: Icon(
          Icons.auto_awesome_rounded,
          size: 16,
          color: dark ? AppTheme.onAccent : colors.onPrimary,
        ),
      ),
    );
  }
}

class _TypingDots extends StatefulWidget {
  const _TypingDots({required this.color});

  final Color color;

  /// Creates the state that runs the dot animation.
  @override
  State<_TypingDots> createState() => _TypingDotsState();
}

class _TypingDotsState extends State<_TypingDots>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1100),
  );

  /// Runs the animation unless the phone is set to reduce motion.
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.disableAnimationsOf(context)) {
      _controller.stop();
    } else if (!_controller.isAnimating) {
      _controller.repeat();
    }
  }

  /// Stops the animation when the reply has arrived.
  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  /// Draws three dots that fade one after another while a reply is prepared.
  @override
  Widget build(BuildContext context) {
    return ExcludeSemantics(
      child: AnimatedBuilder(
        animation: _controller,
        builder: (context, _) => Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            for (var index = 0; index < 3; index++)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 2),
                child: Opacity(
                  opacity: _dotOpacity(index),
                  child: Container(
                    width: 7,
                    height: 7,
                    decoration: BoxDecoration(
                      color: widget.color,
                      shape: BoxShape.circle,
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  /// Works out how visible a dot is now. Each dot follows the one before it
  /// with a small delay.
  double _dotOpacity(int index) {
    final phase = (_controller.value - index * .18) % 1.0;
    final wave = (math.sin(phase * 2 * math.pi) + 1) / 2;
    return .3 + .7 * wave;
  }
}

class _ConversationScrollPhysics extends ScrollPhysics {
  const _ConversationScrollPhysics({super.parent});

  /// Combines these rules with the scrolling style of the platform.
  @override
  _ConversationScrollPhysics applyTo(ScrollPhysics? ancestor) =>
      _ConversationScrollPhysics(parent: buildParent(ancestor));

  /// Stops at the end of the conversation when it is nearer than the list had
  /// estimated, instead of showing empty space below the last message.
  @override
  double adjustPositionForNewDimensions({
    required ScrollMetrics oldPosition,
    required ScrollMetrics newPosition,
    required bool isScrolling,
    required double velocity,
  }) => math.min(
    super.adjustPositionForNewDimensions(
      oldPosition: oldPosition,
      newPosition: newPosition,
      isScrolling: isScrolling,
      velocity: velocity,
    ),
    newPosition.maxScrollExtent,
  );
}

class _Announcement extends StatefulWidget {
  const _Announcement(this.text);

  final String text;

  /// Creates the state that holds the text being announced.
  @override
  State<_Announcement> createState() => _AnnouncementState();
}

class _AnnouncementState extends State<_Announcement> {
  String _text = '';
  Timer? _timer;

  /// Announces new text once, then clears it after two seconds. Text that stays
  /// would be read again after every dialog.
  @override
  void didUpdateWidget(_Announcement oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.text == oldWidget.text) return;
    _text = widget.text;
    _timer?.cancel();
    _timer = Timer(
      const Duration(seconds: 2),
      () => setState(() => _text = ''),
    );
  }

  /// Cancels the timer when the chat page closes.
  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  /// Builds an invisible live region that is always on screen, because a new
  /// message in a long chat can start outside the visible part and is not
  /// read out there.
  @override
  Widget build(BuildContext context) => Semantics(
    container: true,
    liveRegion: true,
    label: _text,
    child: const SizedBox.square(dimension: 1),
  );
}

class _ChatStatusCard extends StatelessWidget {
  const _ChatStatusCard({
    required this.leading,
    required this.child,
    this.trailing,
  });

  final Widget leading;
  final Widget child;
  final Widget? trailing;

  /// Builds the card for a chat status, such as waiting for the location, with
  /// an optional action.
  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 6, 14, 0),
      child: TripCard(
        padding: const EdgeInsets.fromLTRB(12, 10, 8, 10),
        radius: AppRadii.large,
        child: Row(
          children: [
            leading,
            const SizedBox(width: 12),
            Expanded(child: child),
            if (trailing != null) ...[const SizedBox(width: 6), trailing!],
          ],
        ),
      ),
    );
  }
}

class _NextStepHint extends StatelessWidget {
  const _NextStepHint({required this.hint});

  final String hint;

  /// Builds the hint that tells the traveller what to do next.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final dark = theme.brightness == Brightness.dark;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
      child: Align(
        child: Container(
          padding: const EdgeInsets.fromLTRB(12, 7, 14, 7),
          decoration: BoxDecoration(
            color: dark ? colors.primaryContainer : colors.surfaceContainerHigh,
            borderRadius: AppRadii.pillAll,
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                Icons.tips_and_updates_outlined,
                size: 16,
                color: dark ? colors.onPrimaryContainer : AppColors.forestInk,
              ),
              const SizedBox(width: 7),
              Flexible(
                child: Text(
                  hint,
                  textAlign: TextAlign.center,
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: dark
                        ? colors.onPrimaryContainer
                        : AppColors.forestInk,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _EmptyChatWelcome extends StatelessWidget {
  const _EmptyChatWelcome({required this.topPadding, required this.firstName});

  final double topPadding;
  final String? firstName;

  /// Greets the traveller in an empty chat, by first name when it is known.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;

    return LayoutBuilder(
      builder: (_, constraints) => SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(32, topPadding, 32, 16),
        child: ConstrainedBox(
          constraints: BoxConstraints(
            minHeight: (constraints.maxHeight - topPadding - 16).clamp(
              0.0,
              double.infinity,
            ),
          ),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 340),
              child: Padding(
                padding: const EdgeInsets.only(bottom: 56),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const TripBrandMark(size: 60),
                    const SizedBox(height: 24),
                    Text(
                      firstName == null ? 'Hi there' : 'Hi, $firstName',
                      textAlign: TextAlign.center,
                      style: theme.textTheme.titleSmall?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text.rich(
                      TextSpan(
                        children: [
                          const TextSpan(text: 'Where to next in\n'),
                          TextSpan(
                            text: 'Sri Lanka?',
                            style: TextStyle(
                              color: AppTheme.brandText(colors),
                            ),
                          ),
                        ],
                      ),
                      textAlign: TextAlign.center,
                      style: theme.textTheme.headlineLarge,
                    ),
                    const SizedBox(height: 14),
                    Text(
                      'Tell me about your trip and I will plan the rest.',
                      textAlign: TextAlign.center,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _DialogActionTile extends StatelessWidget {
  const _DialogActionTile({
    required this.icon,
    required this.label,
    required this.onTap,
    this.destructive = false,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final bool destructive;

  /// Builds one action in the chat menu. Deleting is shown in the error colour.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final accent = destructive ? colors.error : null;
    return Material(
      color: AppTheme.controlSurface(colors),
      borderRadius: AppRadii.mediumAll,
      clipBehavior: Clip.antiAlias,
      child: ListTile(
        leading: TripIconTile(
          icon: icon,
          size: 38,
          color: accent,
          background: accent?.withValues(alpha: .12) ?? AppTheme.card(colors),
        ),
        title: Text(
          label,
          style: theme.textTheme.titleSmall?.copyWith(
            color: accent ?? colors.onSurface,
          ),
        ),
        trailing: Icon(
          Icons.chevron_right_rounded,
          color: colors.onSurfaceVariant,
        ),
        onTap: onTap,
      ),
    );
  }
}

class _TripForecastDetails extends StatelessWidget {
  const _TripForecastDetails({required this.places});

  final List places;

  /// Builds an expandable list with the forecast for each place and day
  /// of the trip.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: AppTheme.controlSurface(colors),
          borderRadius: AppRadii.mediumAll,
        ),
        child: Theme(
          data: theme.copyWith(dividerColor: AppColors.transparent),
          child: ExpansionTile(
            tilePadding: const EdgeInsets.symmetric(horizontal: 12),
            childrenPadding: const EdgeInsets.fromLTRB(14, 0, 14, 12),
            leading: const TripIconTile(
              icon: Icons.wb_sunny_outlined,
              size: 34,
              color: AppTheme.onAccent,
              background: AppTheme.accent,
            ),
            title: Text(
              'Daily forecast details',
              style: theme.textTheme.titleSmall,
            ),
            expandedCrossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final place in places)
                if (place case {
                  'name': final String name,
                  'days': final List days,
                }) ...[
                  Padding(
                    padding: const EdgeInsets.only(top: 6, bottom: 4),
                    child: Text(name, style: theme.textTheme.titleSmall),
                  ),
                  for (final day in days)
                    if (day case {'date': final String date})
                      Padding(
                        padding: const EdgeInsets.only(bottom: 4),
                        child: Text(
                          '$date: ${forecastDescription(day) ?? 'Forecast details unavailable'}',
                          style: theme.textTheme.bodySmall,
                        ),
                      ),
                ],
            ],
          ),
        ),
      ),
    );
  }
}

/// Chooses the hint for the next step. There is none while an edit or a
/// location request is unfinished.
String? _conversationStep(_ChatEntry entry) {
  if (entry.pendingEdit || entry.pendingGps != null) return null;
  if (entry.requestProgress == 'failed') {
    return 'Review the last request and send a new message.';
  }
  return switch (entry.nextAction) {
    ConversationNextAction.askQuestion =>
      'Reply to the latest question to continue.',
    ConversationNextAction.requestConfirmation =>
      'Review the summary and confirm it when ready.',
    ConversationNextAction.requestPreferenceReuse =>
      'Say whether to use your saved travel preferences for this trip.',
    ConversationNextAction.requestPlaceSelection =>
      'Choose the places you want from the saved recommendations.',
    ConversationNextAction.requestItinerary =>
      'Keep choosing places or ask to build the itinerary.',
    ConversationNextAction.resolveRouteWarning =>
      'Review the route warning before continuing.',
    ConversationNextAction.askModifyOrNewTrip =>
      'Keep this itinerary, change it, or start a new trip.',
    ConversationNextAction.none => null,
  };
}

class SavedChatSearchEntry {
  const SavedChatSearchEntry(this.id, this.title, this.preview, this.updatedAt);

  final String id;
  final String title;
  final String preview;
  final DateTime? updatedAt;
}

class ChatSearchPage extends StatefulWidget {
  const ChatSearchPage({
    super.key,
    required this.chatHistory,
    required this.selectedChatId,
  });

  final List<SavedChatSearchEntry> chatHistory;
  final String? selectedChatId;

  /// Creates the state that holds the search text.
  @override
  State<ChatSearchPage> createState() => _ChatSearchPageState();
}

class _ChatSearchPageState extends State<ChatSearchPage> {
  late final TextEditingController _searchController;
  String _query = '';

  /// Prepares the search box.
  @override
  void initState() {
    super.initState();
    _searchController = TextEditingController();
  }

  /// Releases the search box when the page closes.
  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  /// The chats whose name contains the search text, or all chats before
  /// anything is typed.
  List<SavedChatSearchEntry> get _filteredChats {
    if (_query.isEmpty) {
      return widget.chatHistory;
    }

    return widget.chatHistory
        .where(
          (chat) =>
              chat.title.toLowerCase().contains(_query.trim().toLowerCase()),
        )
        .toList();
  }

  /// Filters the list again as the traveller types.
  void _updateQuery(String query) {
    setState(() {
      _query = query;
    });
  }

  /// Builds the search page. Tapping a chat closes the page and returns its ID.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Search chats'),
        leadingWidth: 72,
        leading: Navigator.of(context).canPop()
            ? Padding(
                padding: const EdgeInsets.only(left: 16),
                child: Center(
                  child: TripCircleButton(
                    icon: Icons.arrow_back_ios_new_rounded,
                    iconSize: 17,
                    size: 44,
                    tooltip: 'Back',
                    onPressed: () => Navigator.of(context).maybePop(),
                  ),
                ),
              )
            : null,
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 6, 16, 14),
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: AppTheme.fieldSurface(colors),
                borderRadius: AppRadii.pillAll,
                border: Border.all(color: AppTheme.subtleBorder(colors)),
                boxShadow: AppTheme.softShadow(colors, strength: .6),
              ),
              child: SizedBox(
                height: 58,
                child: Padding(
                  padding: const EdgeInsets.only(left: 18, right: 10),
                  child: Row(
                    children: [
                      Icon(Icons.search_rounded, color: colors.onSurfaceVariant),
                      const SizedBox(width: 6),
                      Expanded(
                        child: TextField(
                          controller: _searchController,
                          onChanged: _updateQuery,
                          autofocus: true,
                          style: theme.textTheme.bodyMedium,
                          decoration: const InputDecoration(
                            hintText: 'Search chats',
                            filled: false,
                            border: InputBorder.none,
                            enabledBorder: InputBorder.none,
                            focusedBorder: InputBorder.none,
                            isDense: true,
                            contentPadding: EdgeInsets.symmetric(
                              horizontal: 10,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          Expanded(
            child: _filteredChats.isEmpty
                ? Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const TripIconTile(
                          icon: Icons.search_off_rounded,
                          size: 56,
                        ),
                        const SizedBox(height: 14),
                        Text(
                          'No chats found',
                          style: theme.textTheme.titleMedium,
                        ),
                      ],
                    ),
                  )
                : ListView.builder(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
                    itemCount: _filteredChats.length,
                    itemBuilder: (context, index) {
                      final chat = _filteredChats[index];
                      final selected = chat.id == widget.selectedChatId;
                      final duplicate = widget.chatHistory.any(
                        (other) =>
                            other.id != chat.id &&
                            other.title.toLowerCase() ==
                                chat.title.toLowerCase(),
                      );
                      final updated = chat.updatedAt;
                      final timeLabel = updated == null
                          ? ''
                          : MaterialLocalizations.of(
                              context,
                            ).formatShortDate(updated.toLocal());
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 4),
                        child: Material(
                          color: selected
                              ? Color.alphaBlend(
                                  colors.primary.withValues(alpha: .10),
                                  AppTheme.card(colors),
                                )
                              : AppTheme.card(colors),
                          shape: RoundedRectangleBorder(
                            borderRadius: AppRadii.mediumAll,
                            side: BorderSide(
                              color: selected
                                  ? AppTheme.brandText(colors)
                                  : AppTheme.subtleBorder(colors),
                            ),
                          ),
                          clipBehavior: Clip.antiAlias,
                          child: ListTile(
                            key: ValueKey(chat.id),
                            contentPadding: const EdgeInsets.symmetric(
                              horizontal: 14,
                              vertical: 4,
                            ),
                            leading: const TripIconTile(
                              icon: Icons.chat_bubble_outline_rounded,
                              size: 40,
                            ),
                            title: Text(chat.title),
                            subtitle: duplicate
                                ? Text(
                                    [chat.preview, timeLabel, 'Chat ${chat.id}']
                                        .where((value) => value.isNotEmpty)
                                        .join(' · '),
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                  )
                                : null,
                            trailing: selected
                                ? Icon(
                                    Icons.check_circle_rounded,
                                    color: AppTheme.brandText(colors),
                                  )
                                : null,
                            onTap: () => Navigator.of(context).pop(chat.id),
                          ),
                        ),
                      );
                    },
                  ),
          ),
        ],
      ),
    );
  }
}

/// Matches the phone's status and navigation bars to the light or dark theme.
SystemUiOverlayStyle _chatOverlayStyle(ColorScheme colors) {
  final dark = colors.brightness == Brightness.dark;
  return SystemUiOverlayStyle(
    statusBarColor: AppColors.transparent,
    statusBarBrightness: dark ? Brightness.dark : Brightness.light,
    statusBarIconBrightness: dark ? Brightness.light : Brightness.dark,
    systemNavigationBarColor: colors.surface,
    systemNavigationBarIconBrightness: dark
        ? Brightness.light
        : Brightness.dark,
    systemNavigationBarDividerColor: AppColors.transparent,
  );
}
