// Finds free photos of real places on Wikidata and Wikimedia Commons.

import 'dart:async';
import 'dart:collection';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:trip_logic/services/failure_log.dart';

/// The place a photo is wanted for. With coordinates, only photos of a place
/// right there are accepted.
@immutable
class PlaceQuery {
  const PlaceQuery(this.name, {this.latitude, this.longitude, this.address})
    : file = null;

  /// Asks for one known photo on Wikimedia Commons.
  const PlaceQuery.file(this.name, String this.file)
    : latitude = null,
      longitude = null,
      address = null;

  final String name;
  final double? latitude;
  final double? longitude;

  /// Helps to recognise photos that do not say where they were taken.
  final String? address;
  final String? file;

  bool get hasPoint => latitude != null && longitude != null;

  /// Identifies the place in the cache. Points are rounded to about 100 m.
  String get key => file != null
      ? 'file:$file'
      : '${placeWords(name).join(' ')}'
            '@${latitude?.toStringAsFixed(3)},${longitude?.toStringAsFixed(3)}';

  /// Two queries for the same place share one lookup.
  @override
  bool operator ==(Object other) => other is PlaceQuery && other.key == key;

  /// Matches the comparison above.
  @override
  int get hashCode => key.hashCode;
}

/// A photo with the details its licence asks to show.
@immutable
class PlacePhoto {
  const PlacePhoto({
    required this.title,
    required this.url,
    required this.author,
    required this.licence,
  });

  /// Reads a photo from the saved index.
  static PlacePhoto? fromJson(Object? json) => switch (json) {
    {
      'title': final String title,
      'url': final String url,
      'author': final String author,
      'licence': final String licence,
    } =>
      PlacePhoto(title: title, url: url, author: author, licence: licence),
    _ => null,
  };

  final String title;
  final String url;
  final String author;
  final String licence;

  /// The page of the photo on Wikimedia Commons.
  String get source =>
      'commons.wikimedia.org/wiki/File:${title.replaceAll(' ', '_')}';

  /// The same photo in the small standard width. Photos that are already small
  /// have only one size.
  String get smallUrl => url.replaceFirst('/960px-', '/330px-');

  /// The form in which the photo is saved.
  Map<String, String> toJson() => {
    'title': title,
    'url': url,
    'author': author,
    'licence': licence,
  };
}

/// Words that name a kind of place. Two places are never matched by these
/// words alone.
const _kinds = {
  'attraction',
  'bar',
  'beach',
  'botanic',
  'bridge',
  'cafe',
  'castle',
  'church',
  'city',
  'fall',
  'fort',
  'forest',
  'gallery',
  'garden',
  'guest',
  'hill',
  'hotel',
  'house',
  'inn',
  'island',
  'kovil',
  'lake',
  'lagoon',
  'lighthouse',
  'lodge',
  'market',
  'monastery',
  'mosque',
  'mount',
  'mountain',
  'museum',
  'national',
  'park',
  'peak',
  'point',
  'pub',
  'relic',
  'reserve',
  'resort',
  'restaurant',
  'river',
  'rock',
  'royal',
  'sacred',
  'sanctuary',
  'spa',
  'stupa',
  'temple',
  'town',
  'vihara',
  'viharaya',
  'view',
  'viewpoint',
  'villa',
  'waterfall',
  'zoo',
};
const _ignored = {'the', 'of', 'at', 'in', 'on', 'and', 'by', 'sri', 'lanka'};

/// Places that cover a large area, so their photos are taken further apart.
const _wide = {
  'beach',
  'fall',
  'forest',
  'lagoon',
  'lake',
  'mountain',
  'national',
  'park',
  'river',
  'waterfall',
};

/// Parts of an address that do not tell where in the country a place is.
const _addressWords = {
  'district',
  'lane',
  'main',
  'mawatha',
  'province',
  'rd',
  'road',
  'st',
  'street',
};

