// Creates the anonymous Trip Logic survey as a Google Form in your own account.
// How to use: open https://script.google.com, start a new project, paste this file and press Run.
// The links appear in the execution log.

// The towns and places in the order shown. "half", "venues" and "score" are used only for scoring.
const TOWNS = [
  {"town": "Galle", "half": "A", "venues": [19, 109, 25, 15, 268], "places": [{"name": "The Galle Fort Art Gallery", "kind": "galleries", "score": 82.37}, {"name": "Maritime Museum", "kind": "museums", "score": 83.73}, {"name": "Sri Sudharmalaya Buddhist Temple", "kind": "temples", "score": 78.54}, {"name": "Dharmapala Park", "kind": "parks", "score": 76.85}, {"name": "Jungle Beach", "kind": "beaches", "score": 82.3}]},
  {"town": "Colombo", "half": "B", "venues": [45, 72, 196, 74, 1281], "places": [{"name": "National Museum of Colombo", "kind": "museums", "score": 82.69}, {"name": "JDA Perera Gallery", "kind": "galleries", "score": 75.53}, {"name": "Beira Lake Linear Park", "kind": "parks", "score": 74.98}, {"name": "Gangarama Temple", "kind": "temples", "score": 83.24}, {"name": "Galle Face Beach", "kind": "beaches", "score": 81.99}]},
  {"town": "Kandy", "half": "A", "venues": [21, 0, 63, 11, 695], "places": [{"name": "Temple of the Sacred Tooth Relic", "kind": "temples", "score": 84.5}, {"name": "Ceylon Tea Museum", "kind": "museums", "score": 82.06}, {"name": "Dolapihilla Art Gallery", "kind": "galleries", "score": 73.67}, {"name": "Udawatta Kele Sanctuary", "kind": "parks", "score": 82.41}]},
  {"town": "Trincomalee", "half": "B", "venues": [6, 34, 13, 3, 90], "places": [{"name": "Trinco Art Gallery", "kind": "galleries", "score": 75.73}, {"name": "Maritime and Naval History Museum", "kind": "museums", "score": 75.43}, {"name": "Pigeon Island National Park", "kind": "parks", "score": 70.77}, {"name": "Koneswaram Kovil", "kind": "temples", "score": 86.04}, {"name": "Nilaveli Beach", "kind": "beaches", "score": 79.84}]},
  {"town": "Jaffna", "half": "A", "venues": [4, 10, 16, 5, 490], "places": [{"name": "Jaffna Archaeological Museum", "kind": "museums", "score": 77.78}, {"name": "Pannai Park", "kind": "parks", "score": 74.66}, {"name": "Nallur Kandaswamy Kovil", "kind": "temples", "score": 85.27}, {"name": "Casuarina Beach", "kind": "beaches", "score": 65.12}]},
  {"town": "Nuwara Eliya", "half": "B", "venues": [4, 0, 31, 0, 290], "places": [{"name": "Victoria Park", "kind": "parks", "score": 85.8}, {"name": "Mackwoods Museum", "kind": "museums", "score": 78.88}, {"name": "Swarnagiri Temple", "kind": "temples", "score": 78.47}]},
  {"town": "Hikkaduwa", "half": "A", "venues": [20, 89, 22, 14, 279], "places": [{"name": "Saffron Robes Gallery", "kind": "galleries", "score": 76.45}, {"name": "Hikkaduwa Marine National Park", "kind": "parks", "score": 76.61}, {"name": "Hikkaduwa Beach", "kind": "beaches", "score": 91.63}, {"name": "Tsunami Photo Museum", "kind": "museums", "score": 82.49}, {"name": "Jananandharamaya Temple", "kind": "temples", "score": 75.75}]},
  {"town": "Dambulla", "half": "B", "venues": [10, 0, 17, 2, 139], "places": [{"name": "Popham Arboretum", "kind": "parks", "score": 72.83}, {"name": "Golden Temple Buddhist Museum", "kind": "museums", "score": 81.55}, {"name": "Dambulla Golden Temple", "kind": "temples", "score": 89.43}]},
  {"town": "Anuradhapura", "half": "A", "venues": [15, 0, 17, 0, 141], "places": [{"name": "Jetavana Museum", "kind": "museums", "score": 77.81}, {"name": "Jaya Sri Maha Bodhi", "kind": "temples", "score": 86.88}, {"name": "Harischandra Park", "kind": "parks", "score": 72.53}]},
  {"town": "Koggala", "half": "B", "venues": [14, 116, 22, 12, 281], "places": [{"name": "Martin Wickramasinghe Folk Museum", "kind": "museums", "score": 86.57}, {"name": "Koggala Beach", "kind": "beaches", "score": 82.76}, {"name": "Koggala Spice and Herbal Garden", "kind": "parks", "score": 73.48}, {"name": "Hirigal Devale", "kind": "temples", "score": 75.72}]},
  {"town": "Tissamaharama", "half": "A", "venues": [3, 20, 34, 0, 77], "places": [{"name": "Yala National Park", "kind": "parks", "score": 80.92}, {"name": "Kirinda Beach", "kind": "beaches", "score": 69.79}, {"name": "Tissamaharama Raja Maha Vihara", "kind": "temples", "score": 74.73}]},
  {"town": "Mount Lavinia", "half": "B", "venues": [44, 70, 189, 73, 1194], "places": [{"name": "Sri Lanka Air Force Museum", "kind": "museums", "score": 76.93}, {"name": "Mount Lavinia Beach", "kind": "beaches", "score": 84.36}, {"name": "Bellanwila Park", "kind": "parks", "score": 74.2}, {"name": "Mallikaramaya Temple", "kind": "temples", "score": 80.91}, {"name": "Modigliani Gallery", "kind": "galleries", "score": 75.07}]}
];

