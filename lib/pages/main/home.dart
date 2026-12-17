import 'dart:async';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/conversation_turn_request.dart';
import 'package:trip_logic/models/conversation_turn_response.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/pages/main/profile.dart';
import 'package:trip_logic/services/api_service.dart';
import 'package:trip_logic/services/conversation_store_service.dart';
import 'package:trip_logic/services/device_location_service.dart';
import 'package:trip_logic/services/gps_chat_intent.dart';
import 'package:trip_logic/services/itinerary_navigation.dart';
import 'package:trip_logic/services/open_conversation_transcript.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/recommendation_group_view.dart';
import 'package:trip_logic/widgets/edit_conversation_message_dialog.dart';

bool shouldRenderConversationMessageText(ConversationMessage message) {
  return message.type == ConversationMessageType.itinerary ||
      message.data['showRecommendationNotice'] == true ||
      !message.hasRecommendationGroups;
}

class _ChatEntry {
  _ChatEntry(this.title)
    : id = null,
      travelContext = TravelContext(),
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
  final List<ConversationMessage> messages;
}

class HomePage extends StatefulWidget {
  const HomePage({super.key});

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();
  final List<_ChatEntry> _chatHistory = [_ChatEntry('New chat')];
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
  _ChatEntry? _editingChat;
  final _resumingEdits = <String>{};
  late final AppLifecycleListener _appLifecycle;
  late final ScrollController _scrollController;
  late final TextEditingController _messageController;
  bool _hasScrolled = false;
  Timer? _drawerFeedbackTimer;
  String? _drawerFeedbackMessage;
  Color? _drawerFeedbackColor;
  IconData? _drawerFeedbackIcon;