/// Splits a place name into comparable words, without accents, plurals or
/// words that carry no meaning.
Set<String> placeWords(String name) {
  const accents = 'àáâãäåāăçćčèéêëēėęìíîïīñńòóôõöøōŏšśşùúûüūŭýÿžźżḍḷṃṇṅṭ';
  const plain = 'aaaaaaaaccceeeeeeeiiiiinnoooooooosssuuuuuuyyzzzdlmnnt';
  final text = name.toLowerCase().split('').map((letter) {
    final index = accents.indexOf(letter);
    return index < 0 ? letter : plain[index];
  }).join();
  return {
    for (final word
        in text
            .replaceAll(RegExp("['’]s\\b"), '')
            .split(RegExp(r'[^\p{L}\p{N}]+', unicode: true)))
      if (word.isNotEmpty && !_ignored.contains(word))
        switch (word) {
          'botanical' => 'botanic',
          'arches' => 'arch',
          'beaches' => 'beach',
          'galleries' => 'gallery',
          _ =>
            word.length > 4 && word.endsWith('s') && !word.endsWith('ss')
                ? word.substring(0, word.length - 1)
                : word,
        },
  };
}

/// Tells whether two names mean the same place, from 0 for no to 1 for sure.
/// They must share a word that is more than a kind of place, such as "Tooth".
double placeNameMatch(String wanted, String found) {
  final a = placeWords(wanted);
  final b = placeWords(found);
  final shared = a.intersection(b);
  if (shared.difference(_kinds).isEmpty) return 0;
  return shared.length / a.union(b).length;
}

/// The distance between two points in metres.
double distanceBetween(double lat1, double lon1, double lat2, double lon2) {
  const degree = math.pi / 180;
  final x = (lon2 - lon1) * degree * math.cos((lat1 + lat2) / 2 * degree);
  final y = (lat2 - lat1) * degree;
  return math.sqrt(x * x + y * y) * 6371000;
}

/// Whether a point lies in Sri Lanka, with a small margin around the coast.
bool _inSriLanka(double latitude, double longitude) =>
    latitude > 5.8 && latitude < 9.95 && longitude > 79.4 && longitude < 82;

/// Thrown when the service could not be asked, so the answer stays unknown.
class _Unavailable implements Exception {}

class PlacePhotoService {
  PlacePhotoService({
    http.Client? client,
    Directory? folder,
    this.retryDelay = const Duration(seconds: 2),
  }) : _client = client ?? http.Client(),
       _folder =
           folder ?? Directory('${Directory.systemTemp.path}/place_photos');

  /// The service that the whole app shares.
  static PlacePhotoService instance = PlacePhotoService();

  static const _headers = {
    'User-Agent':
        'TripLogic/1.0 (Android travel planner, student project; '
        'support@triplogic.app) dart-http/1',
    'Accept-Encoding': 'gzip',
  };
  static const _timeout = Duration(seconds: 12);
  static const _missingFor = Duration(days: 14);
  static const _knownFor = Duration(days: 90);
  static const _sameTime = 3;
  static const _memoryLimit = 24 * 1024 * 1024;
  static const _diskLimit = 60 * 1024 * 1024;

  final http.Client _client;
  final Directory _folder;
  final Duration retryDelay;

  final _index = <String, _Entry>{};
  final _lookups = <String, Future<PlacePhoto?>>{};
  final _downloads = <String, Future<Uint8List?>>{};
  final _memory = <String, Uint8List>{};
  int _memorySize = 0;
  int _active = 0;
  final _queue = Queue<Completer<void>>();
  DateTime _pausedUntil = DateTime.fromMillisecondsSinceEpoch(0);
  Future<void>? _loading;
  Timer? _saving;

  /// The photo if it is already known, without waiting.
  PlacePhoto? known(PlaceQuery place) => _index[place.key]?.photo;

  /// Whether a search already ended without an accurate photo.
  bool missing(PlaceQuery place) => switch (_index[place.key]) {
    final entry? => entry.photo == null,
    null => false,
  };

  /// The image data if it is already in memory, without waiting.
  Uint8List? loaded(String url) => _memory[url];

  /// Every photo found so far, for the credits.
  List<PlacePhoto> get photos => {
    for (final photo in _index.values.map((entry) => entry.photo).nonNulls)
      photo.title: photo,
  }.values.toList();

  /// Finds the photo of a place, or null when no accurate one exists or the
  /// service cannot be reached. Requests for the same place share one lookup.
  Future<PlacePhoto?> find(PlaceQuery place) {
    if (placeWords(place.name).isEmpty) return Future.value();
    return _lookups.putIfAbsent(
      place.key,
      () => _find(place).whenComplete(() {
        unawaited(_lookups.remove(place.key));
      }),
    );
  }

