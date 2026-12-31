// Shows how the search for the phone's location is going.

import 'package:flutter/material.dart';
import 'package:trip_logic/services/device_location_service.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class LocationRequestState {
  const LocationRequestState._(this.title, this.message, this.icon);

  /// Chooses what the traveller sees for each reason. [notSaved] replaces it
  /// when the phone could not store the request.
  factory LocationRequestState.of(
    LocationFailureReason? failure, {
    String? notSaved,
  }) {
    if (notSaved != null) {
      return LocationRequestState._(
        'Not saved yet',
        notSaved,
        TripIcons.locationOff,
      );
    }
    return switch (failure) {
      LocationFailureReason.serviceDisabled => const LocationRequestState._(
        'Location is off',
        'Device location is off. Turn it on to continue this GPS request.',
        TripIcons.locationOff,
      ),
      LocationFailureReason.permissionDenied => const LocationRequestState._(
        'Location is blocked',
        'Location permission was denied. It is required to use your current GPS location.',
        TripIcons.lock,
      ),
      LocationFailureReason.permissionDeniedForever =>
        const LocationRequestState._(
          'Allow your location',
          'Location permission is required. Allow location access in the app settings to continue.',
          TripIcons.lock,
        ),
      LocationFailureReason.timeout => const LocationRequestState._(
        'This took too long',
        'The device did not provide a location in time. Your GPS request is still saved.',
        TripIcons.clock,
      ),
      LocationFailureReason.unavailable => const LocationRequestState._(
        'We could not find you',
        'Your current location could not be found. Your GPS request is still saved.',
        TripIcons.locationOff,
      ),
      LocationFailureReason.approximateUnavailable =>
        const LocationRequestState._(
          'We could not find your area',
          'Your approximate location could not be found. Your GPS request is still saved. You can review location access in the app settings.',
          TripIcons.locationOff,
        ),
      null => const LocationRequestState._(
        'Finding you',
        'Waiting for your current device location…',
        TripIcons.navigateFill,
      ),
    };
  }

  final String title;
  final String message;
  final IconData icon;
}

class LocationRequestView extends StatelessWidget {
  const LocationRequestView({
    super.key,
    required this.failure,
    required this.notSaved,
    required this.onRetry,
    required this.onAppSettings,
    required this.onLocationSettings,
    this.compact = false,
  });

  final LocationFailureReason? failure;
  final String? notSaved;
  final VoidCallback? onRetry;
  final VoidCallback onAppSettings;
  final VoidCallback onLocationSettings;
  final bool compact;

  /// Builds the island with a pin above the explanation and its buttons, or a
  /// small card in a chat that already has messages. Retry is off while a new
  /// attempt is not possible.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final state = LocationRequestState.of(failure, notSaved: notSaved);
    final waiting = failure == null;
    final height = compact ? 48.0 : 54.0;

