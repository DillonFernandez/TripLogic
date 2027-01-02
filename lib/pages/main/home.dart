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
import 'package:trip_logic/theme/city_photos.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/assistant_message.dart';
import 'package:trip_logic/widgets/auth_shell.dart' show noTransitionRoute;
import 'package:trip_logic/widgets/edit_conversation_message_dialog.dart';
import 'package:trip_logic/widgets/exit_guard.dart';
import 'package:trip_logic/widgets/location_request_view.dart';
import 'package:trip_logic/widgets/place_photo.dart';
import 'package:trip_logic/widgets/profile_avatar_background.dart';
import 'package:trip_logic/widgets/shared_choices_dialogs.dart';
import 'package:trip_logic/widgets/trip_dialog.dart';
import 'package:trip_logic/widgets/trip_fields.dart';
import 'package:trip_logic/widgets/trip_spots.dart';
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
  String? unsentText;
  bool pinned;
  bool titleManuallyRenamed = false;
  bool titleAutomaticallyAssigned = false;
  bool pendingEdit = false;

  bool emptyDraft = false;
  final List<ConversationMessage> messages;

  /// The name for the chat list. A chat that only waits for the phone's
  /// location says so until it is renamed.
  String get displayTitle =>
      emptyDraft && !titleManuallyRenamed ? 'Waiting for your location' : title;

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
  String? _deletingOpenChatId;
  late final ApiService _apiService;
  late final ConversationStoreService _conversationStoreService;
  final _gpsIntents = GpsChatIntentStore();
  final _deviceLocation = const DeviceLocationService();
  bool _gpsInProgress = false;
  StreamSubscription<List<StoredConversationSummary>>? _chatSubscription;
  final _transcript = OpenConversationTranscript();
  bool _isSendingMessage = false;
  bool _askingAboutTrip = false;
  String? _activeTurnId;
  _ChatEntry? _sendingChat;

  Set<String> _earlierTurnIds = {};

  final Set<String> _answeredTurnIds = {};
  _ChatEntry? _editingChat;
  _ChatEntry? _shownChat;
  final List<_ChatEntry> _previousChats = [];
  final _resumingEdits = <String>{};
  late final AppLifecycleListener _appLifecycle;
  late final ScrollController _scrollController;
  late final TextEditingController _messageController;
  final _messageFocus = FocusNode();
  Timer? _drawerFeedbackTimer;
  String? _drawerFeedbackMessage;
  AppStatus? _drawerFeedbackStatus;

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
    _messageFocus.dispose();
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
          DateTime.now().difference(chat.updatedAt) < const Duration(days: 1) &&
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
      newSelectedIndex =
          currentlySelectedId != null &&
              currentlySelectedId == _deletingOpenChatId
          ? _blankChatIndex(mergedEntries)
          : 0;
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
    final id = await Navigator.push<String>(
      context,
      noTransitionRoute<String>(const ProfilePage()),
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
                  entry.travelContext.photo,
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
      showTripMessage(context, 'Please sign in before sending a message.');

      return;
    }

    final messageText = _messageController.text.trim();
    if (messageText.runes.length > 4000) {
      showTripMessage(
        context,
        'Your message is too long. Use 4,000 characters or fewer.',
      );
      return;
    }
    final selectedChat = _selectedChat;
    if (requestsCurrentGps(messageText, hasArea: selectedChat.hasSearchArea)) {
      await _requestGps(selectedChat, user.uid, messageText);
      return;
    }
    await _sendConversationMessage(selectedChat, user.uid, messageText);
  }

  /// Saves a request that needs the phone's location before asking for it, so
  /// it survives if Android closes the app. A new chat gets its ID early, so
  /// the chat list keeps it. The ID also stays after a timeout, because the
  /// phone still saves the chat once it is online.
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
        } on TimeoutException {
          rethrow;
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
        showTripMessage(
          context,
          'Your request was not sent. Check your internet connection and try again.',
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
        deviceLocation: fix,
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
    } catch (_) {}
    if (mounted && !opened && identical(_selectedChat, entry)) {
      showTripMessage(context, 'Unable to open settings.');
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
    if (legs.isEmpty) return;
    final chosen = await showDialog<MapsLeg>(
      context: context,
      builder: (context) => TripDialog(
        photo: TripPhoto.hillTrain,
        icon: TripIcons.map,
        title: 'Ready to open Google Maps?',
        message: ItineraryNavigation.explanation(plan),
        child: Column(
          children: [
            for (final (index, leg) in legs.indexed) ...[
              if (index > 0) const SizedBox(height: 10),
              TripPopupRow(
                icon: TripIcons.navigateFill,
                iconColor: AppColors.primary,
                label: 'Open ${leg.label}',
                onTap: () => Navigator.pop(context, leg),
              ),
            ],
          ],
        ),
      ),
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
      } else {
        unawaited(_askAboutTrip(entry, uid, chatId));
      }
    } catch (_) {
      error = 'Unable to verify and open this itinerary in Google Maps.';
    }
    if (mounted && error != null) {
      showTripMessage(context, error);
    }
  }

  /// Asks the questions the server still has about a settled trip. It waits for
  /// the traveller to come back from Google Maps and never interrupts another
  /// chat or page. A failure is only logged, because the trip does not need it.
  Future<void> _askAboutTrip(
    _ChatEntry entry,
    String uid,
    String chatId,
  ) async {
    if (_askingAboutTrip) return;
    _askingAboutTrip = true;

    /// Whether the same trip is still on screen.
    bool isCurrent() =>
        mounted &&
        identical(entry, _selectedChat) &&
        FirebaseAuth.instance.currentUser?.uid == uid &&
        (ModalRoute.of(context)?.isCurrent ?? false) &&
        !(_scaffoldKey.currentState?.isDrawerOpen ?? false);

    try {
      await Future<void>.delayed(const Duration(milliseconds: 1500));
      while (mounted &&
          WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
        await Future<void>.delayed(const Duration(milliseconds: 500));
      }
      if (!isCurrent()) return;
      var question = await _apiService.loadTripQuestion(uid, chatId);
      if (question == 'share' && mounted && isCurrent()) {
        _messageFocus.unfocus();
        final agreed = await askToShareChoices(context);
        try {
          await _apiService.answerSharing(uid, chatId, agreed);
        } catch (_) {
          if (mounted && agreed) {
            showTripMessage(
              context,
              'Your answer was not saved. You can turn on Share my choices in Travel preferences.',
            );
          }
          rethrow;
        }
        if (!agreed) return;
        question = await _apiService.loadTripQuestion(uid, chatId);
      }
      if (question == 'rate' && mounted && isCurrent()) {
        _messageFocus.unfocus();
        final rating = await askAboutPlaces(context);
        await _apiService.rateTrip(uid, chatId, rating);
      }
    } catch (error) {
      logFailure('Unable to ask about the trip', error);
    } finally {
      _askingAboutTrip = false;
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
      if (response.assistantMessages.any(
        (message) => message.data['planKept'] == true,
      )) {
        unawaited(_askAboutTrip(selectedChat, uid, chatId));
      }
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
          if (deviceLocation == null) {
            selectedChat.unsentText = messageText;
            if (identical(_selectedChat, selectedChat)) {
              _restoreUnsentText(selectedChat);
            }
          }
        });
        showTripMessage(
          context,
          'Your message was not sent. Check your internet connection and try again.',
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

  /// Puts a message that could not be sent back into the message box, above
  /// anything typed since.
  void _restoreUnsentText(_ChatEntry entry) {
    final unsent = entry.unsentText;
    if (unsent == null) return;
    final typed = _messageController.text;
    entry.unsentText = null;
    _useIdea(typed.trim().isEmpty ? unsent : '$unsent\n$typed');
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
        location = await _deviceLocation.getCurrentLocation();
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
        showTripMessage(context, message);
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
  Widget _pendingGpsNotice(_ChatEntry entry, {required bool compact}) =>
      LocationRequestView(
        compact: compact,
        failure: entry.pendingGps!.failure,
        notSaved: entry.gpsExplanation,
        onRetry: _gpsInProgress || _isSendingMessage || entry.pendingEdit
            ? null
            : () {
                final uid = FirebaseAuth.instance.currentUser?.uid;
                if (uid != null) {
                  unawaited(_completeGps(entry, uid, requestPermission: true));
                }
              },
        onAppSettings: () => _openGpsSettings(entry, appSettings: true),
        onLocationSettings: () => _openGpsSettings(entry, appSettings: false),
      );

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
    bool remember = true,
  }) async {
    if (closeDrawer) Navigator.of(context).pop();
    final index = _chatHistory.indexOf(entry);
    if (index < 0) return;
    if (remember && !identical(entry, _selectedChat)) {
      _previousChats.add(_selectedChat);
    }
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
  /// the previous one. It also gets back its unsent text if the box is empty.
  void _watchSelectedTranscript() {
    final entry = _selectedChat;
    if (!identical(entry, _shownChat)) {
      _shownChat = entry;
      if (entry.messages.isNotEmpty) _scrollToLatestMessage();
      if (_messageController.text.trim().isEmpty) _restoreUnsentText(entry);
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
        showTripMessage(
          context,
          'This chat could not be updated. Check your internet connection.',
          action: SnackBarAction(
            label: 'Retry',
            onPressed: () {
              if (isCurrent()) _watchSelectedTranscript();
            },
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
    } catch (_) {}
    if (mounted) setState(() => entry.pendingGps = null);
  }

  /// The position of an unused chat in the list, which is added when there is
  /// none.
  int _blankChatIndex(List<_ChatEntry> chats) {
    final index = chats.indexWhere(
      (entry) =>
          entry.id == null &&
          entry.messages.isEmpty &&
          !_hasMeaningfulChatTitle(entry),
    );
    if (index >= 0) return index;
    chats.insert(0, _ChatEntry('New Chat'));
    return 0;
  }

  /// Shows an empty chat, reusing an unused one instead of adding another.
  void _startNewChat() {
    final previous = _selectedChat;
    _showBlankChat();
    if (!identical(previous, _selectedChat)) _previousChats.add(previous);
    Navigator.of(context).pop();
  }

  /// Opens the New Chat screen.
  void _showBlankChat() {
    setState(() => _selectedChatIndex = _blankChatIndex(_chatHistory));
    _watchSelectedTranscript();
  }

  /// Handles Back on this page. It closes the side menu, returns to the chat
  /// that was open before, or returns to the New Chat screen. It says no only
  /// on the New Chat screen with nothing left to return to.
  bool _goBack() {
    final scaffold = _scaffoldKey.currentState;
    if (scaffold?.isDrawerOpen ?? false) {
      scaffold!.closeDrawer();
      return true;
    }
    while (_previousChats.isNotEmpty) {
      final entry = _previousChats.removeLast();
      if (!identical(entry, _selectedChat) && _chatHistory.contains(entry)) {
        unawaited(_openStoredChat(entry, remember: false));
        return true;
      }
    }
    if (_selectedMessages.isEmpty && _selectedChat.id == null) return false;
    _showBlankChat();
    return true;
  }

  /// Deletes a chat on the server and then from the list. A new chat opens when
  /// the deleted one was open. Its live connection stops first, because a
  /// deleted chat can no longer be read, which would look like lost internet.
  Future<void> _deleteChat(
    _ChatEntry chatEntry, {
    bool fromDrawer = false,
  }) async {
    if (!_chatHistory.contains(chatEntry)) {
      return;
    }

    final chatId = chatEntry.id;

    if (chatId != null) {
      final user = FirebaseAuth.instance.currentUser;

      if (user == null) {
        if (!mounted) {
          return;
        }

        _showMessage(
          'Unable to delete the conversation.',
          inDrawer: fromDrawer,
        );
        return;
      }

      if (identical(_selectedChat, chatEntry)) {
        _transcript.stop();
        _deletingOpenChatId = chatId;
      }
      try {
        await _apiService.deleteConversation(chatId);
      } catch (error, stackTrace) {
        logFailure('Unable to delete saved chat', error, stackTrace);
        if (_deletingOpenChatId == chatId) _deletingOpenChatId = null;

        if (!mounted) {
          return;
        }
        if (identical(_selectedChat, chatEntry)) _watchSelectedTranscript();

        _showMessage(
          'Unable to delete the conversation.',
          inDrawer: fromDrawer,
        );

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

      if (_chatHistory.isEmpty || deletedSelectedChat) {
        _selectedChatIndex = _blankChatIndex(_chatHistory);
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
  Future<bool> _confirmDeleteChat() => confirmTripAction(
    context,
    photo: TripPhoto.surf,
    icon: TripIcons.delete,
    title: 'Delete chat',
    message: 'Are you sure you want to delete this chat?',
    actionLabel: 'Delete',
  );

  /// Offers to rename, pin or delete a chat and carries out the choice. The
  /// list can change order while a dialog is open, so the choice goes to the
  /// chat itself and not to its position.
  Future<void> _showChatActionsPopup(
    int index, {
    bool fromDrawer = false,
  }) async {
    if (index < 0 || index >= _chatHistory.length) return;
    final chatEntry = _chatHistory[index];

    final result = await showDialog<String>(
      context: context,
      builder: (context) => TripDialog(
        photo: TripPhoto.angurukaramulla,
        icon: TripIcons.chat,
        title: 'Chat actions',
        message: 'Choose what you want to do with this conversation.',
        child: IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _DialogActionTile(
                icon: TripIcons.edit,
                label: 'Rename',
                onTap: () => Navigator.of(context).pop('rename'),
              ),
              const SizedBox(width: 10),
              _DialogActionTile(
                icon: chatEntry.pinned ? TripIcons.unpin : TripIcons.pin,
                label: chatEntry.pinned ? 'Unpin' : 'Pin',
                onTap: () => Navigator.of(
                  context,
                ).pop(chatEntry.pinned ? 'unpin' : 'pin'),
              ),
              const SizedBox(width: 10),
              _DialogActionTile(
                icon: TripIcons.delete,
                label: 'Delete',
                destructive: true,
                onTap: () => Navigator.of(context).pop('delete'),
              ),
            ],
          ),
        ),
      ),
    );

    if (result == null) return;
    switch (result) {
      case 'rename':
        _renameChat(chatEntry, fromDrawer: fromDrawer);
        break;
      case 'pin':
      case 'unpin':
        _pinChat(chatEntry, fromDrawer: fromDrawer);
        break;
      case 'delete':
        if (await _confirmDeleteChat()) {
          await _deleteChat(chatEntry, fromDrawer: fromDrawer);
        }
        break;
    }
  }

  /// Pins or unpins a chat at once and puts it back if saving fails.
  Future<void> _pinChat(_ChatEntry chatEntry, {bool fromDrawer = false}) async {
    if (!_chatHistory.contains(chatEntry)) {
      return;
    }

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

      _showMessage(
        'Unable to update the conversation pin.',
        inDrawer: fromDrawer,
      );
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
  Future<void> _renameChat(
    _ChatEntry chatEntry, {
    bool fromDrawer = false,
  }) async {
    if (!_chatHistory.contains(chatEntry)) {
      return;
    }

    final controller = TextEditingController(text: chatEntry.title);

    final newTitle = await showDialog<String?>(
      context: context,
      builder: (context) {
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

            return TripDialog(
              photo: TripPhoto.monastery,
              icon: TripIcons.edit,
              title: 'Rename chat',
              message: 'Give this conversation a clearer name.',
              actionLabel: 'Save',
              onAction: save,
              child: TripFieldGroup(
                onPopup: true,
                children: [
                  TripField(
                    label: 'Chat name',
                    controller: controller,
                    textInputAction: TextInputAction.done,
                    inputFormatters: [LengthLimitingTextInputFormatter(100)],
                    errorText: problem,
                    onChanged: (_) {
                      if (problem != null) {
                        setDialogState(() => problem = null);
                      }
                    },
                    onSubmitted: (_) => save(),
                  ),
                ],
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
    AppStatus status, {
    Duration duration = const Duration(seconds: 4),
    bool inDrawer = false,
  }) {
    if (!mounted) {
      return;
    }

    if (!inDrawer) {
      showTripMessage(context, message, status: status, duration: duration);
      return;
    }

    _drawerFeedbackTimer?.cancel();

    setState(() {
      _drawerFeedbackMessage = message;
      _drawerFeedbackStatus = status;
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
    _showSnackBar(message, AppStatus.error, inDrawer: inDrawer);
  }

  /// Shows a message that something worked.
  void _showSuccessMessage(String message, {bool inDrawer = false}) {
    _showSnackBar(
      message,
      AppStatus.success,
      duration: const Duration(seconds: 3),
      inDrawer: inDrawer,
    );
  }

  /// The traveller's first name for the greeting, if the account has a name.
  String? get _firstName {
    final name = FirebaseAuth.instance.currentUser?.displayName?.trim();
    if (name == null || name.isEmpty) return null;
    return name.split(RegExp(r'\s+')).first;
  }

  /// Draws the round avatar with the traveller's initials and chosen colour.
  Widget _buildAvatar(ThemeData theme, double size) {
    final user = FirebaseAuth.instance.currentUser;
    return SizedBox.square(
      dimension: size,
      child: ProfileAvatarBackground(
        uid: user?.uid,
        child: Center(
          child: Text(
            profileInitials(user?.displayName, user?.email),
            style: theme.textTheme.labelLarge?.copyWith(
              color: user == null ? null : AppColors.white,
              fontWeight: FontWeight.w600,
              fontSize: size * .34,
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

  /// Builds the button or note about opening an itinerary in Google Maps.
  Widget? _buildNavigation(ConversationMessage message) {
    final plan = ItineraryNavigation.currentPlan(
      message,
      _selectedChat.travelContext.revision,
    );
    if (plan == null || !_canOfferNavigation(message)) return null;
    if (ItineraryNavigation.isWheelchairRoute(plan)) {
      return TripCard(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Icon(TripIcons.wheelchair, size: 22),
            const SizedBox(width: 14),
            Expanded(
              child: Text(
                'This wheelchair route stays in Trip Logic. Google Maps handoff does not support this travel mode.',
                style: Theme.of(context).textTheme.bodyMedium,
              ),
            ),
          ],
        ),
      );
    }
    if (ItineraryNavigation.legs(plan).isEmpty) return null;
    return FilledButton.icon(
      style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(54)),
      onPressed: () => _openItineraryNavigation(message, plan),
      icon: const Icon(TripIcons.navigateFill),
      label: const Text('Open in Google Maps'),
    );
  }

  /// Builds one message with its cards and actions. The text is its own
  /// element for screen readers, so they read it as well as its status.
  Widget _buildMessage(
    ConversationMessage message,
    Map<String, TripSpot> spots,
  ) {
    final theme = Theme.of(context);
    final colors = TripColors.of(context);
    final showText = shouldRenderConversationMessageText(message);

    if (!message.isFromTraveller) {
      final loading = message.type == ConversationMessageType.loading;
      return Padding(
        key: ValueKey(message.id),
        padding: const EdgeInsets.only(bottom: 22),
        child: loading && _isTurnInFlight(message.turnId)
            ? Row(
                children: [
                  const _ThinkingArc(),
                  const SizedBox(width: 12),
                  Text(
                    'Thinking...',
                    style: theme.textTheme.bodyLarge?.copyWith(
                      color: colors.secondaryText,
                    ),
                  ),
                ],
              )
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  AssistantMessageView(
                    message: message,
                    text: loading
                        ? 'No response has been confirmed. Reopen this chat to check for a result.'
                        : message.displayText,
                    showText: showText,
                    spots: spots,
                    photo: _selectedChat.travelContext.photo,
                    selectedPlaceIds: (group) => _selectedChat
                        .travelContext
                        .requestGroups
                        .where((entry) => entry.id == group.requestGroupId)
                        .expand((entry) => entry.selectedPlaceIds)
                        .toSet(),
                    navigation: _buildNavigation(message),
                  ),
                  if (message.hasFailed) const _DeliveryNote(failed: true),
                ],
              ),
      );
    }

    final unconfirmed =
        message.deliveryStatus == ConversationMessageDeliveryStatus.pending &&
        !_isTurnInFlight(message.turnId);
    return Container(
      key: ValueKey(message.id),
      width: double.infinity,
      padding: const EdgeInsets.only(bottom: 22),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          FractionallySizedBox(
            widthFactor: .78,
            alignment: Alignment.centerRight,
            child: Align(
              alignment: Alignment.centerRight,
              child: TravellerMessageActions(
                text: message.displayText,
                onEdit:
                    message.canEdit &&
                        !_isSendingMessage &&
                        !_gpsInProgress &&
                        !_selectedChat.pendingEdit
                    ? () => _editMessage(message)
                    : null,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: colors.messageTint,
                    borderRadius: const BorderRadius.only(
                      topLeft: Radius.circular(22),
                      topRight: Radius.circular(22),
                      bottomLeft: Radius.circular(22),
                      bottomRight: Radius.circular(6),
                    ),
                  ),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 17,
                      vertical: 11,
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (message.isEdited)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 3),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(
                                  TripIcons.edit,
                                  size: 13,
                                  color: colors.secondaryText,
                                ),
                                const SizedBox(width: 5),
                                Text(
                                  'Edited',
                                  style: theme.textTheme.labelSmall,
                                ),
                              ],
                            ),
                          ),
                        Semantics(
                          container: true,
                          child: Text(
                            message.displayText,
                            style: theme.textTheme.bodyLarge,
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
          if (message.hasFailed || unconfirmed)
            _DeliveryNote(failed: message.hasFailed),
        ],
      ),
    );
  }

  /// The space above the first message, which shows the photo of the trip. A
  /// chat with only a few lines of text leaves more room for it.
  double get _headerSpace {
    final messages = _selectedMessages;
    final rich = messages.any(
      (message) =>
          message.hasRecommendationGroups ||
          message.type == ConversationMessageType.itinerary ||
          message.type == ConversationMessageType.confirmation ||
          message.type == ConversationMessageType.warning ||
          message.displayText.length > 220,
    );
    if (rich || messages.length > 4) return 160;
    return messages.length > 2 ? 262 : 308;
  }

  /// Fills the message box with an idea, which the traveller can still change
  /// before sending it. The keyboard stays closed until the box is tapped.
  void _useIdea(String text) {
    _messageController.value = TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
  }

  /// Builds the side menu with the saved chats and the profile.
  Widget _buildDrawer(BuildContext context) {
    final theme = Theme.of(context);
    final user = FirebaseAuth.instance.currentUser;
    final displayName = user?.displayName?.trim();
    final top = MediaQuery.paddingOf(context).top;
    final visible = _chatHistory
        .where((entry) => entry.id != null || _hasMeaningfulChatTitle(entry))
        .toList();
    final pinned = visible.where((entry) => entry.pinned).toList();
    final recent = visible.where((entry) => !entry.pinned).toList();

    /// Builds a small heading for a part of the side menu.
    Widget sectionLabel(String label) => Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 6),
      child: Semantics(
        header: true,
        child: Text(
          label,
          style: theme.textTheme.bodySmall?.copyWith(fontSize: 14),
        ),
      ),
    );

    return Drawer(
      width: (MediaQuery.sizeOf(context).width * .86).clamp(0.0, 356.0),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.horizontal(right: Radius.circular(36)),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            height: top + 214,
            child: Stack(
              children: [
                const Positioned.fill(
                  bottom: 6,
                  child: TripHeadlinePhoto(
                    TripPhoto.temple,
                    alignment: Alignment(.2, 0),
                  ),
                ),
                const Positioned.fill(child: TripPhotoFade(from: .62)),
                Positioned(
                  left: 20,
                  right: 14,
                  top: top + 14,
                  child: Row(
                    children: [
                      const TripBrandMark(size: 38),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Text(
                          'Trip Logic',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.headlineSmall,
                        ),
                      ),
                      TripCircleButton(
                        icon: TripIcons.search,
                        tooltip: 'Search chats',
                        style: TripCircleStyle.glass,
                        onPressed: _openSearch,
                      ),
                    ],
                  ),
                ),
                Positioned(
                  left: 16,
                  right: 16,
                  bottom: 0,
                  child: FilledButton.icon(
                    style: FilledButton.styleFrom(
                      minimumSize: const Size.fromHeight(52),
                    ),
                    onPressed: _startNewChat,
                    icon: const Icon(TripIcons.add),
                    label: const Text('New chat'),
                  ),
                ),
              ],
            ),
          ),
          Expanded(
            child: visible.isEmpty
                ? Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      sectionLabel('Recents'),
                      const Expanded(
                        child: Center(
                          child: SingleChildScrollView(
                            child: TripEmptyState(
                              icon: TripIcons.chat,
                              title: 'No recent chats yet',
                            ),
                          ),
                        ),
                      ),
                    ],
                  )
                : ListView(
                    padding: const EdgeInsets.only(bottom: 12),
                    children: [
                      if (pinned.isNotEmpty) ...[
                        sectionLabel('Pinned'),
                        for (final entry in pinned) _buildDrawerChat(entry),
                      ],
                      sectionLabel('Recents'),
                      if (recent.isEmpty)
                        Padding(
                          padding: const EdgeInsets.fromLTRB(20, 4, 20, 14),
                          child: Text(
                            'No recent chats yet',
                            style: theme.textTheme.bodySmall,
                          ),
                        )
                      else
                        for (final entry in recent) _buildDrawerChat(entry),
                    ],
                  ),
          ),
          if (_drawerFeedbackMessage != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
              child: TripStatusBanner(
                message: _drawerFeedbackMessage!,
                status: _drawerFeedbackStatus ?? AppStatus.success,
              ),
            ),
          const Divider(indent: 16, endIndent: 16),
          Semantics(
            button: true,
            child: InkWell(
              onTap: _openProfile,
              child: SafeArea(
                top: false,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(20, 12, 20, 12),
                  child: Row(
                    children: [
                      _buildAvatar(theme, 42),
                      const SizedBox(width: 13),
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
                      const TripChevron(),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// Builds a chat in the side menu. A tap opens it and a long press shows its
  /// actions.
  Widget _buildDrawerChat(_ChatEntry entry) {
    final colors = TripColors.of(context);
    final index = _chatHistory.indexOf(entry);
    final selected = index == _selectedChatIndex;
    final preview = entry.preview.trim();

    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 10),
      child: Material(
        color: selected ? colors.messageTint : AppColors.transparent,
        borderRadius: AppRadii.fieldAll,
        clipBehavior: Clip.antiAlias,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onLongPressStart: (_) =>
              _showChatActionsPopup(index, fromDrawer: true),
          child: ListTile(
            selected: selected,
            selectedColor: colors.text,
            minTileHeight: 68,
            minVerticalPadding: 8,
            horizontalTitleGap: 13,
            contentPadding: const EdgeInsets.only(left: 10),
            leading: TripThumbnail(child: ChatPhoto(entry.travelContext.photo)),
            title: Row(
              children: [
                Flexible(
                  child: Text(
                    entry.displayTitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                if (entry.pinned) ...[
                  const SizedBox(width: 7),
                  Icon(
                    TripIcons.pinFill,
                    size: 13,
                    color: colors.secondaryText,
                    semanticLabel: 'Pinned',
                  ),
                ],
              ],
            ),
            subtitle: preview.isEmpty
                ? null
                : Text(preview, maxLines: 1, overflow: TextOverflow.ellipsis),
            trailing: IconButton(
              tooltip: 'Chat actions',
              icon: const Icon(TripIcons.more, size: 20),
              onPressed: () => _showChatActionsPopup(index, fromDrawer: true),
            ),
            onTap: () => _openStoredChat(entry, closeDrawer: true),
          ),
        ),
      ),
    );
  }

  /// Builds the cards above the message box about unfinished requests, or the
  /// hint for the next step.
  List<Widget> _buildStatus() {
    final entry = _selectedChat;
    final pending = _isSendingMessage ? null : _pendingTurn(entry);
    return [
      if (entry.pendingEdit || identical(_editingChat, entry))
        _ChatStatusCard(
          leading: const TripSpinner(size: 22),
          text: 'Saving conversation edit…',
          actionLabel: 'Finish saving',
          onAction: entry.pendingEdit && _editingChat == null
              ? () {
                  final uid = FirebaseAuth.instance.currentUser?.uid;
                  if (uid != null) unawaited(_resumePendingEdit(entry, uid));
                }
              : null,
        ),
      if (entry.pendingGps != null && entry.messages.isNotEmpty)
        _pendingGpsNotice(entry, compact: true),
      if (pending != null)
        _ChatStatusCard(
          leading: const Icon(TripIcons.history, size: 22),
          text: 'An earlier request is awaiting a result.',
          actionIcon: TripIcons.reset,
          actionLabel: 'Resume request',
          onAction: () => _continuePendingTurn(pending),
        )
      else if (entry.messages.isNotEmpty &&
          entry.messages.last.type != ConversationMessageType.loading)
        if (_conversationStep(entry) case final hint?)
          Padding(
            padding: const EdgeInsets.fromLTRB(28, 8, 28, 0),
            child: Text(
              hint,
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
    ];
  }

  /// Builds the chat page with the side menu, messages and text box. The menu
  /// is built only when it opens, Android is told about it so Back closes it
  /// first, and typing redraws only the send button. The New Chat screen shows
  /// the profile button, and a long press on its title opens the chat actions.
  /// With gesture navigation the left edge belongs to Back, not to the menu.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = TripColors.of(context);
    final top = MediaQuery.paddingOf(context).top;
    final entry = _selectedChat;
    final locating = entry.pendingGps != null && _selectedMessages.isEmpty;
    final welcome = _selectedMessages.isEmpty && entry.id == null;
    final spots = tripSpots(_selectedMessages);
    final headerSpace = _headerSpace;
    final photoHeight = top + headerSpace + 26;

    final photo = _HeaderPhoto(
      height: photoHeight,
      photo: entry.travelContext.photo,
    );

    final page = Scaffold(
      key: _scaffoldKey,
      onDrawerChanged: (open) {
        if (!open) return;
        _messageFocus.unfocus();
        SystemNavigator.setFrameworkHandlesBack(true);
      },
      drawer: Builder(builder: _buildDrawer),
      drawerEnableOpenDragGesture:
          MediaQuery.systemGestureInsetsOf(context).left == 0,
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: AppTheme.overlayStyle(
          context,
          lightStatusIcons: locating ? true : null,
        ),
        child: Stack(
          fit: StackFit.expand,
          children: [
            SafeArea(
              top: false,
              child: Column(
                children: [
                  Expanded(
                    child: locating
                        ? _pendingGpsNotice(entry, compact: false)
                        : welcome
                        ? _EmptyChatWelcome(
                            firstName: _firstName,
                            onIdea: _useIdea,
                          )
                        : Stack(
                            children: [
                              AnimatedBuilder(
                                animation: _scrollController,
                                child: photo,
                                builder: (context, child) => Positioned(
                                  left: 0,
                                  right: 0,
                                  top: -_scrolled,
                                  height: photoHeight,
                                  child: child!,
                                ),
                              ),
                              ListView.builder(
                                controller: _scrollController,
                                physics: const _ConversationScrollPhysics(),
                                padding: EdgeInsets.fromLTRB(
                                  20,
                                  top + headerSpace,
                                  20,
                                  0,
                                ),
                                itemCount: _selectedMessages.length,
                                findChildIndexCallback: (key) {
                                  final id = (key as ValueKey<String>).value;
                                  final index = _selectedMessages.indexWhere(
                                    (message) => message.id == id,
                                  );
                                  return index < 0 ? null : index;
                                },
                                itemBuilder: (_, index) => Align(
                                  key: ValueKey(_selectedMessages[index].id),
                                  child: ConstrainedBox(
                                    constraints: const BoxConstraints(
                                      maxWidth: 640,
                                    ),
                                    child: _buildMessage(
                                      _selectedMessages[index],
                                      spots,
                                    ),
                                  ),
                                ),
                              ),
                            ],
                          ),
                  ),
                  ..._buildStatus(),
                  _Composer(
                    controller: _messageController,
                    focusNode: _messageFocus,
                    canSend: () => _canSendMessage,
                    onSend: _handleSendPressed,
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
              child: AnimatedBuilder(
                animation: _scrollController,
                builder: (context, _) {
                  final plain = welcome || locating
                      ? 0.0
                      : ((_scrolled - headerSpace + 110) / 50).clamp(0.0, 1.0);
                  return Stack(
                    children: [
                      Positioned.fill(
                        child: IgnorePointer(
                          child: Opacity(
                            opacity: plain,
                            child: DecoratedBox(
                              decoration: BoxDecoration(
                                gradient: LinearGradient(
                                  begin: Alignment.topCenter,
                                  end: Alignment.bottomCenter,
                                  stops: const [0, .8, 1],
                                  colors: [
                                    colors.background,
                                    colors.background,
                                    colors.background.withValues(alpha: 0),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                      Padding(
                        padding: EdgeInsets.fromLTRB(14, top + 10, 14, 14),
                        child: Row(
                          children: [
                            TripCircleButton(
                              icon: TripIcons.menu,
                              tooltip: 'Open chats',
                              style: plain > .5
                                  ? TripCircleStyle.surface
                                  : TripCircleStyle.glass,
                              onPressed: _openMenu,
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: Center(
                                child: GestureDetector(
                                  onLongPress: welcome
                                      ? () => _showChatActionsPopup(
                                          _selectedChatIndex,
                                        )
                                      : null,
                                  child: TripGlass(
                                    enabled: plain <= .5,
                                    child: Padding(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 19,
                                        vertical: 12,
                                      ),
                                      child: Text(
                                        entry.title,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        textAlign: TextAlign.center,
                                        style: theme.textTheme.titleSmall,
                                      ),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                            const SizedBox(width: 10),
                            if (welcome)
                              TripCircleButton(
                                icon: TripIcons.more,
                                tooltip: 'Profile',
                                style: TripCircleStyle.glass,
                                onPressed: _openProfile,
                                child: _buildAvatar(theme, 44),
                              )
                            else
                              TripCircleButton(
                                icon: TripIcons.more,
                                tooltip: 'Chat actions',
                                style: plain > .5
                                    ? TripCircleStyle.surface
                                    : TripCircleStyle.glass,
                                onPressed: () =>
                                    _showChatActionsPopup(_selectedChatIndex),
                              ),
                          ],
                        ),
                      ),
                    ],
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
    return ExitGuard(onBack: _goBack, child: page);
  }

  /// How far the open chat has been scrolled.
  double get _scrolled =>
      _scrollController.hasClients &&
          _scrollController.position.hasPixels &&
          _scrollController.positions.length == 1
      ? _scrollController.offset
      : 0;
}

class _HeaderPhoto extends StatelessWidget {
  const _HeaderPhoto({required this.height, required this.photo});

  final double height;
  final CityPhoto? photo;

  /// Builds the photo of the trip's area behind the top of a chat and fades it
  /// into the page. The default photo sits lower, so its rock stays in view.
  @override
  Widget build(BuildContext context) => RepaintBoundary(
    child: Stack(
      fit: StackFit.expand,
      children: [
        Positioned.fill(
          bottom: 1,
          child: ChatPhoto(
            photo,
            alignment: Alignment(0, photo == null ? -.5 : -.25),
          ),
        ),
        TripPhotoFade(from: height < 260 ? .4 : .55, veil: .2),
      ],
    ),
  );
}

class _Composer extends StatelessWidget {
  const _Composer({
    required this.controller,
    required this.focusNode,
    required this.canSend,
    required this.onSend,
  });

  final TextEditingController controller;
  final FocusNode focusNode;
  final bool Function() canSend;
  final VoidCallback onSend;

  /// Builds the message box, which grows with the text up to five lines. The
  /// send button stays beside the last line.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = TripColors.of(context);
    final text = theme.textTheme.bodyLarge!;
    final oneLineHeight = math.max(
      54.0,
      MediaQuery.textScalerOf(context).scale(text.fontSize!) * text.height! +
          28,
    );
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 10, 16, 12),
      child: Align(
        heightFactor: 1,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 680),
          child: ListenableBuilder(
            listenable: focusNode,
            builder: (context, child) => Container(
              constraints: const BoxConstraints(minHeight: 54),
              decoration: BoxDecoration(
                color: colors.surface1,
                borderRadius: const BorderRadius.all(Radius.circular(28)),
              ),
              foregroundDecoration: tripFieldOutline(
                context,
                focused: focusNode.hasFocus,
                failed: false,
                radius: const BorderRadius.all(Radius.circular(28)),
              ),
              padding: const EdgeInsets.fromLTRB(20, 0, 6, 0),
              child: child,
            ),
            child: Stack(
              alignment: Alignment.centerLeft,
              children: [
                Padding(
                  padding: const EdgeInsets.only(right: 54),
                  child: TextField(
                    controller: controller,
                    focusNode: focusNode,
                    style: text,
                    keyboardType: TextInputType.text,
                    textCapitalization: TextCapitalization.sentences,
                    textInputAction: TextInputAction.send,
                    onSubmitted: (_) => onSend(),
                    minLines: 1,
                    maxLines: 5,
                    decoration: const InputDecoration(
                      hintText: 'Type a message...',
                      contentPadding: EdgeInsets.symmetric(vertical: 14),
                    ),
                  ),
                ),
                Positioned(
                  right: 0,
                  bottom: (oneLineHeight - 48) / 2,
                  child: ListenableBuilder(
                    listenable: controller,
                    builder: (context, _) {
                      final active = canSend();
                      return IconButton(
                        tooltip: 'Send message',
                        padding: EdgeInsets.zero,
                        constraints: const BoxConstraints.tightFor(
                          width: 48,
                          height: 48,
                        ),
                        onPressed: active ? onSend : null,
                        icon: AnimatedContainer(
                          duration: const Duration(milliseconds: 180),
                          width: 42,
                          height: 42,
                          decoration: BoxDecoration(
                            color: active ? AppColors.primary : colors.surface3,
                            shape: BoxShape.circle,
                          ),
                          child: Icon(
                            TripIcons.send,
                            size: 20,
                            color: active ? AppColors.white : colors.text,
                          ),
                        ),
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _DeliveryNote extends StatelessWidget {
  const _DeliveryNote({required this.failed});

  final bool failed;

  /// Builds the line below a message that was not delivered or has no known
  /// result.
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 9),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.end,
      children: [
        TripStatusMark(failed ? AppStatus.error : AppStatus.warning, size: 15),
        const SizedBox(width: 8),
        Text(
          failed ? 'Not delivered' : 'Response unconfirmed',
          style: Theme.of(context).textTheme.labelMedium,
        ),
      ],
    ),
  );
}

class _ThinkingArc extends StatefulWidget {
  const _ThinkingArc();

  /// Creates the state that runs the animation.
  @override
  State<_ThinkingArc> createState() => _ThinkingArcState();
}

class _ThinkingArcState extends State<_ThinkingArc>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1500),
    value: .36,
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

  /// Draws an arc along which a dot travels while a reply is prepared.
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: Padding(
      padding: const EdgeInsets.only(bottom: 3),
      child: CustomPaint(
        size: const Size(40, 20),
        painter: _ThinkingPainter(_controller, TripColors.of(context).surface3),
      ),
    ),
  );
}

class _ThinkingPainter extends CustomPainter {
  _ThinkingPainter(this.progress, this.track) : super(repaint: progress);

  final Animation<double> progress;
  final Color track;

  /// Draws the whole arc, the part already travelled and the dot.
  @override
  void paint(Canvas canvas, Size size) {
    final arc = Rect.fromLTRB(4, 4, size.width - 4, size.height * 2 - 4);
    final at = math.pi * Curves.easeInOut.transform(progress.value);
    final line = Paint()
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeWidth = 2.6;
    canvas
      ..drawArc(arc, math.pi, math.pi, false, line..color = track)
      ..drawArc(arc, math.pi, at, false, line..color = AppColors.secondary)
      ..drawCircle(
        arc.center +
            Offset(
              -math.cos(at) * arc.width / 2,
              -math.sin(at) * arc.height / 2,
            ),
        4,
        Paint()..color = AppColors.primary,
      );
  }

  /// Draws again only for another theme. The animation repaints by itself.
  @override
  bool shouldRepaint(_ThinkingPainter oldDelegate) =>
      oldDelegate.track != track;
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
    required this.text,
    required this.actionLabel,
    required this.onAction,
    this.actionIcon,
  });

  final Widget leading;
  final String text;
  final String actionLabel;
  final VoidCallback? onAction;
  final IconData? actionIcon;

  /// Builds the card for a chat status, such as an unfinished request, with an
  /// optional button.
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
    child: TripCard(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              leading,
              const SizedBox(width: 13),
              Expanded(
                child: Semantics(
                  liveRegion: true,
                  child: Text(
                    text,
                    style: Theme.of(context).textTheme.labelMedium,
                  ),
                ),
              ),
            ],
          ),
          if (onAction != null) ...[
            const SizedBox(height: 13),
            FilledButton.icon(
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(48),
                iconSize: 17,
              ),
              onPressed: onAction,
              icon: actionIcon == null ? null : Icon(actionIcon),
              label: Text(actionLabel),
            ),
          ],
        ],
      ),
    ),
  );
}

class _EmptyChatWelcome extends StatelessWidget {
  const _EmptyChatWelcome({required this.firstName, required this.onIdea});

  final String? firstName;
  final ValueChanged<String> onIdea;

  static const _ideas = [
    (TripPhoto.stupaDusk, 'Temples', 'and gardens in Kandy tomorrow'),
    (TripPhoto.beach, 'Beaches', 'near Galle for two days'),
    (TripPhoto.thali, 'Lunch', 'with my family in Colombo'),
  ];

  /// Greets the traveller in an empty chat, by first name when it is known,
  /// and offers three ideas. They make room for the keyboard.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final top = MediaQuery.paddingOf(context).top;

    return LayoutBuilder(
      builder: (context, constraints) {
        final roomy = constraints.maxHeight > 560;
        final photoHeight = roomy
            ? (constraints.maxHeight - 230).clamp(300.0, 640.0)
            : constraints.maxHeight;
        return SingleChildScrollView(
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: constraints.maxHeight),
            child: Stack(
              children: [
                Positioned(
                  left: 0,
                  right: 0,
                  top: 0,
                  height: photoHeight,
                  child: TripHeadlinePhoto(
                    TripPhoto.homeHeader,
                    alignment: const Alignment(0, -.25),
                  ),
                ),
                Positioned(
                  left: 0,
                  right: 0,
                  top: 0,
                  height: photoHeight + 1,
                  child: const TripPhotoFade(from: .74, veil: .12),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Padding(
                      padding: EdgeInsets.fromLTRB(24, top + 78, 24, 0),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            firstName == null ? 'Hi there' : 'Hi, $firstName',
                            style: theme.textTheme.bodyLarge,
                          ),
                          const SizedBox(height: 2),
                          Semantics(
                            header: true,
                            child: Text(
                              'Where to next\nin Sri Lanka?',
                              style: theme.textTheme.headlineLarge,
                            ),
                          ),
                        ],
                      ),
                    ),
                    if (roomy) ...[
                      SizedBox(
                        height: (constraints.maxHeight - top - 402).clamp(
                          24.0,
                          double.infinity,
                        ),
                      ),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 20),
                        child: Text(
                          'Tell me about your trip and I will plan the rest.',
                          style: theme.textTheme.titleSmall,
                        ),
                      ),
                      const SizedBox(height: 14),
                      SizedBox(
                        height: 178,
                        child: ListView.separated(
                          scrollDirection: Axis.horizontal,
                          padding: const EdgeInsets.symmetric(horizontal: 20),
                          itemCount: _ideas.length,
                          separatorBuilder: (_, _) => const SizedBox(width: 10),
                          itemBuilder: (context, index) {
                            final (photo, title, rest) = _ideas[index];
                            return TripPhotoTile(
                              photo: TripPhotoView(photo),
                              width: 152,
                              title: title,
                              subtitle: rest,
                              onTap: () => onIdea('$title $rest'),
                            );
                          },
                        ),
                      ),
                      const SizedBox(height: 10),
                    ],
                  ],
                ),
              ],
            ),
          ),
        );
      },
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
    final colors = TripColors.of(context);
    return Expanded(
      child: Semantics(
        button: true,
        child: TripCard(
          color: colors.popupField,
          radius: AppRadii.fieldAll,
          padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 22),
          onTap: onTap,
          child: Column(
            children: [
              Icon(
                icon,
                size: 24,
                color: destructive ? AppColors.error : colors.link,
              ),
              const SizedBox(height: 10),
              Text(
                label,
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.titleSmall,
              ),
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
  const SavedChatSearchEntry(
    this.id,
    this.title,
    this.preview,
    this.updatedAt, [
    this.photo,
  ]);

  final String id;
  final String title;
  final String preview;
  final DateTime? updatedAt;
  final CityPhoto? photo;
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
  String _query = '';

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

  /// What tells chats with the same name apart, or null for a unique name. The
  /// ID is added only when even that is the same.
  String? _details(BuildContext context, SavedChatSearchEntry chat) {
    /// Describes a chat by its last message and date.
    String describe(SavedChatSearchEntry entry) => [
      entry.preview,
      if (entry.updatedAt case final updated?)
        MaterialLocalizations.of(context).formatShortDate(updated.toLocal()),
    ].where((value) => value.isNotEmpty).join(' · ');

    final others = widget.chatHistory.where(
      (other) =>
          other.id != chat.id &&
          other.title.toLowerCase() == chat.title.toLowerCase(),
    );
    if (others.isEmpty) return null;
    final own = describe(chat);
    return own.isEmpty || others.any((other) => describe(other) == own)
        ? [own, 'Chat ${chat.id}'].where((part) => part.isNotEmpty).join(' · ')
        : own;
  }

  /// Builds the search page. Tapping a chat closes the page and returns its ID.
  @override
  Widget build(BuildContext context) {
    final chats = _filteredChats;
    return Scaffold(
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: AppTheme.overlayStyle(context),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const TripPlainHeader('Search chats'),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 14, 20, 8),
              child: TripSearchField(
                hint: 'Search chats',
                onChanged: (query) => setState(() => _query = query),
              ),
            ),
            Expanded(
              child: chats.isEmpty
                  ? const Center(
                      child: SingleChildScrollView(
                        child: TripEmptyState(
                          icon: TripIcons.search,
                          title: 'No chats found',
                        ),
                      ),
                    )
                  : _query.isEmpty
                  ? _buildTiles(context, chats)
                  : _buildResults(context, chats),
            ),
          ],
        ),
      ),
    );
  }

  /// Builds all chats as photo tiles.
  Widget _buildTiles(BuildContext context, List<SavedChatSearchEntry> chats) =>
      GridView.builder(
        padding: EdgeInsets.fromLTRB(
          20,
          8,
          20,
          24 + MediaQuery.paddingOf(context).bottom,
        ),
        gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
          maxCrossAxisExtent: 240,
          crossAxisSpacing: 12,
          mainAxisSpacing: 12,
          mainAxisExtent: 166,
        ),
        itemCount: chats.length,
        itemBuilder: (context, index) {
          final chat = chats[index];
          return TripPhotoTile(
            key: ValueKey(chat.id),
            photo: ChatPhoto(chat.photo),
            title: chat.title,
            subtitle: _details(context, chat),
            selected: chat.id == widget.selectedChatId,
            onTap: () => Navigator.of(context).pop(chat.id),
          );
        },
      );

  /// Builds the matching chats as a list.
  Widget _buildResults(
    BuildContext context,
    List<SavedChatSearchEntry> chats,
  ) => ListView.separated(
    padding: EdgeInsets.fromLTRB(
      20,
      4,
      20,
      24 + MediaQuery.paddingOf(context).bottom,
    ),
    itemCount: chats.length,
    separatorBuilder: (_, _) => const Divider(indent: 66),
    itemBuilder: (context, index) {
      final chat = chats[index];
      final details = _details(context, chat);
      final selected = chat.id == widget.selectedChatId;
      return ListTile(
        key: ValueKey(chat.id),
        selected: selected,
        selectedColor: TripColors.of(context).text,
        minTileHeight: 78,
        minVerticalPadding: 10,
        horizontalTitleGap: 14,
        contentPadding: EdgeInsets.zero,
        leading: TripThumbnail(size: 52, child: ChatPhoto(chat.photo)),
        title: Text(chat.title),
        subtitle: details == null
            ? null
            : Text(details, maxLines: 2, overflow: TextOverflow.ellipsis),
        trailing: selected
            ? const Icon(TripIcons.check, size: 18, color: AppColors.primary)
            : const TripChevron(),
        onTap: () => Navigator.of(context).pop(chat.id),
      );
    },
  );
}
