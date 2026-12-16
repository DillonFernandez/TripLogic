import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/pages/main/travel_preferences.dart';

void main() {
  testWidgets('manual edits, opt-out and reset are explicit controls', (
    tester,
  ) async {
    final changes = <Map<String, dynamic>>[];
    final manual = <String, String>{'museums': 'like'};
    var enabled = true;
    Map<String, dynamic> profile() => {
      'revision': 'v${changes.length}',
      'choices': [
        {'id': 'museums', 'label': 'Museums'},
        {'id': 'parks', 'label': 'Parks'},
      ],
      'manual': Map<String, dynamic>.of(manual),
      'learned': {'parks': 'like'},
      'learningEnabled': enabled,
    };
    await tester.pumpWidget(
      MaterialApp(
        home: TravelPreferencesPage(
          load: () async => profile(),
          change: (change) async {
            changes.add(change);
            switch (change['action']) {
              case 'setManual':
                manual[change['facet'] as String] = change['value'] as String;
              case 'removeManual':
                manual.remove(change['facet']);
              case 'setLearning':
                enabled = change['enabled'] as bool;
              case 'reset':
                manual.clear();
            }
            return profile();
          },
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Museums'), findsOneWidget);
    await tester.tap(find.byTooltip('Edit Museums'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save preference'));
    await tester.pumpAndSettle();
    expect(changes.single['revision'], 'v0');
    await tester.tap(find.byTooltip('Remove Museums'));
    await tester.pumpAndSettle();
    expect(find.text('No manual preferences yet.'), findsOneWidget);
    await tester.tap(find.text('Learn from my choices'));
    await tester.pumpAndSettle();
    expect(find.text('Prefer · Paused'), findsOneWidget);
    await tester.ensureVisible(find.text('Reset travel preferences'));
    await tester.tap(find.text('Reset travel preferences'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(changes, hasLength(3));
    await tester.tap(find.text('Reset travel preferences'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Reset preferences'));
    await tester.pumpAndSettle();
    expect(changes.last, containsPair('confirmed', true));
  });

  test('old chats omit the new field and a saved refusal stays false', () {
    expect(
      TravelContext.fromJson({}).toJson(),
      isNot(contains('useUsualPreferences')),
    );
    final saved = TravelContext.fromJson({'useUsualPreferences': false});
    expect(saved.copyWith().toJson()['useUsualPreferences'], isFalse);
    expect(
      saved.copyWith(useUsualPreferences: true).toJson()['useUsualPreferences'],
      isTrue,
    );
  });
}