  @override
  void initState() {
    super.initState();

    _apiService = ApiService();
    _conversationStoreService = ConversationStoreService();

    _scrollController = ScrollController()..addListener(_handleScroll);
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

  @override
  void dispose() {
    _appLifecycle.dispose();
    _chatSubscription?.cancel();
    _transcript.stop();
    _drawerFeedbackTimer?.cancel();
    _apiService.close();

    _scrollController.removeListener(_handleScroll);
    _scrollController.dispose();
    _messageController.dispose();
    super.dispose();
  }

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
            debugPrint('Unable to watch saved chats: $error');
            debugPrintStack(stackTrace: stackTrace);
          },
        );
  }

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
    for (final storedChat in storedChats) {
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
      mergedEntries.add(_ChatEntry('New chat'));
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

  void _handleScroll() {
    final scrolled =
        _scrollController.hasClients && _scrollController.offset > 0;
    if (scrolled == _hasScrolled) return;
    setState(() {
      _hasScrolled = scrolled;
    });
  }

  void _scrollToLatestMessage() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollController.hasClients) {
        return;
      }

      _scrollController.animateTo(
        _scrollController.position.maxScrollExtent,
        duration: const Duration(milliseconds: 250),
        curve: Curves.easeOut,
      );
    });
  }

  void _openProfile() {
    Navigator.of(context).push<void>(
      PageRouteBuilder(
        pageBuilder: (_, _, _) => const ProfilePage(),
        transitionDuration: Duration.zero,
        reverseTransitionDuration: Duration.zero,
        opaque: true,
      ),
    );
  }

  Future<void> _openSearch() async {
    final id = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => ChatSearchPage(
          chatHistory: [
            for (final entry in _chatHistory)
              if (entry.id != null)
                SavedChatSearchEntry(
                  entry.id!,
                  entry.title,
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

  void _openMenu() {
    _scaffoldKey.currentState?.openDrawer();
  }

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

  _ChatEntry get _selectedChat {
    return _chatHistory[_selectedChatIndex];
  }

  List<ConversationMessage> get _selectedMessages {
    return _selectedChat.messages;
  }

  bool get _canSendMessage {
    return !_isSendingMessage &&
        !_selectedChat.pendingEdit &&
        !_gpsInProgress &&
        _messageController.text.trim().isNotEmpty;
  }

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
    if (requestsCurrentGps(messageText)) {
      await _requestGps(selectedChat, user.uid, messageText);
      return;
    }
    await _sendConversationMessage(selectedChat, user.uid, messageText);
  }

  Future<void> _requestGps(_ChatEntry entry, String uid, String text) async {
    setState(() => _gpsInProgress = true);
    try {
      final chatId = entry.id ?? _conversationStoreService.allocateChatId(uid);
      final pending = PendingGpsRequest(chatId, text);
      await _gpsIntents.save(uid, pending);
      if (entry.id == null) {
        // Assign the ID so the chat-list listener retains this entry.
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
            content: Text('Unable to save this location request.'),
          ),
        );
      }
      return;
    } finally {
      if (mounted) setState(() => _gpsInProgress = false);
    }
    await _completeGps(entry, uid, requestPermission: true);
  }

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
                'Unable to save the location recovery state.',
          );
        }
      }
    } finally {
      if (mounted) setState(() => _gpsInProgress = false);
    }
  }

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
      // Keep the original request available if Android cannot open Settings.
    }
    if (mounted && !opened && identical(_selectedChat, entry)) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Unable to open settings.')));
    }
  }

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
      builder: (context) => SimpleDialog(
        title: const Text('Ready to open Google Maps?'),
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(24, 8, 24, 16),
            child: Text(
              'Google Maps will open with $mode selected. It calculates its own directions. Review the itinerary and its warnings before leaving.',
            ),
          ),
          for (final leg in legs)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(context, leg),
              child: Text('Open ${leg.label}'),
            ),
          SimpleDialogOption(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
        ],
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
          // The prepared turn can still be delivered with its original fix.
        } finally {
          selectedChat.pendingGps = null;
        }
      }
      if (!mounted || FirebaseAuth.instance.currentUser?.uid != uid) return;

      setState(() {
        _activeTurnId = turn.turnId;
      });
      if (identical(_selectedChat, selectedChat)) _watchSelectedTranscript();
      await _apiService.processConversationTurn(
        turn.toRequest(deviceLocation: deviceLocation),
      );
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
            content: Text('Unable to save the message. Please try again.'),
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

  ConversationMessage? _pendingTurn(_ChatEntry entry) {
    if (entry.messages.length < 2 || entry.pendingEdit) return null;
    final loading = entry.messages.last;
    final traveller = entry.messages[entry.messages.length - 2];
    if (loading.type != ConversationMessageType.loading ||
        loading.turnId != traveller.turnId ||
        !traveller.isFromTraveller ||
        traveller.deliveryStatus != ConversationMessageDeliveryStatus.pending ||
        traveller.requestId == null ||
        traveller.contextRevision != entry.travelContext.revision) {
      return null;
    }
    return traveller;
  }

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
      if (requestsCurrentGps(traveller.text)) {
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
    } catch (error) {
      if (mounted && identical(_selectedChat, entry)) {
        final message = error is ApiException
            ? error.message
            : error is LocationServiceException
            ? error.message
            : 'Unable to resume this request. Your saved conversation is available.';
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

  Widget _pendingGpsNotice(_ChatEntry entry, ColorScheme colors) {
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
            'A fresh, valid device location could not be retrieved. Your GPS request is still saved.',
          LocationFailureReason.approximateUnavailable =>
            'Android did not supply a fresh approximate fix. Your GPS request is still saved. You can review location access in the app settings.',
          null => 'Waiting for your current device location…',
        };
    return ColoredBox(
      color: colors.surfaceContainerHighest,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Semantics(liveRegion: true, child: Text(message)),
            if (failure != null)
              TextButton(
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
                child: const Text('Retry'),
              ),
            if (failure == LocationFailureReason.permissionDeniedForever ||
                failure == LocationFailureReason.approximateUnavailable)
              TextButton(
                onPressed: () => _openGpsSettings(entry, appSettings: true),
                child: const Text('Open App Settings'),
              ),
            if (failure == LocationFailureReason.serviceDisabled)
              TextButton(
                onPressed: () => _openGpsSettings(entry, appSettings: false),
                child: const Text('Open Location Settings'),
              ),
          ],
        ),
      ),
    );
  }

  void _applySummary(_ChatEntry entry, StoredConversationSummary summary) {
    if (summary.contextRevision < entry.travelContext.revision) return;
    entry
      ..id = summary.id
      ..title = summary.title
      ..titleManuallyRenamed = summary.titleManuallyRenamed
      ..titleAutomaticallyAssigned = summary.titleAutomaticallyAssigned
      ..pendingEdit = summary.pendingEdit
      ..pinned = summary.pinned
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

  void _watchSelectedTranscript() {
    final entry = _selectedChat;
    final chatId = entry.id;
    final uid = FirebaseAuth.instance.currentUser?.uid;
    if (chatId == null || uid == null || entry.pendingEdit) {
      _transcript.stop();
      return;
    }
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
            content: const Text('Unable to synchronize this conversation.'),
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
      await _clearEditedGpsIntent(entry, uid, chatId);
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
      await _clearEditedGpsIntent(entry, uid, chatId);
    } on ApiException catch (error) {
      if (mounted && identical(_selectedChat, entry)) {
        _showMessage(error.message);
      }
    } finally {
      _resumingEdits.remove(chatId);
    }
  }

  Future<void> _clearEditedGpsIntent(
    _ChatEntry entry,
    String uid,
    String chatId,
  ) async {
    try {
      await _gpsIntents.clear(uid, chatId);
    } catch (_) {
      // A local settings failure cannot undo the saved edit.
    }
    if (mounted) setState(() => entry.pendingGps = null);
  }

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
        _chatHistory.insert(0, _ChatEntry('New chat'));
        _selectedChatIndex = 0;
      }
    });

    _watchSelectedTranscript();
    Navigator.of(context).pop();
  }

  Future<void> _deleteChat(int index) async {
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

        _showMessage('Unable to delete the conversation.');
        return;
      }

      try {
        await _apiService.deleteConversation(chatId);
      } catch (error, stackTrace) {
        debugPrint('Unable to delete saved chat: $error');
        debugPrintStack(stackTrace: stackTrace);

        if (!mounted) {
          return;
        }

        _showMessage('Unable to delete the conversation.');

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
        _chatHistory.add(_ChatEntry('New chat'));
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
    _showSuccessMessage('Conversation deleted.');
  }

  Future<bool> _confirmDeleteChat(int index) async {
    if (index < 0 || index >= _chatHistory.length) return false;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        final theme = Theme.of(context);
        return AlertDialog(
          title: const Text('Delete chat'),
          content: const Text('Are you sure you want to delete this chat?'),
          actions: [
            TextButton(
              style: TextButton.styleFrom(
                foregroundColor: theme.colorScheme.onSurface,
              ),
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Cancel'),
            ),
            TextButton(
              style: TextButton.styleFrom(
                foregroundColor: theme.colorScheme.error,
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

  Future<void> _showChatActionsPopup(Offset position, int index) async {
    if (index < 0 || index >= _chatHistory.length) return;
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final chatEntry = _chatHistory[index];

    final result = await showDialog<String>(
      context: context,
      builder: (context) {
        return Dialog(
          insetPadding: const EdgeInsets.symmetric(
            horizontal: 20,
            vertical: 24,
          ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(24),
          ),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 360),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(24, 24, 24, 18),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 44,
                        height: 44,
                        decoration: BoxDecoration(
                          color: colorScheme.primary.withValues(alpha: 0.11),
                          borderRadius: BorderRadius.circular(14),
                        ),
                        child: Icon(
                          Icons.chat_bubble_outline_rounded,
                          color: colorScheme.primary,
                        ),
                      ),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Text(
                          'Chat actions',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Text(
                    'Choose what you want to do with this conversation.',
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
                  ),
                  const SizedBox(height: 12),
                  ListTile(
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 4,
                      vertical: 2,
                    ),
                    leading: Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: colorScheme.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Icon(
                        Icons.edit_outlined,
                        color: colorScheme.primary,
                      ),
                    ),
                    title: const Text('Rename'),
                    trailing: Icon(
                      Icons.chevron_right_rounded,
                      color: colorScheme.onSurfaceVariant,
                    ),
                    onTap: () => Navigator.of(context).pop('rename'),
                  ),
                  ListTile(
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 4,
                      vertical: 2,
                    ),
                    leading: Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: colorScheme.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Icon(
                        chatEntry.pinned
                            ? Icons.push_pin_rounded
                            : Icons.push_pin_outlined,
                        color: colorScheme.primary,
                      ),
                    ),
                    title: Text(chatEntry.pinned ? 'Unpin' : 'Pin'),
                    trailing: Icon(
                      Icons.chevron_right_rounded,
                      color: colorScheme.onSurfaceVariant,
                    ),
                    onTap: () => Navigator.of(
                      context,
                    ).pop(chatEntry.pinned ? 'unpin' : 'pin'),
                  ),
                  ListTile(
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 4,
                      vertical: 2,
                    ),
                    leading: Container(
                      width: 40,
                      height: 40,
                      decoration: BoxDecoration(
                        color: colorScheme.error.withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Icon(
                        Icons.delete_outline,
                        color: colorScheme.error,
                      ),
                    ),
                    title: Text(
                      'Delete',
                      style: TextStyle(color: colorScheme.error),
                    ),
                    trailing: Icon(
                      Icons.chevron_right_rounded,
                      color: colorScheme.onSurfaceVariant,
                    ),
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
        _renameChat(index);
        break;
      case 'pin':
      case 'unpin':
        _pinChat(index);
        break;
      case 'delete':
        if (await _confirmDeleteChat(index)) {
          await _deleteChat(index);
        }
        break;
    }
  }

  Future<void> _pinChat(int index) async {
    if (index < 0 || index >= _chatHistory.length) {
      return;
    }

    final chatEntry = _chatHistory[index];
    final previousPinnedValue = chatEntry.pinned;
    final newPinnedValue = !previousPinnedValue;
    final selectedChatId = _selectedChat.id;
    final selectedChatEntry = _selectedChat;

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
      debugPrint('Unable to update chat pin: $error');
      debugPrintStack(stackTrace: stackTrace);

      updateLocalPinnedValue(previousPinnedValue);

      if (!mounted) {
        return;
      }

      _showMessage('Unable to update the conversation pin.');
      return;
    }

    if (!mounted) {
      return;
    }

    _showSuccessMessage(
      newPinnedValue ? 'Conversation pinned.' : 'Conversation unpinned.',
    );
  }

  Future<void> _renameChat(int index) async {
    if (index < 0 || index >= _chatHistory.length) {
      return;
    }

    final chatEntry = _chatHistory[index];

    final newTitle = await showDialog<String?>(
      context: context,
      builder: (context) {
        final theme = Theme.of(context);
        final colorScheme = theme.colorScheme;
        final controller = TextEditingController(text: chatEntry.title);
        return Dialog(
          insetPadding: const EdgeInsets.symmetric(
            horizontal: 20,
            vertical: 24,
          ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(24),
          ),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 360),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(24, 24, 24, 18),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 44,
                        height: 44,
                        decoration: BoxDecoration(
                          color: colorScheme.primary.withValues(alpha: 0.11),
                          borderRadius: BorderRadius.circular(14),
                        ),
                        child: Icon(
                          Icons.edit_outlined,
                          color: colorScheme.primary,
                        ),
                      ),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Text(
                          'Rename chat',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Text(
                    'Give this conversation a clearer name.',
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
                  ),
                  const SizedBox(height: 16),
                  TextField(
                    controller: controller,
                    autofocus: true,
                    decoration: InputDecoration(
                      hintText: 'Chat name',
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(16),
                      ),
                      prefixIcon: const Icon(Icons.chat_bubble_outline_rounded),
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
                        onPressed: () =>
                            Navigator.of(context).pop(controller.text.trim()),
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

    if (newTitle == null) {
      return;
    }

    final normalizedTitle = newTitle.trim();

    if (normalizedTitle.isEmpty) {
      return;
    }

    final titleWordCount = normalizedTitle
        .split(RegExp(r'\s+'))
        .where((word) => word.isNotEmpty)
        .length;

    if (titleWordCount < 3 || titleWordCount > 5) {
      if (!mounted) {
        return;
      }

      _showWarningMessage('The chat name must contain 3 to 5 words.');

      return;
    }

    final previousTitle = chatEntry.title;

    setState(() {
      chatEntry.title = normalizedTitle;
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
        title: normalizedTitle,
      );

      if (!mounted) {
        return;
      }

      _showSuccessMessage('Conversation renamed.');
    } catch (error, stackTrace) {
      debugPrint('Unable to rename saved chat: $error');
      debugPrintStack(stackTrace: stackTrace);

      if (!mounted) {
        return;
      }

      setState(() {
        chatEntry.title = previousTitle;
      });

      _showMessage('Unable to rename the conversation.');
    }
  }

  void _showSnackBar(
    String message,
    Color backgroundColor,
    Icon icon, [
    Duration duration = const Duration(seconds: 4),
  ]) {
    _drawerFeedbackTimer?.cancel();

    if (!mounted) {
      return;
    }

    setState(() {
      _drawerFeedbackMessage = message;
      _drawerFeedbackColor = backgroundColor;
      _drawerFeedbackIcon = icon.icon;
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

  void _showMessage(String message) {
    _showSnackBar(
      message,
      AppColors.error,
      const Icon(Icons.error_outline_rounded, color: AppColors.white),
    );
  }

  void _showSuccessMessage(
    String message, [
    Duration duration = const Duration(seconds: 3),
  ]) {
    _showSnackBar(
      message,
      AppColors.success,
      const Icon(Icons.check_circle_outline_rounded, color: AppColors.white),
      duration,
    );
  }

  void _showWarningMessage(
    String message, [
    Duration duration = const Duration(seconds: 4),
  ]) {
    _showSnackBar(
      message,
      AppColors.warning,
      const Icon(Icons.warning_amber_rounded, color: AppColors.white),
      duration,
    );
  }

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

  Widget _buildTopButton({
    required Widget icon,
    required VoidCallback onTap,
    required Color backgroundColor,
    required Color borderColor,
  }) {
    return Container(
      height: 48,
      width: 48,
      decoration: BoxDecoration(
        color: backgroundColor,
        shape: BoxShape.circle,
        border: Border.all(color: borderColor, width: 1),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(999),
        onTap: onTap,
        child: Center(child: icon),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final iconColor = theme.brightness == Brightness.dark
        ? AppColors.white
        : colorScheme.onSurface;
    final statusBarTop = MediaQuery.paddingOf(context).top;
    final messagesTopPadding = statusBarTop + 76.0;
    final buttonBackgroundColor = colorScheme.surfaceContainerHighest
        .withValues(alpha: 0.42);
    final pillBorderColor = colorScheme.surfaceContainerHighest.withValues(
      alpha: 0.2,
    );
    final drawerDividerColor = colorScheme.onSurface.withValues(alpha: 0.18);

    final visibleDrawerChats = _chatHistory
        .where(_hasMeaningfulChatTitle)
        .toList();

    final pinnedDrawerChats = visibleDrawerChats
        .where((entry) => entry.pinned)
        .toList();

    final recentDrawerChats = visibleDrawerChats
        .where((entry) => !entry.pinned)
        .toList();

    Widget buildDrawerChatTile(_ChatEntry chatEntry) {
      final actualIndex = _chatHistory.indexOf(chatEntry);
      final selected = actualIndex == _selectedChatIndex;

      return Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 2),
        child: Material(
          color: selected
              ? colorScheme.surfaceContainerHighest.withValues(alpha: 0.42)
              : Colors.transparent,
          borderRadius: BorderRadius.circular(16),
          clipBehavior: Clip.antiAlias,
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onLongPressStart: (details) {
              _showChatActionsPopup(details.globalPosition, actualIndex);
            },
            child: ListTile(
              title: Text(
                chatEntry.title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
              onTap: () {
                _openStoredChat(chatEntry, closeDrawer: true);
              },
              contentPadding: const EdgeInsets.symmetric(
                horizontal: 16,
                vertical: 2,
              ),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16),
              ),
            ),
          ),
        ),
      );
    }

    return Scaffold(
      backgroundColor: colorScheme.surface,
      key: _scaffoldKey,
      drawer: Drawer(
        shape: const RoundedRectangleBorder(borderRadius: BorderRadius.zero),
        backgroundColor: colorScheme.surface,
        child: DecoratedBox(
          decoration: BoxDecoration(
            border: Border(
              right: BorderSide(color: drawerDividerColor, width: 1),
            ),
          ),
          child: SafeArea(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 20,
                    vertical: 20,
                  ),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text(
                          'Trip Logic',
                          style: theme.textTheme.headlineSmall?.copyWith(
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ),
                      Container(
                        height: 48,
                        width: 48,
                        decoration: BoxDecoration(
                          color: buttonBackgroundColor,
                          shape: BoxShape.circle,
                          border: Border.all(color: pillBorderColor, width: 1),
                        ),
                        child: InkWell(
                          borderRadius: BorderRadius.circular(999),
                          onTap: _openSearch,
                          child: Center(
                            child: Icon(
                              Icons.search,
                              size: 22,
                              color: iconColor,
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                Expanded(
                  child: ListView(
                    padding: const EdgeInsets.only(bottom: 8),
                    children: [
                      if (pinnedDrawerChats.isNotEmpty) ...[
                        Padding(
                          padding: const EdgeInsets.fromLTRB(20, 12, 20, 6),
                          child: Text(
                            'Pinned',
                            style: theme.textTheme.titleSmall?.copyWith(
                              fontWeight: FontWeight.w700,
                              color: colorScheme.onSurfaceVariant,
                            ),
                          ),
                        ),
                        ...pinnedDrawerChats.map(buildDrawerChatTile),
                        const SizedBox(height: 8),
                      ],
                      Padding(
                        padding: const EdgeInsets.fromLTRB(20, 10, 20, 6),
                        child: Text(
                          'Recents',
                          style: theme.textTheme.titleSmall?.copyWith(
                            fontWeight: FontWeight.w700,
                            color: colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ),
                      if (recentDrawerChats.isEmpty)
                        Padding(
                          padding: const EdgeInsets.fromLTRB(20, 4, 20, 14),
                          child: Text(
                            'No recent chats yet',
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: colorScheme.onSurfaceVariant,
                            ),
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
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 12,
                      ),
                      decoration: BoxDecoration(
                        color: _drawerFeedbackColor,
                        borderRadius: BorderRadius.circular(14),
                      ),
                      child: Row(
                        children: [
                          Icon(
                            _drawerFeedbackIcon,
                            color: AppColors.white,
                            size: 20,
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              _drawerFeedbackMessage!,
                              style: const TextStyle(
                                color: AppColors.white,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
                  child: Row(
                    children: [
                      Expanded(
                        child: Align(
                          alignment: Alignment.centerLeft,
                          child: ElevatedButton.icon(
                            style: ElevatedButton.styleFrom(
                              backgroundColor: colorScheme.primary,
                              foregroundColor: colorScheme.onPrimary,
                              padding: const EdgeInsets.symmetric(
                                vertical: 14,
                                horizontal: 20,
                              ),
                              shape: const StadiumBorder(),
                            ),
                            onPressed: _startNewChat,
                            icon: const Icon(Icons.edit_outlined, size: 20),
                            label: const Text('Chat'),
                          ),
                        ),
                      ),
                      const SizedBox(width: 12),
                      Container(
                        height: 48,
                        width: 48,
                        decoration: BoxDecoration(
                          color: buttonBackgroundColor,
                          shape: BoxShape.circle,
                          border: Border.all(color: pillBorderColor, width: 1),
                        ),
                        child: InkWell(
                          borderRadius: BorderRadius.circular(999),
                          onTap: _openProfile,
                          child: Center(
                            child: Container(
                              height: 34,
                              width: 34,
                              decoration: BoxDecoration(
                                color: colorScheme.primary,
                                shape: BoxShape.circle,
                              ),
                              alignment: Alignment.center,
                              child: Text(
                                _profileInitials,
                                style: theme.textTheme.bodyMedium?.copyWith(
                                  fontWeight: FontWeight.w700,
                                  color: colorScheme.onPrimary,
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
      body: Stack(
        fit: StackFit.expand,
        children: [
          SafeArea(
            top: false,
            child: Column(
              children: [
                Expanded(
                  child: ListView(
                    controller: _scrollController,
                    padding: EdgeInsets.fromLTRB(16, messagesTopPadding, 16, 8),
                    children: [
                      for (final message in _selectedMessages)
                        Align(
                          key: ValueKey(message.id),
                          alignment: message.isFromTraveller
                              ? Alignment.centerRight
                              : Alignment.centerLeft,
                          child: TravellerMessageActions(
                            onEdit:
                                message.canEdit &&
                                    !_isSendingMessage &&
                                    !_gpsInProgress &&
                                    !_selectedChat.pendingEdit
                                ? () => _editMessage(message)
                                : null,
                            child: Container(
                              constraints: BoxConstraints(
                                maxWidth:
                                    MediaQuery.of(context).size.width *
                                    (message.hasRecommendationGroups
                                        ? 0.94
                                        : 0.78),
                              ),
                              margin: const EdgeInsets.only(bottom: 10),
                              padding: const EdgeInsets.symmetric(
                                horizontal: 16,
                                vertical: 12,
                              ),
                              decoration: BoxDecoration(
                                color: message.isFromTraveller
                                    ? colorScheme.primary
                                    : colorScheme.surfaceContainerHighest,
                                borderRadius: BorderRadius.circular(18),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  if (message.isFromTraveller &&
                                      message.isEdited)
                                    Text(
                                      'Edited',
                                      style: TextStyle(
                                        color: colorScheme.onPrimary,
                                      ),
                                    ),
                                  if (message.type ==
                                          ConversationMessageType.loading &&
                                      message.turnId == _activeTurnId)
                                    Row(
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        SizedBox(
                                          width: 14,
                                          height: 14,
                                          child: CircularProgressIndicator(
                                            strokeWidth: 2,
                                            color: colorScheme.primary,
                                          ),
                                        ),
                                        const SizedBox(width: 10),
                                        Text(
                                          'Thinking...',
                                          style: theme.textTheme.bodyMedium
                                              ?.copyWith(
                                                color: colorScheme
                                                    .onSurfaceVariant,
                                                fontStyle: FontStyle.italic,
                                              ),
                                        ),
                                      ],
                                    )
                                  else if (shouldRenderConversationMessageText(
                                    message,
                                  ))
                                    Text(
                                      message.type ==
                                              ConversationMessageType.loading
                                          ? 'No response has been confirmed. Reopen this chat to check for a result.'
                                          : message.displayText,
                                      style: theme.textTheme.bodyMedium
                                          ?.copyWith(
                                            color: message.isFromTraveller
                                                ? colorScheme.onPrimary
                                                : colorScheme.onSurface,
                                          ),
                                    ),
                                  if (message.hasRecommendationGroups)
                                    for (final group
                                        in message.recommendationGroups)
                                      RecommendationGroupView(
                                        group: group,
                                        selectedPlaceIds: _selectedChat
                                            .travelContext
                                            .requestGroups
                                            .where(
                                              (entry) =>
                                                  entry.id ==
                                                  group.requestGroupId,
                                            )
                                            .expand(
                                              (entry) => entry.selectedPlaceIds,
                                            )
                                            .toSet(),
                                      ),
                                  if (ItineraryNavigation.currentPlan(
                                        message,
                                        _selectedChat.travelContext.revision,
                                      )
                                      case final plan?
                                      when _canOfferNavigation(message)) ...[
                                    if (plan['travelMode'] == 'wheelchair')
                                      const Text(
                                        'This wheelchair route stays in Trip Logic. Google Maps handoff does not support this travel mode.',
                                      )
                                    else if (ItineraryNavigation.legs(
                                      plan,
                                    ).isNotEmpty)
                                      TextButton(
                                        onPressed: () =>
                                            _openItineraryNavigation(
                                              message,
                                              plan,
                                            ),
                                        child: const Text(
                                          'Open in Google Maps',
                                        ),
                                      ),
                                  ],
                                  if (message.data['tripForecast']
                                      case final List places
                                      when places.isNotEmpty)
                                    _TripForecastDetails(places: places),
                                  if (message.hasFailed ||
                                      (message.isFromTraveller &&
                                          message.deliveryStatus ==
                                              ConversationMessageDeliveryStatus
                                                  .pending &&
                                          message.turnId != _activeTurnId)) ...[
                                    const SizedBox(height: 6),
                                    Text(
                                      message.hasFailed
                                          ? 'Not delivered'
                                          : 'Response unconfirmed',
                                      style: theme.textTheme.labelSmall
                                          ?.copyWith(
                                            color: message.isFromTraveller
                                                ? colorScheme.onPrimary
                                                : colorScheme.error,
                                          ),
                                    ),
                                  ],
                                ],
                              ),
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
                if (_selectedChat.pendingEdit ||
                    identical(_editingChat, _selectedChat))
                  ListTile(
                    leading: const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                    title: const Text('Saving conversation edit…'),
                    trailing: _selectedChat.pendingEdit && _editingChat == null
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
                  ),
                if (_selectedChat.pendingGps != null)
                  _pendingGpsNotice(_selectedChat, colorScheme),
                if (_pendingTurn(_selectedChat) case final pending?
                    when !_isSendingMessage)
                  ListTile(
                    title: const Text(
                      'An earlier request is awaiting a result.',
                    ),
                    trailing: TextButton(
                      onPressed: () => _continuePendingTurn(pending),
                      child: const Text('Resume request'),
                    ),
                  )
                else if (_selectedChat.messages.isNotEmpty &&
                    _selectedChat.messages.last.type !=
                        ConversationMessageType.loading)
                  if (_conversationStep(_selectedChat) case final hint?)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(20, 4, 20, 0),
                      child: Text(hint, style: theme.textTheme.labelMedium),
                    ),
                Container(
                  padding: const EdgeInsets.all(16),
                  color: colorScheme.surface,
                  child: Row(
                    children: [
                      Expanded(
                        child: Container(
                          height: 60,
                          padding: const EdgeInsets.only(left: 12, right: 10),
                          decoration: BoxDecoration(
                            color: colorScheme.surfaceContainerHighest
                                .withValues(alpha: 0.42),
                            borderRadius: BorderRadius.circular(28),
                            border: Border.all(
                              color: pillBorderColor,
                              width: 1,
                            ),
                          ),
                          child: Row(
                            children: [
                              Expanded(
                                child: TextField(
                                  controller: _messageController,
                                  style: theme.textTheme.bodyMedium,
                                  cursorColor: colorScheme.onSurface,
                                  textInputAction: TextInputAction.send,
                                  onChanged: (_) => setState(() {}),
                                  onSubmitted: (_) => _handleSendPressed(),
                                  decoration: InputDecoration(
                                    hintText: 'Type a message...',
                                    hintStyle: theme.textTheme.bodyMedium,
                                    border: InputBorder.none,
                                    isDense: true,
                                    contentPadding: const EdgeInsets.symmetric(
                                      horizontal: 10,
                                    ),
                                  ),
                                ),
                              ),
                              const SizedBox(width: 6),
                              Container(
                                height: 44,
                                width: 44,
                                decoration: BoxDecoration(
                                  color: _canSendMessage
                                      ? colorScheme.primary
                                      : colorScheme.surfaceContainerHighest,
                                  borderRadius: BorderRadius.circular(22),
                                ),
                                child: IconButton(
                                  icon: const Icon(
                                    Icons.send_rounded,
                                    size: 20,
                                  ),
                                  color: _canSendMessage
                                      ? colorScheme.onPrimary
                                      : colorScheme.onSurface.withValues(
                                          alpha: 0.5,
                                        ),
                                  onPressed: _canSendMessage
                                      ? _handleSendPressed
                                      : null,
                                  padding: EdgeInsets.zero,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Positioned(
            top: statusBarTop + 15,
            left: 20,
            child: _buildTopButton(
              icon: Icon(Icons.menu_rounded, size: 24, color: iconColor),
              onTap: _openMenu,
              backgroundColor: buttonBackgroundColor,
              borderColor: pillBorderColor,
            ),
          ),
        ],
      ),
    );
  }
}

class _TripForecastDetails extends StatelessWidget {
  const _TripForecastDetails({required this.places});

  final List places;

  @override
  Widget build(BuildContext context) {
    return ExpansionTile(
      tilePadding: EdgeInsets.zero,
      title: const Text('Daily forecast details'),
      expandedCrossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final place in places)
          if (place case {
            'name': final String name,
            'days': final List days,
          }) ...[
            Text(name, style: Theme.of(context).textTheme.titleSmall),
            for (final day in days)
              if (day case {'date': final String date})
                Padding(
                  padding: const EdgeInsets.only(bottom: 4),
                  child: Text(
                    '$date: ${forecastDescription(day) ?? 'Forecast details unavailable'}',
                  ),
                ),
          ],
      ],
    );
  }
}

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

  @override
  State<ChatSearchPage> createState() => _ChatSearchPageState();
}

class _ChatSearchPageState extends State<ChatSearchPage> {
  late final TextEditingController _searchController;
  String _query = '';

  @override
  void initState() {
    super.initState();
    _searchController = TextEditingController();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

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

  void _updateQuery(String query) {
    setState(() {
      _query = query;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Search chats')),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(16),
            child: Container(
              height: 60,
              padding: const EdgeInsets.only(left: 12, right: 10),
              decoration: BoxDecoration(
                color: theme.colorScheme.surfaceContainerHighest.withValues(
                  alpha: 0.42,
                ),
                borderRadius: BorderRadius.circular(28),
                border: Border.all(
                  color: theme.colorScheme.surfaceContainerHighest.withValues(
                    alpha: 0.2,
                  ),
                  width: 1,
                ),
              ),
              child: Row(
                children: [
                  const Icon(Icons.search),
                  const SizedBox(width: 10),
                  Expanded(
                    child: TextField(
                      controller: _searchController,
                      onChanged: _updateQuery,
                      autofocus: true,
                      style: theme.textTheme.bodyMedium,
                      cursorColor: theme.colorScheme.onSurface,
                      decoration: InputDecoration(
                        hintText: 'Search chats',
                        hintStyle: theme.textTheme.bodyMedium,
                        border: InputBorder.none,
                        isDense: true,
                        contentPadding: const EdgeInsets.symmetric(
                          horizontal: 10,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
          Expanded(
            child: _filteredChats.isEmpty
                ? Center(
                    child: Text(
                      'No chats found',
                      style: theme.textTheme.bodyLarge,
                    ),
                  )
                : ListView.builder(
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
                      return ListTile(
                        key: ValueKey(chat.id),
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
                        trailing: selected ? const Icon(Icons.check) : null,
                        onTap: () => Navigator.of(context).pop(chat.id),
                      );
                    },
                  ),
          ),
        ],
      ),
    );
  }
}
