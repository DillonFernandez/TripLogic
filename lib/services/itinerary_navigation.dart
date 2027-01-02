// Opens itinerary routes in Google Maps.

import 'package:flutter/services.dart';
import 'package:trip_logic/models/conversation_message.dart';

class MapsLeg {
  const MapsLeg(this.label, this.url);
  final String label;
  final Uri url;
}

class ItineraryNavigation {
  static const _channel = MethodChannel('trip_logic/itinerary_navigation');
  static const _modes = {
    'driving': 'driving',
    'tuk-tuk': 'driving',
    'van': 'driving',
    'truck': 'driving',
    'bus': 'transit',
    'motorbike': 'two-wheeler',
    'walking': 'walking',
  };

  /// Whether the route is for a wheelchair, which Google Maps cannot navigate.
  static bool isWheelchairRoute(Map plan) =>
      plan['wheelchairRoute'] == true || plan['travelMode'] == 'wheelchair';

  /// Explains which mode Google Maps opens with and what it cannot do.
  static String explanation(Map plan) {
    final mode = plan['travelMode'];
    if (mode == 'bus') {
      return 'Google Maps opens one journey at a time, with Transit for buses and Walking for short walks. Transit can also show trains, which are not part of this plan, and it may find no bus. Its times do not return to Trip Logic.';
    }
    final selected = switch (_modes[mode]) {
      'walking' => 'Walking',
      'two-wheeler' => 'its motorbike mode',
      _ => 'Driving',
    };
    final carRoutes = mode == 'truck' || mode == 'tuk-tuk'
        ? 'It shows routes for cars, so check that they suit your $mode. '
        : '';
    return 'Google Maps will open with $selected selected. ${carRoutes}It calculates its own directions. Review the itinerary and its warnings before leaving.';
  }

  /// Returns the route of a backend itinerary, but only when it matches the
  /// current trip details.
  static Map? currentPlan(ConversationMessage message, int revision) {
    final data = message.data['navigationPlan'];
    if (message.origin != ConversationMessageOrigin.backend ||
        message.author != ConversationMessageAuthor.assistant ||
        message.type != ConversationMessageType.itinerary ||
        data is! Map ||
        data['revision'] != revision) {
      return null;
    }
    return data;
  }

  /// Splits the route of each day into Google Maps links. Each link covers four
  /// legs, which leaves at most three stops between its start and end. A bus
  /// plan gets one link for each leg, because Transit allows no stops on the way
  /// and a short leg may be walked. One bad point cancels them all, so no wrong
  /// route is offered.
  static List<MapsLeg> legs(Map plan) {
    final mode = _modes[plan['travelMode']];
    final days = plan['days'];
    if (mode == null || days is! List || isWheelchairRoute(plan)) return [];
    final legs = <MapsLeg>[];
    for (final day in days) {
      if (day is! Map || day['date'] is! String || day['points'] is! List) {
        return [];
      }
      final legModes = day['legModes'];
      final points = <String>[];
      final names = <String>[];
      final modes = <String>[];
      for (final (index, point) in (day['points'] as List).indexed) {
        if (point is! Map) return [];
        final lat = point['latitude'];
        final lon = point['longitude'];
        if (lat is! num ||
            lon is! num ||
            !lat.isFinite ||
            !lon.isFinite ||
            lat.abs() > 90 ||
            lon.abs() > 180) {
          return [];
        }
        final coordinate = '$lat,$lon';
        if (points.isNotEmpty && points.last == coordinate) continue;
        points.add(coordinate);
        names.add('${point['name']}');
        modes.add(
          legModes is List && index > 0 && index <= legModes.length
              ? _modes[legModes[index - 1]] ?? mode
              : mode,
        );
      }
      final byBus = mode == 'transit';
      final step = byBus ? 1 : 4;
      for (var start = 0; start + 1 < points.length; start += step) {
        final end = (start + step).clamp(0, points.length - 1);
        final legMode = byBus ? modes[end] : mode;
        legs.add(
          MapsLeg(
            byBus
                ? '${day['date']} · ${legMode == 'walking' ? 'Walk' : 'Bus'} to ${names[end]}'
                : '${day['date']} · Part ${start ~/ step + 1}',
            Uri.https('www.google.com', '/maps/dir/', {
              'api': '1',
              'origin': points[start],
              'destination': points[end],
              if (end > start + 1)
                'waypoints': points.sublist(start + 1, end).join('|'),
              'travelmode': legMode,
              if (legMode != 'transit') 'dir_action': 'navigate',
            }),
          ),
        );
      }
    }
    return legs;
  }

  /// Opens the link in the Google Maps app and returns false when it
  /// is not installed.
  static Future<bool> open(Uri uri) async =>
      await _channel.invokeMethod<bool>('openMaps', uri.toString()) ?? false;
}
