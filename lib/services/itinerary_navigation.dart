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
    'walking': 'walking',
    'cycling': 'bicycling',
  };

  static String? modeLabel(Map plan) => switch (_modes[plan['travelMode']]) {
    'driving' => 'Driving',
    'walking' => 'Walking',
    'bicycling' => 'Cycling',
    _ => null,
  };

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

  static List<MapsLeg> legs(Map plan) {
    final mode = _modes[plan['travelMode']];
    final days = plan['days'];
    if (mode == null || days is! List) return [];
    final legs = <MapsLeg>[];
    for (final day in days) {
      if (day is! Map || day['date'] is! String || day['points'] is! List) {
        return [];
      }
      final points = <String>[];
      for (final point in day['points'] as List) {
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
        if (points.isEmpty || points.last != coordinate) points.add(coordinate);
      }
      // Four legs per URL leaves at most three intermediate waypoints.
      for (var start = 0; start + 1 < points.length; start += 4) {
        final end = (start + 4).clamp(0, points.length - 1);
        legs.add(
          MapsLeg(
            '${day['date']} · Part ${start ~/ 4 + 1}',
            Uri.https('www.google.com', '/maps/dir/', {
              'api': '1',
              'origin': points[start],
              'destination': points[end],
              if (end > start + 1)
                'waypoints': points.sublist(start + 1, end).join('|'),
              'travelmode': mode,
              'dir_action': 'navigate',
            }),
          ),
        );
      }
    }
    return legs;
  }

  static Future<bool> open(Uri uri) async =>
      await _channel.invokeMethod<bool>('openMaps', uri.toString()) ?? false;
}