  /// Uses the saved answer while it is fresh. A failed request is not saved,
  /// so the place is tried again the next time it is shown.
  Future<PlacePhoto?> _find(PlaceQuery place) async {
    await (_loading ??= _readIndex());
    final saved = _index[place.key];
    if (saved != null && saved.isFresh) return saved.photo;
    try {
      final photo = switch (place.file) {
        final file? => await _file(file),
        null when place.hasPoint => await _nearPoint(place),
        null => await _byName(place.name),
      };
      _index[place.key] = _Entry(photo, DateTime.now());
      _saveIndex();
      return photo;
    } on _Unavailable {
      return saved?.photo;
    } catch (error) {
      logFailure('Unable to find a place photo', error);
      return saved?.photo;
    }
  }

  /// Looks for the place on the map, then by its name, then among the photos
  /// that were taken there and last among all photos with its name. A step whose service is down is skipped, but
  /// then "no photo" is not certain and must not be saved.
  Future<PlacePhoto?> _nearPoint(PlaceQuery place) async {
    if (!_inSriLanka(place.latitude!, place.longitude!)) return null;
    var certain = true;
    final checked = <String>{};
    for (final step in [
      () => _onMap(place, checked),
      () => _namedNearby(place, checked),
      () => _takenNearby(place),
      () => _withName(place),
    ]) {
      try {
        final photo = await step();
        if (photo != null) return photo;
      } on _Unavailable {
        certain = false;
      }
    }
    return certain ? null : throw _Unavailable();
  }

  /// Compares the place with everything Wikidata knows within a short distance.
  /// Entries without a photo are noted in [checked].
  Future<PlacePhoto?> _onMap(PlaceQuery place, Set<String> checked) async {
    final lat = place.latitude!;
    final lon = place.longitude!;
    final near = await _api('www.wikidata.org', {
      'action': 'query',
      'generator': 'geosearch',
      'ggscoord': '$lat|$lon',
      'ggsradius': '1500',
      'ggslimit': '50',
      'prop': 'entityterms|coordinates',
      'wbetterms': 'label|alias',
      'wbetlanguage': 'en',
      'colimit': '50',
    });
    final matches = <(double, String)>[];
    for (final page in _pages(near)) {
      final terms = page['entityterms'];
      final id = page['title'];
      if (terms is! Map || id is! String) continue;
      final score = [...?terms['label'] as List?, ...?terms['alias'] as List?]
          .fold(
            0.0,
            (best, name) => math.max(best, placeNameMatch(place.name, '$name')),
          );
      final point = (page['coordinates'] as List?)?.firstOrNull;
      final away = point is Map
          ? distanceBetween(
              lat,
              lon,
              (point['lat'] as num).toDouble(),
              (point['lon'] as num).toDouble(),
            )
          : 1500.0;
      if (score >= .6 && (away <= 700 || score >= .99)) {
        matches.add((score - away / 10000, id));
      }
    }
    matches.sort((a, b) => b.$1.compareTo(a.$1));
    for (final (_, id) in matches.take(2)) {
      final photo = await _ofEntity(id);
      if (photo != null) return photo;
      checked.add(id);
    }
    return null;
  }

  /// Searches for the name and accepts only an entry that lies at the place and
  /// was not [checked] before.
  Future<PlacePhoto?> _namedNearby(
    PlaceQuery place,
    Set<String> checked,
  ) async {
    final ids = await _search(place.name, .6);
    if (ids.isEmpty) return null;
    final claims = await _claims(ids);
    for (final id in ids) {
      if (_claim(claims[id], 'P625') case {
        'latitude': final num lat,
        'longitude': final num lon,
      }) {
        final away = distanceBetween(
          place.latitude!,
          place.longitude!,
          lat.toDouble(),
          lon.toDouble(),
        );
        if (away > (_isWide(place) ? 2500 : 1000)) continue;
        if (checked.contains(id)) continue;
        final photo = await _ofEntity(id, claims[id]);
        if (photo != null) return photo;
      }
    }
    return null;
  }

  /// The Wikidata entries whose name matches at least this well.
  Future<List<String>> _search(String name, double match) async {
    final found = await _api('www.wikidata.org', {
      'action': 'wbsearchentities',
      'search': name,
      'language': 'en',
      'type': 'item',
      'limit': '10',
    });
    return [
      for (final hit in found['search'] as List? ?? const [])
        if (hit case {
          'id': final String id,
          'match': {'text': final String text},
        } when placeNameMatch(name, text) >= match)
          id,
    ];
  }

