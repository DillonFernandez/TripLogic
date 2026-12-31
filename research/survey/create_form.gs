// Creates the anonymous Trip Logic survey as a Google Form in your own account.
// How to use: open https://script.google.com, start a new project, paste this file and press Run once.
// The links appear in the execution log.

// The towns and places in the order shown. "half", "venues" and "score" are used only for scoring.
const TOWNS = [
  {"town": "Colombo", "half": "B", "story": "Bags packed, playlist on. The trip starts in the big city.", "venues": [45, 72, 196, 74, 1281], "places": [{"name": "Beira Lake Linear Park", "kind": "parks", "score": 74.98}, {"name": "National Museum of Colombo", "kind": "museums", "score": 82.69}, {"name": "Galle Face Beach", "kind": "beaches", "score": 81.99}, {"name": "Gangarama Temple", "kind": "temples", "score": 83.24}, {"name": "JDA Perera Gallery", "kind": "galleries", "score": 75.53}]},
  {"town": "Mount Lavinia", "half": "B", "story": "You drove for two hours and moved 12 kilometres. Welcome to Galle Road.", "venues": [44, 70, 189, 73, 1194], "places": [{"name": "Weras Ganga Park", "kind": "parks", "score": 75.23}, {"name": "Mallikarama Temple", "kind": "temples", "score": 80.91}, {"name": "Sri Lanka Air Force Museum", "kind": "museums", "score": 76.93}, {"name": "Mount Lavinia Beach", "kind": "beaches", "score": 84.36}]},
  {"town": "Bentota", "half": "B", "story": "The van started on the third try. Everyone clapped.", "venues": [7, 56, 15, 2, 195], "places": [{"name": "Brief Garden", "kind": "parks", "score": 75.8}, {"name": "Kande Viharaya", "kind": "temples", "score": 81.46}, {"name": "Ariyapala Mask Museum", "kind": "museums", "score": 63.17}, {"name": "Bentota Beach", "kind": "beaches", "score": 90.5}]},
  {"town": "Hikkaduwa", "half": "A", "story": "The driver said five minutes. It was forty.", "venues": [20, 89, 22, 14, 279], "places": [{"name": "Saffron Robes Gallery", "kind": "galleries", "score": 76.45}, {"name": "Hikkaduwa Marine National Park", "kind": "parks", "score": 76.61}, {"name": "Hikkaduwa Beach", "kind": "beaches", "score": 91.63}, {"name": "Jananandharamaya Temple", "kind": "temples", "score": 75.75}, {"name": "Tsunami Photo Museum", "kind": "museums", "score": 82.49}]},
  {"town": "Galle", "half": "A", "story": "One quick kottu last night became three. No regrets.", "venues": [19, 109, 25, 15, 268], "places": [{"name": "Maritime Museum", "kind": "museums", "score": 83.73}, {"name": "Dharmapala Park", "kind": "parks", "score": 76.85}, {"name": "The Galle Fort Art Gallery", "kind": "galleries", "score": 82.37}, {"name": "Jungle Beach", "kind": "beaches", "score": 82.3}, {"name": "Sri Sudharmalaya Temple", "kind": "temples", "score": 78.54}]},
  {"town": "Tissamaharama", "half": "A", "story": "Someone finished all the snacks. Nobody is admitting it.", "venues": [3, 20, 34, 0, 77], "places": [{"name": "Kirinda Beach", "kind": "beaches", "score": 69.79}, {"name": "Kataragama Museum", "kind": "museums", "score": 64.33}, {"name": "Yala National Park", "kind": "parks", "score": 80.92}, {"name": "Tissamaharama Raja Maha Vihara", "kind": "temples", "score": 74.73}]},
  {"town": "Nuwara Eliya", "half": "B", "story": "Halfway there! You finally get to wear the jacket you packed.", "venues": [4, 0, 31, 0, 290], "places": [{"name": "Swarnagiri Temple", "kind": "temples", "score": 78.47}, {"name": "Victoria Park", "kind": "parks", "score": 85.8}, {"name": "Mackwoods Museum", "kind": "museums", "score": 78.88}]},
  {"town": "Kandy", "half": "A", "story": "Your phone is full. You delete 40 photos of the same plate of rice and curry.", "venues": [21, 0, 63, 11, 695], "places": [{"name": "Temple of the Sacred Tooth Relic", "kind": "temples", "score": 84.5}, {"name": "Ceylon Tea Museum", "kind": "museums", "score": 82.06}, {"name": "Udawatta Kele Sanctuary", "kind": "parks", "score": 82.41}]},
  {"town": "Dambulla", "half": "B", "story": "Someone is singing in the back seat. It is not getting better.", "venues": [10, 0, 17, 2, 139], "places": [{"name": "Golden Temple Buddhist Museum", "kind": "museums", "score": 81.55}, {"name": "Dambulla Golden Temple", "kind": "temples", "score": 89.43}, {"name": "Popham Arboretum", "kind": "parks", "score": 72.83}]},
  {"town": "Polonnaruwa", "half": "A", "story": "You now wave at every tuk-tuk driver like an old friend.", "venues": [6, 0, 10, 0, 61], "places": [{"name": "Polonnaruwa Archaeological Museum", "kind": "museums", "score": 76.79}, {"name": "Kaudulla National Park", "kind": "parks", "score": 61.27}, {"name": "Gal Viharaya", "kind": "temples", "score": 84.87}]},
  {"town": "Trincomalee", "half": "B", "story": "Long drive, great tea stops.", "venues": [6, 34, 13, 3, 90], "places": [{"name": "Nilaveli Beach", "kind": "beaches", "score": 79.84}, {"name": "Koneswaram Kovil", "kind": "temples", "score": 86.04}, {"name": "Pigeon Island National Park", "kind": "parks", "score": 70.77}, {"name": "Maritime and Naval History Museum", "kind": "museums", "score": 75.43}]},
  {"town": "Jaffna", "half": "A", "story": "The last day. Make it a good one!", "venues": [4, 10, 16, 5, 490], "places": [{"name": "Nallur Kandaswamy Kovil", "kind": "temples", "score": 85.27}, {"name": "Casuarina Beach", "kind": "beaches", "score": 65.12}, {"name": "Jaffna Archaeological Museum", "kind": "museums", "score": 77.78}, {"name": "Subramaniam Park", "kind": "parks", "score": 73.58}]}
];