    final buttons = [
      if (!waiting)
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: Size.fromHeight(height)),
          onPressed: onRetry,
          child: const Text('Retry'),
        ),
      if (failure == LocationFailureReason.permissionDeniedForever ||
          failure == LocationFailureReason.approximateUnavailable)
        FilledButton(
          style: tripQuietButton(context, height: height),
          onPressed: onAppSettings,
          child: const Text('Open App Settings'),
        ),
      if (failure == LocationFailureReason.serviceDisabled)
        FilledButton(
          style: tripQuietButton(context, height: height),
          onPressed: onLocationSettings,
          child: const Text('Open Location Settings'),
        ),
    ];

    if (compact) {
      return Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
        child: TripCard(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  waiting
                      ? const TripSpinner(size: 22)
                      : Icon(state.icon, size: 22),
                  const SizedBox(width: 13),
                  Expanded(
                    child: Semantics(
                      liveRegion: true,
                      child: Text(state.message, style: text.labelMedium),
                    ),
                  ),
                ],
              ),
              for (final button in buttons) ...[
                const SizedBox(height: 10),
                button,
              ],
            ],
          ),
        ),
      );
    }

    return LayoutBuilder(
      builder: (context, constraints) {
        // The island lies in the middle of the page. The photo is shorter above
        // two buttons, so that the text always starts where it has faded out.
        final share = buttons.length > 1 ? .76 : .86;
        final photoHeight = (constraints.maxHeight * share).clamp(
          240.0,
          double.infinity,
        );
        return SingleChildScrollView(
          child: ConstrainedBox(
            constraints: BoxConstraints(
              minWidth: constraints.maxWidth,
              minHeight: constraints.maxHeight,
            ),
            child: Stack(
              alignment: Alignment.bottomCenter,
              children: [
                Positioned(
                  left: 0,
                  right: 0,
                  top: 0,
                  height: photoHeight,
                  child: Stack(
                    fit: StackFit.expand,
                    children: [
                      const Positioned.fill(
                        bottom: 1,
                        child: TripPhotoView(TripPhoto.island),
                      ),
                      const TripPhotoFade(from: .9),
                      Positioned(
                        left: 0,
                        right: 0,
                        top: photoHeight * .57 - 160,
                        height: 320,
                        child: Stack(
                          alignment: Alignment.center,
                          children: [
                            if (waiting) const _Rings(),
                            Positioned(
                              bottom: 160,
                              child: _Pin(icon: state.icon, waiting: waiting),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                Padding(
                  padding: EdgeInsets.only(top: photoHeight * .91, bottom: 20),
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 420),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 24),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Semantics(
                            header: true,
                            child: Text(
                              state.title,
                              textAlign: TextAlign.center,
                              style: text.headlineMedium?.copyWith(
                                fontSize: 27,
                              ),
                            ),
                          ),
                          const SizedBox(height: 8),
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 22),
                            child: Semantics(
                              liveRegion: true,
                              child: Text(
                                state.message,
                                textAlign: TextAlign.center,
                                style: text.bodyMedium?.copyWith(
                                  color: colors.secondaryText,
                                ),
                              ),
                            ),
                          ),
                          if (waiting) ...[
                            const SizedBox(height: 22),
                            const Center(child: TripSpinner(size: 26)),
                            const SizedBox(height: 20),
                          ] else
                            const SizedBox(height: 10),
                          for (final button in buttons) ...[
                            const SizedBox(height: 10),
                            button,
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _Rings extends StatelessWidget {
  const _Rings();

  /// Draws the two circles around the tip of the pin while it searches.
  @override
  Widget build(BuildContext context) {
    /// Builds one see-through circle.
    Widget ring(double size, double line) => Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: AppColors.white.withValues(alpha: .10),
        border: Border.all(color: AppColors.white.withValues(alpha: line)),
      ),
    );
    return Stack(
      alignment: Alignment.center,
      children: [ring(130, .4), ring(78, .8)],
    );
  }
}

class _Pin extends StatelessWidget {
  const _Pin({required this.icon, required this.waiting});

  final IconData icon;
  final bool waiting;

  /// Draws the map pin with the icon of the state inside.
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: SizedBox(
      width: 66,
      height: 84,
      child: CustomPaint(
        painter: _PinPainter(waiting ? AppColors.primary : AppColors.ink),
        child: Align(
          alignment: const Alignment(0, -.44),
          child: Icon(icon, size: 25, color: AppColors.white),
        ),
      ),
    ),
  );
}

class _PinPainter extends CustomPainter {
  const _PinPainter(this.color);

  final Color color;

  /// Draws a drop that points down, with a white edge and a soft shadow.
  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final h = size.height;
    final r = w / 2 - 3;
    final shape = Path()
      ..moveTo(w / 2, h - 3)
      ..cubicTo(w * .42, h * .84, w / 2 - r, h * .66, w / 2 - r, r + 3)
      ..arcToPoint(Offset(w / 2 + r, r + 3), radius: Radius.circular(r))
      ..cubicTo(w / 2 + r, h * .66, w * .58, h * .84, w / 2, h - 3)
      ..close();
    canvas
      ..drawShadow(shape, AppColors.black, 6, true)
      ..drawPath(shape, Paint()..color = color)
      ..drawPath(
        shape,
        Paint()
          ..color = AppColors.white
          ..style = PaintingStyle.stroke
          ..strokeJoin = StrokeJoin.round
          ..strokeWidth = 3,
      );
  }

  /// Draws again only when the state has changed.
  @override
  bool shouldRepaint(_PinPainter oldDelegate) => oldDelegate.color != color;
}
