// Finds a well-known beach near one that has no free photo of its own.

import 'package:trip_logic/services/place_photos.dart';

/// Coast photos on Wikimedia Commons. The names, places and photos come from
/// Wikidata, which is free to use without credit.
const _beaches = [
  ('Arugam Bay', 6.8500, 81.8333, 'Arugam bay beach.jpg'),
  ('Bentota', 6.4292, 79.9942, 'Sri Lanka, Bentota, beach (1).JPG'),
  ('Goyambokka', 6.0093, 80.7807, 'Goyambokka beach - panoramio.jpg'),
  ('Hikkaduwa', 6.1347, 80.0997, 'Hikkaduwa beach beauty.jpg'),
  ('Mirissa', 5.9456, 80.4598, 'Mirissa-Plage (3).jpg'),
  ('Mount Lavinia', 6.8390, 79.8630, 'Mount Lavinia Beach in Sri Lanka.jpg'),
  ('Negombo', 7.2427, 79.8411, 'Negombo Beach, Sri Lanka.jpg'),
  ('Nilaveli', 8.6833, 81.2000, 'Nillaveli Beach.JPG'),
  ('Pasikudah', 7.9295, 81.5613, 'Pasikudah beach sri lanka.jpg'),
  ('Tangalle', 6.0240, 80.7911, 'Tangalle harbour.jpg'),
  ('Thambiluvil', 7.1333, 81.8500, 'Thambiluvil Beach.jpg'),
  ('Unawatuna', 6.0097, 80.2472, 'Unawatuna beach - panoramio.jpg'),
  ('Valvettithurai', 9.8167, 80.1667, 'Valvettithurai Beach.JPG'),
  ('Weligama', 5.9750, 80.4297, 'Weligama Beach in Sri Lanka.jpg'),
];

/// Words that show that a business near the beach is meant.
const _businesses = {
  'bar',
  'bungalow',
  'cabana',
  'cafe',
  'camp',
  'club',
  'guest',
  'homestay',
  'hostel',
  'hotel',
  'house',
  'inn',
  'lodge',
  'resort',
  'restaurant',
  'room',
  'school',
  'shop',
  'spa',
  'surf',
  'villa',
};

/// Whether a place is an open beach rather than a hotel or camp next to one.
bool isOpenBeach(String name, String types) =>
    placeWords(types).contains('beach') &&
    placeWords(name).intersection(_businesses).isEmpty;

/// The nearest known beach within 8 km, or null when there is none.
PlaceQuery? nearbyBeachPhoto(PlaceQuery place) {
  if (!place.hasPoint) return null;
  PlaceQuery? nearest;
  var best = 8000.0;
  for (final (name, latitude, longitude, file) in _beaches) {
    final away = distanceBetween(
      place.latitude!,
      place.longitude!,
      latitude,
      longitude,
    );
    if (away <= best) {
      best = away;
      nearest = PlaceQuery.file(name, file);
    }
  }
  return nearest;
}