const KINDS = {
  museums: '🏛️ museum',
  beaches: '🏖️ beach',
  parks: '🌿 park or nature',
  galleries: '🎨 art gallery',
  temples: '🛕 temple',
};
const NONE = 'None of these';

function createForm() {
  const form = FormApp.create('12 Days in Sri Lanka: plan your road trip 🚐', true);
  form.setDescription(
      'Imagine you have 12 free days for a road trip around Sri Lanka! 🚐\n\n' +
      'Every morning you wake up in a new town. Pick the place you would visit first, then tell us what you would skip. ' +
      'That is it. It takes about 5 minutes, and a little surprise is waiting at the end.\n\n' +
      'Go with your gut. There are no right answers, and it is fine if you do not know a place.\n\n' +
      'The small print: this is for a student project. Your answers train and test a travel recommendation model. ' +
      'It is anonymous, so please do not worry about names or emails, we do not ask for them. ' +
      'You can stop at any time before you submit. Please take the trip only once.');
  form.setCollectEmail(false);
  form.setProgressBar(true);
  form.setConfirmationMessage(
      'You made it! 🎉 Your answers are saved. So, what did you pick most?\n\n' +
      '🏖️ Beaches: The Salt-Water Soul. There is still sand in your bag from last year.\n\n' +
      '🌿 Parks and nature: The Wild One. You wave at monkeys.\n\n' +
      '🛕 Temples: The Calm One. Everyone wants you on their trip.\n\n' +
      '🏛️ Museums: The Story Collector. You read every single sign.\n\n' +
      '🎨 Art galleries: The Creative Eye. Your photos are better than ours.\n\n' +
      '🎒 A bit of everything: The True Explorer. You just want to see it all.\n\n' +
      'Thank you for helping! Know someone who would enjoy this trip? Send them the link.');

  const consent = form.addMultipleChoiceItem().setTitle('I am 18 or over and agree to take part').setRequired(true);
  consent.setChoices([
    consent.createChoice('Yes', FormApp.PageNavigationType.CONTINUE),
    consent.createChoice('No', FormApp.PageNavigationType.SUBMIT),
  ]);

  TOWNS.forEach((town, index) => {
    form.addPageBreakItem().setTitle(`Day ${index + 1}: ${town.town} 📍`).setHelpText(town.story);
    const options = town.places.map(place => `${place.name} (${KINDS[place.kind]})`);
    form.addMultipleChoiceItem()
        .setTitle(`${town.town}: where do you go first?`)
        .setChoiceValues([...options, NONE])
        .setRequired(true);
    form.addCheckboxItem()
        .setTitle(`${town.town}: which places would you not want to visit?`)
        .setHelpText('Tick any you would skip even with time to spare. Happy with all of them? Leave it empty.')
        .setChoiceValues(options);
  });

  const sheet = SpreadsheetApp.create('Trip Logic road trip answers');
  form.setDestination(FormApp.DestinationType.SPREADSHEET, sheet.getId());
  Logger.log('Send this link to people: ' + form.getPublishedUrl());
  Logger.log('Your form (keep private): ' + form.getEditUrl());
  Logger.log('The answers (keep private): ' + sheet.getUrl());
}
