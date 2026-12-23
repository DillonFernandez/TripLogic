/// Rules for chat titles, matching the backend's `conversation_titles.py`.
library;

const chatTitleRule = 'Use 2 to 4 words for the chat name.';

const _minorWords = {
  'a',
  'an',
  'and',
  'at',
  'by',
  'for',
  'from',
  'in',
  'near',
  'of',
  'on',
  'or',
  'the',
  'to',
  'with',
};

// Letters, their marks and numbers, plus marks that sit inside a word: the
// joiner Sinhala uses, "Sigiriya's", "Bed-and-Breakfast" and "2.5".
final _kept = RegExp(
  r"[\p{L}\p{M}\p{N}]|\u200D(?=\p{L})|"
  r"(?<=[\p{L}\p{M}\p{N}])['-](?=[\p{L}\p{N}])|(?<=\p{N})[.,:/](?=\p{N})",
  unicode: true,
);
final _emojiMarks = RegExp('[\u{FE0E}\u{FE0F}\u{20E3}]');

/// Title Case words without emojis, quotation marks or stray punctuation.
String tidyChatTitle(String text) {
  final words = text
      .replaceAll('&', ' and ')
      .replaceAll('’', "'")
      .replaceAll(_emojiMarks, ' ')
      .splitMapJoin(_kept, onNonMatch: (other) => other.isEmpty ? '' : ' ')
      .split(' ')
      .where((word) => word.isNotEmpty)
      .toList();
  return [
    for (final (index, word) in words.indexed)
      if (index > 0 &&
          index < words.length - 1 &&
          _minorWords.contains(word.toLowerCase()))
        word.toLowerCase()
      else if (word == word.toLowerCase())
        word[0].toUpperCase() + word.substring(1)
      else
        word,
  ].join(' ');
}

/// The tidied title, or null unless it has 2 to 4 words.
String? validChatTitle(String text) {
  final title = tidyChatTitle(text);
  final words = title.isEmpty ? 0 : title.split(' ').length;
  return words < 2 || words > 4 || title.length > 100 ? null : title;
}
