// Asks the two questions after a trip is settled: whether to share choices and
// whether the places suit.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_dialog.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// Explains what sharing means and returns the traveller's answer. Closing the
/// popup counts as a no, so nobody takes part without agreeing.
Future<bool> askToShareChoices(BuildContext context) async =>
    await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (context) => TripDialog(
        photo: TripPhoto.beeEater,
        icon: TripIcons.heart,
        title: 'Can we learn from your choices?',
        message:
            'Trip Logic would save which kinds of attraction it showed you and which you chose or turned down, such as museums or beaches. This trip is included.\n\n'
            'It uses them to train and test better suggestions. They are kept under a random code, without your name, messages, places or location.\n\n'
            'You can stop and delete them at any time in Travel preferences.',
        cancelLabel: 'No',
        actionLabel: 'Yes, share',
        onAction: () => Navigator.of(context).pop(true),
      ),
    ) ??
    false;

/// Asks whether the places of this trip suit the traveller and returns "up",
/// "down" or "skip".
Future<String> askAboutPlaces(BuildContext context) async =>
    await showDialog<String>(
      context: context,
      builder: (context) => TripDialog(
        photo: TripPhoto.canal,
        icon: TripIcons.place,
        title: 'Do these places suit you?',
        cancelLabel: 'Skip',
        child: Row(
          children: [
            for (final (rating, label, icon) in const [
              ('up', 'Yes', TripIcons.thumbsUp),
              ('down', 'No', TripIcons.thumbsDown),
            ]) ...[
              if (rating == 'down') const SizedBox(width: 10),
              Expanded(
                child: _RatingButton(
                  label: label,
                  icon: icon,
                  onTap: () => Navigator.of(context).pop(rating),
                ),
              ),
            ],
          ],
        ),
      ),
    ) ??
    'skip';

class _RatingButton extends StatelessWidget {
  const _RatingButton({
    required this.label,
    required this.icon,
    required this.onTap,
  });

  final String label;
  final IconData icon;
  final VoidCallback onTap;

  /// Builds a large button with a thumb above its word.
  @override
  Widget build(BuildContext context) => MergeSemantics(
    child: Semantics(
      button: true,
      child: TripCard(
        color: TripColors.of(context).popupField,
        radius: AppRadii.fieldAll,
        padding: const EdgeInsets.symmetric(vertical: 18),
        onTap: onTap,
        child: Column(
          children: [
            Icon(icon, size: 30),
            const SizedBox(height: 8),
            Text(label, style: Theme.of(context).textTheme.titleSmall),
          ],
        ),
      ),
    ),
  );
}
