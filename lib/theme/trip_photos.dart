// Names the bundled photos and records who took them and under which licence.
// They were cropped and compressed.

abstract interface class BundledPhoto {
  /// Where the photo is stored in the app.
  String get asset;
}

enum TripPhoto implements BundledPhoto {
  sigiriya(
    'screens/sigiriya_trips',
    'Sigiriya rock',
    'Jannes Jacobs',
    'Unsplash Licence',
    'unsplash.com/photos/8x3mdrB3x5A',
  ),
  sigiriyaGarden(
    'screens/preferences_header_and_landmark_trips',
    'Sri Pada',
    'Ramlan Junkeer',
    'Unsplash Licence',
    'unsplash.com/photos/va3bv1ESDr8',
  ),
  bridge(
    'trips/demodara_trips',
    'Nine Arch Bridge in Ella.jpg',
    'Dilshan255',
    'CC BY-SA 4.0',
  ),
  homeHeader(
    'screens/home_header',
    'Sigiriya rock fortress',
    'Chathuranga Roshan',
    'Unsplash Licence',
    'unsplash.com/photos/I_gPmLfeCcQ',
  ),
  teaHills(
    'screens/terms_screen',
    'Tea plantation',
    'Jerry Kavan',
    'Unsplash Licence',
    'unsplash.com/photos/i9eaAR4dWi8',
  ),
  elephants(
    'screens/register_screen',
    'Elephants at Minneriya',
    'Udara Karunarathna',
    'Unsplash Licence',
    'unsplash.com/photos/d8Lw4p8MVOg',
  ),
  stiltFishers(
    'screens/profile_header',
    'Stilt fishing at Hikkaduwa',
    'Aditya Siva',
    'Unsplash Licence',
    'unsplash.com/photos/oolMDaGRRDQ',
  ),
  bridgeTall(
    'screens/welcome_screen',
    'Nine Arch Bridge in Ella.jpg',
    'Dilshan255',
    'CC BY-SA 4.0',
  ),
  lighthouse(
    'screens/login_and_galle_trips',
    'Galle Lighthouse',
    'Shainee Fernando',
    'Unsplash Licence',
    'unsplash.com/photos/WDVMyBsSSwY',
  ),
  temple(
    'screens/startup_menu_and_kandy_trips',
    'Temple of the Tooth, Kandy',
    'Chathura Anuradha Subasinghe',
    'Unsplash Licence',
    'unsplash.com/photos/40uQmE9Zq8g',
  ),
  ruins(
    'screens/saved_chats_and_temple_ideas',
    'Dambulla Cave Temple',
    'Matt Dany',
    'Unsplash Licence',
    'unsplash.com/photos/gd4EvBgnozA',
  ),
  hills(
    'trips/trip_summary_default',
    'Knuckles Mountain Range in Kandy.jpg',
    'Patali',
    'CC BY-SA 3.0',
  ),
  beach(
    'screens/home_beach_idea_and_mirissa_trips',
    'Coconut Tree Hill, Mirissa',
    'Dinuka Lankaloka',
    'Unsplash Licence',
    'unsplash.com/photos/iduEaeBB_rQ',
  ),
  stupa(
    'trips/anuradhapura_trips',
    'SL Anuradhapura asv2020-01 img11 Ruwanwelisaya Stupa.jpg',
    'A.Savin',
    'Free Art License',
  ),
  stupaDusk(
    'screens/home_temple_idea',
    'Stupa in Anuradhapura',
    'Ishan Kahapola Arachchi',
    'Unsplash Licence',
    'unsplash.com/photos/fQe-2x2YflU',
  ),
  garden(
    'trips/trip_summary_gardens_and_hakgala',
    'Hakgale botanical garden 2017-10-23 (7).jpg',
    'Z thomas',
    'CC BY-SA 4.0',
  ),
  thali(
    'screens/home_lunch_idea_and_indian_food',
    'Rice and curry',
    'Zoshua Colah',
    'Unsplash Licence',
    'unsplash.com/photos/_WQ1qARALg4',
  ),
  colombo(
    'trips/colombo_trips',
    'Wekanda, Colombo, Sri Lanka - panoramio (23).jpg',
    'Samee Shafeeg',
    'CC BY 3.0',
  ),
  island(
    'screens/location_request_screen',
    'Sri Lanka (MODIS 2025-02-22).jpg',
    'MODIS Land Rapid Response Team, NASA GSFC',
    'Public domain',
  ),
  ella(
    'trips/trip_summary_hills_and_ella_trips',
    'SL Ella asv2020-01 img19 Way to Little Adams Peak.jpg',
    'A.Savin',
    'Free Art License',
  ),
  wildlife(
    'trips/trip_summary_wildlife_and_yala',
    'Elephant tank.jpg',
    'Nisnuwon',
    'CC BY-SA 4.0',
  ),
  waterfall(
    'trips/trip_summary_waterfalls_and_diyaluma',
    'Diyaluma waterfall.jpg',
    'Oshan7',
    'CC BY-SA 4.0',
  ),
  kovil(
    'trips/trip_summary_kovils_and_nallur',
    'Nallur Kandaswamy temple.jpg',
    'Lucas105',
    'CC BY-SA 3.0',
  ),

