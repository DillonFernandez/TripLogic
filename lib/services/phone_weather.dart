// Loads weather on the phone for places the backend asks about.

import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

class PhoneWeather {
  const PhoneWeather(this._client);

  final http.Client _client;

  static const int _maximumPlacesPerRequest = 25;
  static const Duration _timeout = Duration(seconds: 6);
  static final RegExp _date = RegExp(r'^\d{4}-\d{2}-\d{2}$');

  static const String _current =
      'temperature_2m,apparent_temperature,precipitation,rain,showers,'
      'weather_code,wind_speed_10m,wind_gusts_10m';
  static const String _hourly =
      'temperature_2m,apparent_temperature,precipitation_probability,'
      'precipitation,rain,showers,weather_code,visibility,'
      'wind_speed_10m,wind_gusts_10m';

  /// Loads the weather for all requested places, with places that share dates
  /// in one request. Open-Meteo counts free use by network address and hosted
  /// servers share one with strangers, so each phone loads its own weather.
  Future<List<Map<String, dynamic>>> load(List<Object?> lookups) async {
    final groups = <(String, String), List<Map<String, dynamic>>>{};
    for (final lookup in lookups.whereType<Map<String, dynamic>>()) {
      if (lookup case {
        'id': String _,
        'latitude': num _,
        'longitude': num _,
        'startDate': final String start,
        'endDate': final String end,
      } when _date.hasMatch(start) && _date.hasMatch(end)) {
        groups.putIfAbsent((start, end), () => []).add(lookup);
      }
    }
    final results = await Future.wait([
      for (final MapEntry(key: (start, end), value: places) in groups.entries)
        for (var i = 0; i < places.length; i += _maximumPlacesPerRequest)
          _loadPlaces(
            places.skip(i).take(_maximumPlacesPerRequest).toList(),
            start,
            end,
          ),
    ]);
    return results.expand((group) => group).toList();
  }

  /// Loads up to 25 places at once and tries a second time after a slow answer
  /// or a failed connection. One place comes back alone, several as a list in
  /// the same order, and places without weather are reported as empty.
  Future<List<Map<String, dynamic>>> _loadPlaces(
    List<Map<String, dynamic>> places,
    String start,
    String end,
  ) async {
    final uri = Uri.https('api.open-meteo.com', '/v1/forecast', {
      'latitude': places.map((place) => place['latitude']).join(','),
      'longitude': places.map((place) => place['longitude']).join(','),
      'timezone': 'Asia/Colombo',
      'start_date': start,
      'end_date': end,
      'current': _current,
      'hourly': _hourly,
    });
    List<Object?> weather = const [];
    for (var attempt = 0; attempt < 2 && weather.isEmpty; attempt++) {
      try {
        final response = await _client.get(uri).timeout(_timeout);
        if (response.statusCode == 200) {
          final decoded = jsonDecode(utf8.decode(response.bodyBytes));
          weather = decoded is List ? decoded : [decoded];
        } else if (response.statusCode < 500) {
          break;
        }
      } on FormatException {
        break;
      } on Exception {
        continue;
      }
    }
    return [
      for (final (index, place) in places.indexed)
        {
          'id': place['id'],
          'weather': weather.length == places.length
              ? _usedParts(weather[index])
              : null,
        },
    ];
  }

  /// Keeps only the parts the backend reads, so nothing else is uploaded.
  static Map<String, Object?>? _usedParts(Object? weather) =>
      weather is Map<String, dynamic>
      ? {
          for (final part in const ['timezone', 'current', 'hourly'])
            part: weather[part],
        }
      : null;
}