  /// Whether the place covers a large area.
  static bool _isWide(PlaceQuery place) =>
      placeWords(place.name).intersection(_wide).isNotEmpty;

  /// Looks for a photo that was taken at the place and carries its name.
  Future<PlacePhoto?> _takenNearby(PlaceQuery place) async {
    final found = await _api('commons.wikimedia.org', {
      'action': 'query',
      'generator': 'geosearch',
      'ggscoord': '${place.latitude}|${place.longitude}',
      'ggsradius': _isWide(place) ? '1500' : '400',
      'ggslimit': '50',
      'ggsnamespace': '6',
      ..._imageDetails,
    });
    return _best(place.name, _pages(found));
  }

  /// Searches all photos for the name. A photo counts only when it was taken at
  /// the place, or when it has no position but names the same town.
  Future<PlacePhoto?> _withName(PlaceQuery place) async {
    final wanted = placeWords(place.name);
    if (wanted.difference(_kinds).isEmpty) return null;
    final found = await _api('commons.wikimedia.org', {
      'action': 'query',
      'generator': 'search',
      'gsrsearch': '"${place.name.replaceAll('"', ' ')}" "Sri Lanka"',
      'gsrnamespace': '6',
      'gsrlimit': '30',
      ..._imageDetails,
      'prop': 'imageinfo|coordinates',
      'colimit': '30',
    });
    final town = placeWords(place.address ?? '')
      ..removeAll(_addressWords)
      ..removeAll(_kinds)
      ..removeWhere((word) => word.contains(RegExp(r'\d')));
    return _best(
      place.name,
      _pages(found).where((page) {
        final point = (page['coordinates'] as List?)?.firstOrNull;
        if (point case {'lat': final num lat, 'lon': final num lon}) {
          return distanceBetween(
                place.latitude!,
                place.longitude!,
                lat.toDouble(),
                lon.toDouble(),
              ) <=
              (_isWide(place) ? 2500 : 700);
        }
        final info = (page['imageinfo'] as List?)?.firstOrNull;
        final details = info is Map ? info['extmetadata'] : null;
        return placeWords(
          '${page['title']} ${_text(details, 'Categories')} '
          '${_text(details, 'ImageDescription')}',
        ).intersection(town).isNotEmpty;
      }),
    );
  }

  /// The usable photo whose title fits the name best. A photo in a category
  /// with exactly this name counts too.
  static PlacePhoto? _best(String name, Iterable<Map> pages) {
    final wanted = placeWords(name);
    if (wanted.difference(_kinds).isEmpty) return null;
    PlacePhoto? best;
    var bestExtra = 99;
    for (final page in pages) {
      final photo = _photo(page);
      if (photo == null) continue;
      final words = placeWords(photo.title);
      var extra = words.length - wanted.length;
      if (!words.containsAll(wanted)) {
        final info = (page['imageinfo'] as List).first as Map;
        final categories = _text(info['extmetadata'], 'Categories').split('|');
        if (!categories.any((item) => placeNameMatch(name, item) >= .99)) {
          continue;
        }
        extra = 50;
      }
      if (extra < bestExtra) {
        best = photo;
        bestExtra = extra;
      }
    }
    return best;
  }

  /// Finds a town or region by its name alone. Only places in Sri Lanka count,
  /// a name shared by places far apart gets no photo, and the photo must carry
  /// the name, because some towns have a picture of something else.
  Future<PlacePhoto?> _byName(String name) async {
    final ids = await _search(name, .99);
    if (ids.isEmpty) return null;
    final claims = await _claims(ids);
    final inside = <(double, double, String)>[];
    for (final id in ids) {
      final entity = claims[id];
      final point = _claim(entity, 'P625');
      if (point is! Map || _claim(entity, 'P18') is! String) continue;
      final lat = (point['latitude'] as num).toDouble();
      final lon = (point['longitude'] as num).toDouble();
      if (_inSriLanka(lat, lon)) {
        inside.add((lat, lon, _claim(entity, 'P18') as String));
      }
    }
    if (inside.isEmpty) return null;
    final (lat, lon, file) = inside.first;
    if (inside.any((p) => distanceBetween(lat, lon, p.$1, p.$2) > 30000)) {
      return null;
    }
    final photo = await _file(file);
    return photo != null &&
            placeWords(photo.title).intersection(placeWords(name)).isNotEmpty
        ? photo
        : null;
  }