  // The photos below are used only by popups, one each.
  negomboFort(
    'popup_banners/accept_terms',
    'Negombo, Fort, 2025-08 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  postOffice(
    'popup_banners/reset_password_login',
    'Negombo, Post Office, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  hillTrain(
    'popup_banners/open_google_maps',
    'Blue-Red train in front of a mountain.jpg',
    'Minusha Dulwan',
    'CC BY 4.0',
  ),
  bodhisattva(
    'popup_banners/message_options',
    'Avalokitesvara Bodhisattva in Mihintale 2025.jpg',
    'Bergentroll',
    'CC0',
  ),
  missionHouse(
    'popup_banners/edit_message',
    'Negombo, Mission House, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  angurukaramulla(
    'popup_banners/chat_actions',
    'Negombo, Angurukaramulla Temple, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  monastery(
    'popup_banners/rename_chat',
    'Kumbalwela, Mahamevnawa Buddhist Monastery, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  surf(
    'popup_banners/delete_chat',
    'Panama, Beach, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  duskShore(
    'popup_banners/date_of_birth',
    'Beach Sunset (54325999286).jpg',
    'Rod Waddington from Kergunyah, Australia',
    'CC BY-SA 2.0',
  ),
  caveShrine(
    'popup_banners/change_name',
    'Ravana Ella Rajamaha Vihara - 01.jpg',
    'Satdeep Gill',
    'CC BY-SA 4.0',
  ),
  oldOffices(
    'popup_banners/change_email',
    'Colombo, Sir Cyril de Zoysa Building, 2025-08 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  church(
    'popup_banners/reset_password_profile',
    "Negombo, St. Mary's Church, 2025-07 CN-01.jpg",
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  wewaSunset(
    'popup_banners/log_out',
    'Udawalawa, National Park, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  riverMouth(
    'popup_banners/delete_account',
    'Arugam Bay, Heda Oya, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  leopard(
    'popup_banners/enter_password',
    'Sri Lankan Leopard - Wilpattu National Park, Sri Lanka.jpg',
    'Shaluka Herath',
    'CC BY-SA 4.0',
  ),
  rockyBay(
    'popup_banners/add_preference',
    'Goyambokka Beach, Tangalle, Sri Lanka.jpg',
    'Satdeep Gill',
    'CC BY 4.0',
  ),
  canal(
    'popup_banners/edit_preference',
    'Negombo, Dutch Canal, 2025-07 CN-01.jpg',
    'Steffen Schmitz',
    'CC BY-SA 4.0',
  ),
  harbour(
    'popup_banners/reset_travel_preferences',
    'An ariel view of the Port of Colombo from the Lotus Tower.jpg',
    'Mohamed Ansaf',
    'CC0',
  ),

  // The photos below are used only by travel preferences, one each.
  preferenceMuseums(
    'preferences/museums',
    'Locomotives at NRM Kadugannawa 2025.jpg',
    'Eco2004',
    'CC BY 4.0',
  ),
  preferenceParks(
    'preferences/parks',
    'Vibrant Botanical Garden Pathway in Sri Lanka.jpg',
    'Thilina Alagiyawanna',
    'Pexels Licence',
    'www.pexels.com/photo/31001481',
  ),
  preferenceTemples(
    'preferences/temples',
    'Intricate Buddha Statues in Dambulla Cave Temple.jpg',
    'Samiru Sandeepa',
    'Pexels Licence',
    'www.pexels.com/photo/32547976',
  ),
  preferenceGalleries(
    'preferences/galleries',
    'Temple Interior with Buddha Wall Paintings.jpg',
    'Samiru Sandeepa',
    'Pexels Licence',
    'www.pexels.com/photo/32548022',
  ),
  preferenceBeaches(
    'preferences/beaches',
    'Scenic Beach View with Rocky Shoreline in Sri Lanka.jpg',
    'Thilina Alagiyawanna',
    'Pexels Licence',
    'www.pexels.com/photo/34861076',
  ),
  preferenceSeafood(
    'preferences/seafood',
    'Better Stocked Fish Guy.jpg',
    'Dennis Sylvester Hurd',
    'CC BY 4.0',
    'www.flickr.com/photos/dennissylvesterhurd/54937222186',
  ),
  preferenceSriLankan(
    'preferences/sri_lankan_food',
    'Lunch at Home.jpg',
    'Dennis Sylvester Hurd',
    'CC BY 4.0',
    'www.flickr.com/photos/dennissylvesterhurd/54975348484',
  ),
  preferenceIndian(
    'preferences/indian_food',
    'Nothing says, Merry Christmas Quite Like a Dish of Chicken Biryani.jpg',
    'Dennis Sylvester Hurd',
    'CC BY 4.0',
    'www.flickr.com/photos/dennissylvesterhurd/55001786529',
  ),
  preferenceItalian(
    'preferences/italian_food',
    'Spaghetti mit bunten Tomaten und Kräutern auf Holz.jpg',
    'Marco Verch',
    'CC BY 4.0',
    'www.flickr.com/photos/wuestenigel/54665057487',
  ),
  preferenceHostels(
    'preferences/hostels',
    'Planet Traveler Hostel in Toronto.jpg',
    'Daniel',
    'CC BY 2.0',
    'www.flickr.com/photos/57511216@N04/54586286541',
  ),
  preferenceCafes(
    'preferences/cafes',
    'Charming Outdoor Cafe at Night in Galle.jpg',
    'Thilina Alagiyawanna',
    'Pexels Licence',
    'www.pexels.com/photo/31039340',
  ),
  preferenceResorts(
    'preferences/resorts',
    'Aerial View of Man Relaxing in Pool at Sri Lankan Resort.jpg',
    'Eslam Mohammed Abdelmaksoud',
    'Pexels Licence',
    'www.pexels.com/photo/32398217',
  ),
  preferenceGuestHouses(
    'preferences/guest_houses',
    'Scenic Balcony Overlooking Lush River Valley.jpg',
    'Thilina Alagiyawanna',
    'Pexels Licence',
    'www.pexels.com/photo/31001488',
  );

  const TripPhoto(this.file, this.page, this.author, this.licence, [this.link]);

  final String file;
  final String page;
  final String author;
  final String licence;
  final String? link;

  /// Where the photo is stored in the app.
  @override
  String get asset => 'lib/assets/images/photos/$file.webp';
}