const KINDS = {museums: 'museum', beaches: 'beach', parks: 'park or garden', galleries: 'art gallery', temples: 'temple'};
const NONE = 'None of these';

function createForm() {
  const form = FormApp.create('Where would you go in Sri Lanka?', true);
  form.setDescription(
      'A short survey for a student project about travel recommendations. It takes about 5 minutes.\n\n' +
      'It is anonymous. It does not ask for your name, email or any other personal details. ' +
      'Your answers are used only to test how well the project orders places. You can stop at any time before you submit.\n\n' +
      'There are no right answers. Please choose what you would really do, and fill it in only once.');
  form.setCollectEmail(false);
  form.setProgressBar(true);
  form.setConfirmationMessage('Thank you! Your answers have been saved.');

  const consent = form.addMultipleChoiceItem().setTitle('I am 18 or over and agree to take part').setRequired(true);
  consent.setChoices([
    consent.createChoice('Yes', FormApp.PageNavigationType.CONTINUE),
    consent.createChoice('No', FormApp.PageNavigationType.SUBMIT),
  ]);

  TOWNS.forEach((town, index) => {
    form.addPageBreakItem().setTitle(`${index + 1} of ${TOWNS.length}: a free day in ${town.town}`);
    const options = town.places.map(place => `${place.name} (${KINDS[place.kind]})`);
    form.addMultipleChoiceItem()
        .setTitle(`${town.town}: which place would you visit first?`)
        .setChoiceValues([...options, NONE])
        .setRequired(true);
    form.addCheckboxItem()
        .setTitle(`${town.town}: which places would you not want to visit?`)
        .setHelpText('Tick as many as you like, or leave it empty.')
        .setChoiceValues(options);
  });

  const sheet = SpreadsheetApp.create('Trip Logic survey answers');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, sheet.getId());
  Logger.log('Send this link to people: ' + form.getPublishedUrl());
  Logger.log('Your form (keep private): ' + form.getEditUrl());
  Logger.log('The answers (keep private): ' + sheet.getUrl());
}