  /// The main photo of a Wikidata entry. Without a usable one, a photo from its
  /// category or one that is marked as showing it is taken.
  Future<PlacePhoto?> _ofEntity(String id, [Object? known]) async {
    final entity = known ?? (await _claims([id]))[id];
    if (_claim(entity, 'P18') case final String file) {
      final photo = await _file(file);
      if (photo != null) return photo;
    }
    final category = _claim(entity, 'P373');
    if (category is String) {
      final found = await _api('commons.wikimedia.org', {
        'action': 'query',
        'generator': 'categorymembers',
        'gcmtitle': 'Category:$category',
        'gcmtype': 'file',
        'gcmlimit': '30',
        ..._imageDetails,
      });
      final photo = _best(category, _pages(found));
      if (photo != null) return photo;
    }
    final found = await _api('commons.wikimedia.org', {
      'action': 'query',
      'generator': 'search',
      'gsrsearch': 'haswbstatement:P180=$id',
      'gsrnamespace': '6',
      'gsrlimit': '10',
      ..._imageDetails,
    });
    return _pages(found).map(_photo).nonNulls.firstOrNull;
  }

  /// Loads the facts of several Wikidata entries at once.
  Future<Map> _claims(List<String> ids) async {
    final result = await _api('www.wikidata.org', {
      'action': 'wbgetentities',
      'ids': ids.join('|'),
      'props': 'claims',
    });
    return result['entities'] as Map? ?? const {};
  }

  /// Reads the preferred value of one fact, or the first one.
  static Object? _claim(Object? entity, String property) {
    if (entity is! Map || entity['claims'] is! Map) return null;
    final values = (entity['claims'] as Map)[property];
    if (values is! List || values.isEmpty) return null;
    final value = values.firstWhere(
      (item) => item is Map && item['rank'] == 'preferred',
      orElse: () => values.first,
    );
    return switch (value) {
      {'mainsnak': {'datavalue': {'value': final Object found}}} => found,
      _ => null,
    };
  }

  static const _imageDetails = {
    'prop': 'imageinfo',
    'iiprop': 'url|size|mime|extmetadata',
    'iiurlwidth': '960',
    'iiextmetadatafilter':
        'Artist|LicenseShortName|Categories|ImageDescription',
  };

  /// Loads the address, author and licence of one file.
  Future<PlacePhoto?> _file(String name) async {
    final result = await _api('commons.wikimedia.org', {
      'action': 'query',
      'titles': 'File:$name',
      'redirects': '1',
      ..._imageDetails,
    });
    return _pages(result).map(_photo).nonNulls.firstOrNull;
  }

  static final _notAPhoto = RegExp(
    r'\b(montage|collage|map|logo|flag|seal|coat of arms|diagram|plan|locator|chart|stamp|'
    r'drawing|painting|engraving|sketch|poster|document|signature|1[5-9]\d\d)\b',
    caseSensitive: false,
  );
  static final _freeLicence = RegExp(
    r'^(cc0|cc[ -]by([ -]sa)?([ -]\d|$)|public domain|pd|no restrictions|'
    r'fal|free art|attribution|gfdl|ogl)',
    caseSensitive: false,
  );

  /// Accepts a file only when it is a real, large enough photo under a free
  /// licence with a known author.
  static PlacePhoto? _photo(Map page) {
    final info = (page['imageinfo'] as List?)?.firstOrNull;
    final title = page['title'];
    if (info is! Map || title is! String) return null;
    final width = info['width'];
    final height = info['height'];
    final url = info['thumburl'] ?? info['url'];
    if (width is! int || height is! int || url is! String) return null;
    final shape = width / height;
    if (width < 480 || height < 320 || shape < .5 || shape > 2.8) return null;
    if (!const {
      'image/jpeg',
      'image/webp',
      'image/png',
    }.contains(info['mime'])) {
      return null;
    }
    final name = title
        .replaceFirst(RegExp('^File:'), '')
        .replaceFirst(RegExp(r'\.\w{3,4}$'), '');
    if (_notAPhoto.hasMatch(name)) return null;
    final licence = _plain(info['extmetadata'], 'LicenseShortName');
    if (!_freeLicence.hasMatch(licence) ||
        RegExp(r'\b(nc|nd)\b', caseSensitive: false).hasMatch(licence)) {
      return null;
    }
    final author = _plain(info['extmetadata'], 'Artist');
    final open = RegExp(
      r'^(cc0|public domain|pd|no restrictions)',
      caseSensitive: false,
    );
    if (author.isEmpty && !open.hasMatch(licence)) return null;
    return PlacePhoto(
      title: title.replaceFirst(RegExp('^File:'), ''),
      url: Uri.parse(
        url,
      ).replace(query: '').toString().replaceFirst(RegExp(r'\?$'), ''),
      author: author.isEmpty ? 'Unknown author' : author,
      licence: licence == 'FAL' ? 'Free Art License' : licence,
    );
  }

