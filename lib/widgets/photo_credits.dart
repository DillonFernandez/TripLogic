// Shows who took the photos and under which licence they are used.

import 'package:flutter/material.dart';
import 'package:trip_logic/services/place_photos.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/trip_photos.dart';

/// Opens the credit of one photo, or the list of all photos in the app.
Future<void> showPhotoCredits(BuildContext context, {PlacePhoto? photo}) =>
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      constraints: const BoxConstraints(maxWidth: 560),
      builder: (context) => _Credits(photo: photo),
    );

class _Credits extends StatelessWidget {
  const _Credits({this.photo});

  final PlacePhoto? photo;

  /// Builds the list with the title, author, licence and page of each photo.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final single = photo;
    final seen = <String>{};
    final credits = <(String, String, String, String)>[
      if (single != null)
        (single.title, single.author, single.licence, single.source)
      else ...[
        for (final item in TripPhoto.values)
          if (seen.add(item.title))
            (item.title, item.author, item.licence, item.source),
        for (final item in PlacePhotoService.instance.photos)
          if (seen.add(item.title))
            (item.title, item.author, item.licence, item.source),
      ],
    ];

    return SafeArea(
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxHeight: MediaQuery.sizeOf(context).height * .8,
        ),
        child: ListView.separated(
          shrinkWrap: true,
          padding: const EdgeInsets.fromLTRB(24, 0, 24, 24),
          itemCount: credits.length + 1,
          separatorBuilder: (_, index) =>
              index == 0 ? const SizedBox(height: 4) : const Divider(),
          itemBuilder: (context, index) {
            if (index == 0) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Semantics(
                    header: true,
                    child: Text(
                      single == null ? 'Photo credits' : 'Photo credit',
                      style: text.headlineSmall,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Photos from Wikimedia Commons, cropped to fit. The dark theme shows them darker.',
                    style: text.bodySmall,
                  ),
                ],
              );
            }
            final (title, author, licence, source) = credits[index - 1];
            return Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: text.titleSmall),
                  const SizedBox(height: 3),
                  Text('$author · $licence', style: text.bodySmall),
                  const SizedBox(height: 3),
                  SelectableText(
                    source,
                    style: text.labelSmall?.copyWith(color: colors.link),
                  ),
                ],
              ),
            );
          },
        ),
      ),
    );
  }
}
