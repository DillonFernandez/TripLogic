// Sends signed-in requests to the Trip Logic backend.

import 'dart:async';
import 'dart:convert';

import 'package:firebase_auth/firebase_auth.dart';
import 'package:http/http.dart' as http;
import 'package:trip_logic/models/conversation_turn_request.dart';
import 'package:trip_logic/models/conversation_turn_response.dart';
import 'package:trip_logic/services/failure_log.dart';
import 'package:trip_logic/services/phone_weather.dart';

class ApiException implements Exception {
  const ApiException(this.message, {this.statusCode});

  final String message;
  final int? statusCode;

  /// Describes the error for logs, with the status code when there is one.
  @override
  String toString() {
    if (statusCode == null) {
      return message;
    }

    return 'API error $statusCode: $message';
  }
}

class ApiService {
  ApiService({FirebaseAuth? firebaseAuth, http.Client? client, String? baseUrl})
    : _firebaseAuth = firebaseAuth ?? FirebaseAuth.instance,
      _client = client ?? http.Client(),
      _ownsClient = client == null,
      _baseUrl = _normalizeBaseUrl(baseUrl ?? _configuredBaseUrl);

  static const String _configuredBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'https://triplogic.onrender.com',
  );

  static const Duration _requestTimeout = Duration(seconds: 90);

  static const _offline = 'Check your internet connection and try again.';
  static const _serverFailed = 'Something went wrong. Please try again.';
  static const _unreadableReply =
      'The reply could not be read. Reopen this chat to check for it.';
  static const _signInUnconfirmed =
      'Your sign-in could not be confirmed. Log in again if this continues.';

  /// Turns a failed reply into a message for the traveller. A 401 always gets
  /// the sign-in text, because the server's own wording is technical.
  static ApiException _failure(int statusCode, Object? detail) => ApiException(
    statusCode == 401
        ? _signInUnconfirmed
        : detail is String && detail.trim().isNotEmpty
        ? detail.trim()
        : _serverFailed,
    statusCode: statusCode,
  );

  final FirebaseAuth _firebaseAuth;
  final http.Client _client;
  final bool _ownsClient;
  final String _baseUrl;

  /// Checks the server address and removes any slash at the end, so paths can
  /// be added safely.
  static String _normalizeBaseUrl(String value) {
    var normalizedValue = value.trim();

    while (normalizedValue.endsWith('/')) {
      normalizedValue = normalizedValue.substring(
        0,
        normalizedValue.length - 1,
      );
    }

    final uri = Uri.tryParse(normalizedValue);

    if (uri == null ||
        !uri.hasScheme ||
        uri.host.isEmpty ||
        (uri.scheme != 'http' && uri.scheme != 'https')) {
      throw ArgumentError.value(
        value,
        'baseUrl',
        'Enter a valid HTTP or HTTPS backend URL.',
      );
    }

    return normalizedValue;
  }

  /// Deletes a chat with all its messages on the server.
  Future<void> deleteConversation(String chatId) async {
    await _postJson(
      '/conversation/chats/${Uri.encodeComponent(chatId)}/delete',
      body: const {},
    );
  }

  /// Asks the server to finish an edit that was interrupted.
  Future<void> resumeConversationEdit(String chatId) async {
    await _postJson(
      '/conversation/chats/${Uri.encodeComponent(chatId)}/resume-edit',
      body: const {},
    );
  }

  /// Sends a message and returns the reply, loading weather for it at the same
  /// time. A reply for another request, chat or turn is rejected, so it cannot
  /// appear in the wrong place.
  Future<ConversationTurnResponse> processConversationTurn(
    ConversationTurnRequest request,
  ) async {
    if (!request.isValid) {
      throw const ApiException('This message could not be sent. Please try again.');
    }

    final turn = _postJson(
      '/conversation/turn',
      body: request.toJson(),
      headers: const {'X-Weather-Relay': '1'},
    );
    unawaited(_answerWeatherLookups(request.requestId, turn));
    final responseData = await turn;

    late final ConversationTurnResponse response;

    try {
      response = ConversationTurnResponse.fromJson(responseData);
    } on FormatException catch (error) {
      logFailure('Unreadable conversation response', error);
      throw const ApiException(_unreadableReply);
    }

    if (response.requestId != request.requestId) {
      logFailure('Rejected reply', 'The conversation response used an unexpected request ID.');
      throw const ApiException(_unreadableReply);
    }

    if (response.chatId != request.chatId) {
      logFailure('Rejected reply', 'The conversation response used an unexpected chat ID.');
      throw const ApiException(_unreadableReply);
    }

    if (response.turnId != request.turnId) {
      logFailure('Rejected reply', 'The conversation response used an unexpected turn ID.');
      throw const ApiException(_unreadableReply);
    }

    if (response.acceptedTravellerMessageId != request.travellerMessageId) {
      logFailure('Rejected reply', 'The server accepted an unexpected traveller message.');
      throw const ApiException(_unreadableReply);
    }

    if (response.contextRevision < request.expectedContextRevision) {
      logFailure('Rejected reply', 'The server returned an outdated travel context.');
      throw const ApiException(_unreadableReply);
    }

    return response;
  }

  /// Loads the weather this turn needs until its reply arrives. A failure here
  /// only leaves the weather out of the reply.
  Future<void> _answerWeatherLookups(
    String requestId,
    Future<Object?> turn,
  ) async {
    var finished = false;
    unawaited(
      turn.then<void>((_) {}, onError: (_) {}).whenComplete(() {
        finished = true;
      }),
    );
    final weather = PhoneWeather(_client);
    var results = const <Map<String, dynamic>>[];
    var failures = 0;
    while (!finished && failures < 5) {
      try {
        final next = await _postJson(
          '/weather/relay',
          body: {'requestId': requestId, 'results': results},
        );
        results = const [];
        failures = 0;
        if (finished || next['done'] == true) return;
        if (next['lookups'] case final List<Object?> lookups
            when lookups.isNotEmpty) {
          results = await weather.load(lookups);
        }
      } catch (_) {
        failures++;
        await Future<void>.delayed(const Duration(milliseconds: 500));
      }
    }
  }

  /// Reads JSON from the server. The saved sign-in token may have expired, so a
  /// 401 is retried once with a new one.
  Future<Map<String, dynamic>> _getJson(
    String path, {
    String? ownerUid,
  }) async {
    final uri = Uri.parse('$_baseUrl$path');

    var idToken = await _getFirebaseIdToken(ownerUid: ownerUid);
    var response = await _sendGet(uri: uri, idToken: idToken);

    if (response.statusCode == 401) {
      idToken = await _getFirebaseIdToken(
        forceRefresh: true,
        ownerUid: ownerUid,
      );

      response = await _sendGet(uri: uri, idToken: idToken);
    }

    final responseData = _decodeResponse(response);

    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw _failure(response.statusCode, responseData['detail']);
    }

    return responseData;
  }

  /// Sends JSON to the server, with the same single retry for an
  /// expired sign-in token.
  Future<Map<String, dynamic>> _postJson(
    String path, {
    required Map<String, dynamic> body,
    String? ownerUid,
    Map<String, String> headers = const {},
  }) async {
    final uri = Uri.parse('$_baseUrl$path');

    var idToken = await _getFirebaseIdToken(ownerUid: ownerUid);

    var response = await _sendPost(
      uri: uri,
      idToken: idToken,
      body: body,
      headers: headers,
    );

    if (response.statusCode == 401) {
      idToken = await _getFirebaseIdToken(
        forceRefresh: true,
        ownerUid: ownerUid,
      );

      response = await _sendPost(
        uri: uri,
        idToken: idToken,
        body: body,
        headers: headers,
      );
    }

    final responseData = _decodeResponse(response);

    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw _failure(response.statusCode, responseData['detail']);
    }

    return responseData;
  }

  /// Sends one GET request and turns connection problems into clear messages.
  Future<http.Response> _sendGet({
    required Uri uri,
    required String idToken,
  }) async {
    try {
      return await _client
          .get(
            uri,
            headers: {
              'Accept': 'application/json',
              'Authorization': 'Bearer $idToken',
            },
          )
          .timeout(_requestTimeout);
    } on TimeoutException {
      throw const ApiException('This is taking too long. Please try again.');
    } on Exception catch (error) {
      logFailure('Unable to reach the server', error);
      throw const ApiException(_offline);
    }
  }

  /// Sends one POST request and turns connection problems into clear messages.
  Future<http.Response> _sendPost({
    required Uri uri,
    required String idToken,
    required Map<String, dynamic> body,
    required Map<String, String> headers,
  }) async {
    try {
      return await _client
          .post(
            uri,
            headers: {
              ...headers,
              'Accept': 'application/json',
              'Authorization': 'Bearer $idToken',
              'Content-Type': 'application/json',
            },
            body: jsonEncode(body),
          )
          .timeout(_requestTimeout);
    } on TimeoutException {
      throw const ApiException('This is taking too long. Please try again.');
    } on Exception catch (error) {
      logFailure('Unable to reach the server', error);
      throw const ApiException(_offline);
    }
  }

  /// Loads the saved travel preferences. The account ID makes sure that a
  /// switch to another account cannot mix them up.
  Future<Map<String, dynamic>> loadTravelPreferences(String uid) =>
      _getJson('/traveller-preferences', ownerUid: uid);

  /// Saves one change to the travel preferences and returns the updated ones.
  Future<Map<String, dynamic>> changeTravelPreferences(
    String uid,
    Map<String, dynamic> change,
  ) => _postJson('/traveller-preferences', body: change, ownerUid: uid);

  /// Deletes the account and everything stored for it on the server.
  Future<void> deleteAccount(String uid) async {
    await _postJson('/account/delete', body: const {}, ownerUid: uid);
  }

  /// Gets the sign-in token and refuses if a different account is signed in
  /// than the one asked for.
  Future<String> _getFirebaseIdToken({
    bool forceRefresh = false,
    String? ownerUid,
  }) async {
    final user = _firebaseAuth.currentUser;

    if (user == null || (ownerUid != null && user.uid != ownerUid)) {
      throw const ApiException(
        'You must be signed in to use this feature.',
        statusCode: 401,
      );
    }

    try {
      final idToken = await user.getIdToken(forceRefresh);

      if (idToken == null || idToken.trim().isEmpty) {
        throw const ApiException(
          _signInUnconfirmed,
          statusCode: 401,
        );
      }

      return idToken.trim();
    } on FirebaseAuthException catch (error) {
      logFailure('Unable to refresh the sign-in', error);
      throw ApiException(
        error.code == 'network-request-failed' ? _offline : _signInUnconfirmed,
        statusCode: 401,
      );
    }
  }

  /// Reads the reply as a JSON object. Error pages from the hosting service are
  /// not JSON, so they become a general error.
  Map<String, dynamic> _decodeResponse(http.Response response) {
    if (response.bodyBytes.isEmpty) {
      return <String, dynamic>{};
    }

    try {
      final decodedData = jsonDecode(utf8.decode(response.bodyBytes));

      if (decodedData is Map<String, dynamic>) {
        return decodedData;
      }

      if (decodedData is Map) {
        return Map<String, dynamic>.from(decodedData);
      }

      throw const ApiException(_unreadableReply);
    } on FormatException {
      if (response.statusCode < 200 || response.statusCode >= 300) {
        return {'detail': _serverFailed};
      }

      throw const ApiException(_unreadableReply);
    }
  }

  /// Closes the connections, unless the client was supplied from outside.
  void close() {
    if (_ownsClient) {
      _client.close();
    }
  }
}