  /// Reads one detail of a file as short plain text.
  static String _plain(Object? metadata, String name) {
    final text = _text(metadata, name);
    return text.length > 80 ? '${text.substring(0, 79)}…' : text;
  }

  /// Reads one detail of a file without the web formatting.
  static String _text(Object? metadata, String name) {
    if (metadata is! Map || metadata[name] is! Map) return '';
    return '${(metadata[name] as Map)['value'] ?? ''}'
        .replaceAll(RegExp('<[^>]*>'), ' ')
        .replaceAll('&amp;', '&')
        .replaceAll('&quot;', '"')
        .replaceAll('&#039;', "'")
        .replaceAll('&nbsp;', ' ')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
  }

  /// The result pages of a query.
  static Iterable<Map> _pages(Map result) =>
      ((result['query'] as Map?)?['pages'] as List? ?? const [])
          .whereType<Map>();

  /// Asks one of the two services. An overloaded service answers with an error
  /// inside a normal reply, so that is tried again too.
  Future<Map> _api(String host, Map<String, String> query) async {
    final uri = Uri.https(host, '/w/api.php', {
      ...query,
      'format': 'json',
      'formatversion': '2',
    });
    for (var attempt = 1; ; attempt++) {
      final body = await _get(uri);
      final Object? result;
      try {
        result = jsonDecode(utf8.decode(body));
      } on FormatException {
        throw _Unavailable();
      }
      if (result is Map && result['error'] == null) return result;
      if (result is! Map || attempt >= 3) throw _Unavailable();
      await Future<void>.delayed(retryDelay * attempt);
    }
  }

  /// Loads one address with a time limit and up to three tries. When the
  /// service asks to slow down, every request waits for as long as it says.
  Future<Uint8List> _get(Uri uri) async {
    for (var attempt = 1; ; attempt++) {
      if (DateTime.now().isBefore(_pausedUntil)) throw _Unavailable();
      await _enter();
      http.Response response;
      try {
        response = await _client.get(uri, headers: _headers).timeout(_timeout);
      } on Exception {
        if (attempt >= 2) throw _Unavailable();
        await Future<void>.delayed(retryDelay);
        continue;
      } finally {
        _leave();
      }
      if (response.statusCode == 200) return response.bodyBytes;
      if (response.statusCode == 429 || response.statusCode == 503) {
        final wait = int.tryParse(response.headers['retry-after'] ?? '') ?? 60;
        _pausedUntil = DateTime.now().add(
          Duration(seconds: wait.clamp(5, 900)),
        );
        throw _Unavailable();
      }
      if (response.statusCode < 500 || attempt >= 3) throw _Unavailable();
      await Future<void>.delayed(retryDelay * attempt);
    }
  }

  /// Waits until fewer than three requests are running.
  Future<void> _enter() async {
    while (_active >= _sameTime) {
      final turn = Completer<void>();
      _queue.add(turn);
      await turn.future;
    }
    _active++;
  }

  /// Lets the next waiting request start.
  void _leave() {
    _active--;
    if (_queue.isNotEmpty) _queue.removeFirst().complete();
  }

  /// Returns the image data from memory, the phone's storage or the network.
  Future<Uint8List?> image(String url) {
    final ready = _memory.remove(url);
    if (ready != null) {
      _memory[url] = ready;
      return SynchronousFuture(ready);
    }
    return _downloads.putIfAbsent(
      url,
      () => _image(url).whenComplete(() {
        unawaited(_downloads.remove(url));
      }),
    );
  }

