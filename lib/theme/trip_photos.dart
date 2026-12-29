// Names the bundled photos and records who took them.

/// A photo that ships with the app. They all come from Wikimedia Commons and
/// were cropped and compressed.
enum TripPhoto {
  sigiriya(
    'sigiriya',
    'Sigiriya from Pidurangala 2023.jpg',
    'Zarniwoop und Zarquon',
    'CC BY-SA 4.0',
  ),
  sigiriyaGarden(
    'sigiriya_garden',
    'Climbing Lion rock fortress (30551073942).jpg',
    'Jean-Marc Astesana from Voisins le Bretonneux, France',
    'CC BY-SA 2.0',
  ),
  bridge(
    'bridge',
    'Nine Arch Bridge in Ella.jpg',
    'Dilshan255',
    'CC BY-SA 4.0',
  ),
  bridgeTall(
    'bridge_tall',
    'Nine Arch Bridge in Ella.jpg',
    'Dilshan255',
    'CC BY-SA 4.0',
  ),
  lighthouse(
    'lighthouse',
    'By the lighthouse - panoramio.jpg',
    'Pavan Lulla',
    'CC BY 3.0',
  ),
  lighthouseDusk(
    'lighthouse_dusk',
    'Galle Lighthouse 1.jpg',
    'Philip Nalangan',
    'CC BY 4.0',
  ),
  palms('palms', 'Unawatuna.jpg', 'Bernard Gagnon', 'CC BY-SA 3.0'),
  temple('temple', 'Kandy - 55326817615.jpg', 'xiquinhosilva', 'CC BY 4.0'),
  ruins('ruins', 'Polonnaruwa 02.jpg', 'Bernard Gagnon', 'CC BY-SA 3.0'),
  kandyLake(
    'kandy_lake',
    'Kandy - 0998764958.jpg',
    'xiquinhosilva',
    'CC BY 4.0',
  ),
  hills(
    'hills',
    'Knuckles Mountain Range in Kandy.jpg',
    'Patali',
    'CC BY-SA 3.0',
  ),
  tea('tea', 'Morning dew mist.jpg', 'Kapila Perera', 'CC BY-SA 4.0'),
  beach(
    'beach',
    'Sunset in Mirissa 5 March 2023, Sri Lanka.jpg',
    'Alexey Komarov',
    'CC BY-SA 4.0',
  ),
  stupa(
    'stupa',
    'SL Anuradhapura asv2020-01 img11 Ruwanwelisaya Stupa.jpg',
    'A.Savin',
    'Free Art License',
  ),
  stupaDusk(
    'stupa_dusk',
    'Ruwan weliseya 3.jpg',
    'Dhanura Munasinghe',
    'CC BY-SA 4.0',
  ),
  museum(
    'museum',
    'SL Colombo asv2020-01 img10 National Museum.jpg',
    'A.Savin',
    'Free Art License',
  ),
  garden(
    'garden',
    'Hakgale botanical garden 2017-10-23 (7).jpg',
    'Z thomas',
    'CC BY-SA 4.0',
  ),
  rice('rice', 'Lamprais (2).jpg', 'Dan arndt', 'CC BY-SA 4.0'),
  curries(
    'curries',
    'Sri Lanka Trip -104 (32115057607).jpg',
    'Weldon Kennedy from London, UK',
    'CC BY 2.0',
  ),
  thali('thali', 'Lunch Meals.jpg', 'Dhivya Bharathi Official', 'CC BY-SA 4.0'),
  seafood(
    'seafood',
    'Buttery Green Crab Legs.jpg',
    'Eatgreencrabs',
    'CC BY-SA 4.0',
  ),
  hotel('hotel', 'Coconut trees and pool.jpg', 'Itsnamina', 'CC BY-SA 4.0'),
  colombo(
    'colombo',
    'Wekanda, Colombo, Sri Lanka - panoramio (23).jpg',
    'Samee Shafeeg',
    'CC BY 3.0',
  ),
  island(
    'island',
    'Sri Lanka (MODIS 2025-02-22).jpg',
    'MODIS Land Rapid Response Team, NASA GSFC',
    'Public domain',
  ),
  ella(
    'ella',
    'SL Ella asv2020-01 img19 Way to Little Adams Peak.jpg',
    'A.Savin',
    'Free Art License',
  ),
  wildlife('wildlife', 'Elephant tank.jpg', 'Nisnuwon', 'CC BY-SA 4.0'),
  waterfall('waterfall', 'Diyaluma waterfall.jpg', 'Oshan7', 'CC BY-SA 4.0'),
  kovil('kovil', 'Nallur Kandaswamy temple.jpg', 'Lucas105', 'CC BY-SA 3.0');

  const TripPhoto(this.file, this.page, this.author, this.licence);

  final String file;
  final String page;
  final String author;
  final String licence;

  /// The name of the photo without its file type.
  String get title => page.substring(0, page.lastIndexOf('.'));

  /// Where the photo is stored in the app.
  String get asset => 'lib/assets/images/photos/$file.webp';

  /// The page of the photo on Wikimedia Commons.
  String get source =>
      'commons.wikimedia.org/wiki/File:${page.replaceAll(' ', '_')}';
}
