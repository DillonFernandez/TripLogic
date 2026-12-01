import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/pages/main/home.dart';

void main() {
  test(
    'round trips current context including nested location and food fields',
    () {
      final location = {
        'displayName': 'Kandy',
        'localityName': 'Kandy',
        'source': 'searched',
        'latitude': 7.29,
        'longitude': 80.63,
        'providerPlaceId': 'provider-1',
        'countryCode': 'LK',
        'admin1': 'Central',
        'admin2': 'Kandy',
        'admin3': 'Kandy',
        'admin4': 'Town',
        'featureCode': 'PPL',
        'population': 100,
        'verified': true,
        'verificationCandidates': [],
      };
      final starting = {
        ...location,
        'verificationCandidates': [location],
      };
      final payload = <String, dynamic>{
        'schemaVersion': 1,
        'revision': 9,
        'stage': 'collecting',
        'startingLocation': starting,
        'tripStartDate': '2026-11-27',
        'tripEndDate': '2026-11-28',
        'dailyStartTime': '08:00:00',
        'dailyEndTime': '18:00:00',
        'availableTimeDescription': 'two days',
        'travelPartyDescription': 'family and colleagues',
        'travellerCount': 4,
        'travellerType': null,
        'travellerAges': [9, 9],
        'travelModes': ['driving'],
        'unresolvedTravelMode': 'train',
        'awaitingTripDecision': true,
        'requestGroups': [
          {
            'id': 'food',
            'kind': 'restaurant',
            'query': 'restaurants',
            'preferences': ['outdoors'],
            'cuisinePreferences': ['Sri Lankan'],
            'dietaryRequirements': ['vegetarian'],
            'foodAvoidances': ['seafood'],
            'mealIntents': ['lunch'],
            'requestedCount': 2,
            'searchLocation': location,
            'required': true,
            'selectedPlaceIds': ['place-1'],
          },
        ],
        'preferences': ['history'],
        'accessibilityNeeds': ['step-free access'],
        'avoidances': ['crowds'],
        'fixedPlaces': [
          {
            'id': 'end',
            'name': 'Kandy',
            'role': 'endPoint',
            'location': location,
            'notes': 'previously provided',
            'confirmed': true,
          },
        ],
        'selectedPlaceIds': ['place-1'],
        'missingFields': ['travelMode'],
        'uncertainties': ['Which mode?'],
        'confirmationSummary': null,
        'isConfirmed': false,
        'allowOverlongRoute': false,
        'requiresCompleteItinerary': true,
      };
      final context = TravelContext.fromJson(payload);
      expect(context.toJson(), payload);
      expect(context.copyWith().toJson(), payload);
      expect(context.startingLocation!.copyWith().toJson(), starting);
      expect(
        context.requestGroups.single.copyWith().toJson(),
        (payload['requestGroups'] as List).single,
      );
    },
  );

  test(
    'old records default missing fields without adding a traveller type',
    () {
      final restored = TravelContext.fromJson({
        'revision': 3,
        'missingFields': ['roomCount', 'tripPeriod'],
      });
      expect(restored.revision, 3);
      expect(restored.travellerType, isNull);
      expect(restored.travellerAges, isEmpty);
      expect(restored.missingFields, ['tripPeriod']);
    },
  );

  testWidgets('duplicate search titles return the tapped stable chat ID', (
    tester,
  ) async {
    String? selected;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) {
            return Scaffold(
              body: TextButton(
                onPressed: () async =>
                    selected = await Navigator.of(context).push<String>(
                      MaterialPageRoute(
                        builder: (_) => const ChatSearchPage(
                          selectedChatId: 'first',
                          chatHistory: [
                            SavedChatSearchEntry(
                              'first',
                              'Kandy trip',
                              'First transcript',
                              null,
                            ),
                            SavedChatSearchEntry(
                              'second',
                              'Kandy trip',
                              'Second transcript',
                              null,
                            ),
                          ],
                        ),
                      ),
                    ),
                child: const Text('Open search'),
              ),
            );
          },
        ),
      ),
    );
    await tester.tap(find.text('Open search'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'KANDY');
    await tester.pumpAndSettle();
    expect(find.text('Kandy trip'), findsNWidgets(2));
    expect(find.textContaining('Second transcript'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('second')));
    await tester.pumpAndSettle();
    expect(selected, 'second');
  });

  test(
    'late loading and pending snapshots do not replace saved terminal records',
    () {
      final loading = ConversationMessage.loading(
        id: 'loading_m1',
        turnId: 't1',
        sequence: 1,
      );
      final pending = ConversationMessage.travellerText(
        id: 'm1',
        turnId: 't1',
        sequence: 0,
        text: 'Request',
      );
      final nextLoading = ConversationMessage.loading(
        id: 'loading_m2',
        turnId: 't2',
        sequence: 3,
      );
      final result = ConversationMessage.assistant(
        id: 'answer',
        turnId: 't1',
        sequence: 1,
        type: ConversationMessageType.itinerary,
        text: 'Saved itinerary',
      );
      final delivered = pending.copyWith(
        deliveryStatus: ConversationMessageDeliveryStatus.delivered,
      );
      final merged = mergeConversationMessages(
        [nextLoading, delivered, result],
        [loading, pending, result],
      );
      expect(merged.map((message) => message.id), [
        'm1',
        'answer',
        'loading_m2',
      ]);
      expect(
        merged.first.deliveryStatus,
        ConversationMessageDeliveryStatus.delivered,
      );
      expect(shouldRenderConversationMessageText(result), isTrue);
      final error = ConversationMessage.fromFirestore(
        id: loading.id,
        data: {
          'turnId': 't1',
          'sequence': 1,
          'author': 'assistant',
          'origin': 'backend',
          'type': 'error',
          'text': 'Trip Logic could not complete this request.',
          'createdAt': '2026-11-27T00:00:00Z',
          'deliveryStatus': 'delivered',
        },
      );
      expect(
        mergeConversationMessages([error], [loading]).single.type,
        ConversationMessageType.error,
      );
    },
  );
}