  /// Loads an image that is not in memory and keeps it for later.
  Future<Uint8List?> _image(String url) async {
    final file = File('${_folder.path}/${_fileName(url)}');
    try {
      if (await file.exists()) {
        final bytes = await file.readAsBytes();
        if (bytes.length > 100) {
          unawaited(
            file.setLastModified(DateTime.now()).then((_) {}, onError: (_) {}),
          );
          return _remember(url, bytes);
        }
      }
    } on FileSystemException {
      // The photo is loaded again below.
    }
    try {
      final bytes = await _get(Uri.parse(url));
      if (!_isImage(bytes)) return null;
      _remember(url, bytes);
      try {
        await _folder.create(recursive: true);
        await file.writeAsBytes(bytes, flush: true);
      } on FileSystemException {
        // A full phone only means that the photo is not kept.
      }
      return bytes;
    } on _Unavailable {
      return null;
    }
  }

  /// Whether the data starts like a JPEG, PNG or WebP file.
  static bool _isImage(Uint8List bytes) =>
      bytes.length > 100 &&
      (bytes[0] == 0xFF && bytes[1] == 0xD8 ||
          bytes[0] == 0x89 && bytes[1] == 0x50 ||
          bytes[0] == 0x52 && bytes[1] == 0x49 && bytes[8] == 0x57);

  /// Keeps recently used images in memory and drops the oldest ones.
  Uint8List _remember(String url, Uint8List bytes) {
    _memory[url] = bytes;
    _memorySize += bytes.length;
    while (_memorySize > _memoryLimit && _memory.length > 1) {
      _memorySize -= _memory.remove(_memory.keys.first)!.length;
    }
    return bytes;
  }

  /// A short file name that is the same for the same address.
  static String _fileName(String url) {
    var hash = 0x811C9DC5;
    var second = 5381;
    for (final unit in url.codeUnits) {
      hash = ((hash ^ unit) * 0x01000193) & 0xFFFFFFFF;
      second = (second * 33 + unit) & 0xFFFFFFFF;
    }
    return '${hash.toRadixString(16)}${second.toRadixString(16)}.img';
  }

  /// Reads the saved answers and removes old images when they take too much
  /// space.
  Future<void> _readIndex() async {
    try {
      final file = File('${_folder.path}/places.json');
      if (await file.exists()) {
        final saved = jsonDecode(await file.readAsString());
        if (saved is Map) {
          for (final MapEntry(:key, :value) in saved.entries) {
            if (value case {'at': final int at}) {
              _index['$key'] = _Entry(
                PlacePhoto.fromJson(value['photo']),
                DateTime.fromMillisecondsSinceEpoch(at),
              );
            }
          }
        }
      }
    } on Exception {
      _index.clear();
    }
    unawaited(_trim());
  }

  /// Saves the answers shortly after the last change.
  void _saveIndex() {
    _saving?.cancel();
    _saving = Timer(const Duration(seconds: 1), () async {
      try {
        await _folder.create(recursive: true);
        await File('${_folder.path}/places.json').writeAsString(
          jsonEncode({
            for (final MapEntry(:key, :value) in _index.entries)
              key: {
                'at': value.at.millisecondsSinceEpoch,
                'photo': value.photo?.toJson(),
              },
          }),
        );
      } on FileSystemException {
        // The answers are only a cache and can be looked up again.
      }
    });
  }

  /// Deletes the images that were not used for the longest time.
  Future<void> _trim() async {
    try {
      if (!await _folder.exists()) return;
      final files = <(File, FileStat)>[
        await for (final item in _folder.list())
          if (item is File && item.path.endsWith('.img'))
            (item, await item.stat()),
      ]..sort((a, b) => a.$2.modified.compareTo(b.$2.modified));
      var size = files.fold(0, (sum, item) => sum + item.$2.size);
      for (final (file, stat) in files) {
        if (size <= _diskLimit) break;
        await file.delete();
        size -= stat.size;
      }
    } on FileSystemException {
      // Android also clears this folder by itself when space runs out.
    }
  }
}

class _Entry {
  const _Entry(this.photo, this.at);

  final PlacePhoto? photo;
  final DateTime at;

  /// Whether the answer is recent enough. "No photo" is checked again sooner,
  /// because someone may have added one.
  bool get isFresh =>
      DateTime.now().difference(at) <
      (photo == null
          ? PlacePhotoService._missingFor
          : PlacePhotoService._knownFor);
}
