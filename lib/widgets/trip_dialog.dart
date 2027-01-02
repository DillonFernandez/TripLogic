// Provides the popup with a photo banner that every dialog of the app uses.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// Where each banner photo is framed, so its subject stays in the short strip.
const _framing = {
  TripPhoto.negomboFort: Alignment(0, -.7),
  TripPhoto.rockyBay: Alignment(0, .2),
  TripPhoto.oldOffices: Alignment(0, -.7),
  TripPhoto.caveShrine: Alignment(0, .3),
  TripPhoto.angurukaramulla: Alignment(0, -.5),
  TripPhoto.duskShore: Alignment(0, -.1),
  TripPhoto.riverMouth: Alignment(0, .1),
  TripPhoto.surf: Alignment(0, -.1),
  TripPhoto.missionHouse: Alignment(0, .2),
  TripPhoto.canal: Alignment(0, .4),
  TripPhoto.leopard: Alignment(0, -.15),
  TripPhoto.wewaSunset: Alignment(0, -.1),
  TripPhoto.bodhisattva: Alignment(0, -.7),
  TripPhoto.hillTrain: Alignment(0, .1),
  TripPhoto.monastery: Alignment(0, -.2),
  TripPhoto.postOffice: Alignment(0, .35),
  TripPhoto.church: Alignment(0, -.8),
  TripPhoto.harbour: Alignment(0, .4),
  TripPhoto.beeEater: Alignment(0, -.12),
};

class TripBanner extends StatelessWidget {
  const TripBanner({
    super.key,
    required this.photo,
    required this.icon,
    this.danger = false,
    this.height = 148,
  });

  final TripPhoto photo;
  final IconData icon;
  final bool danger;
  final double height;

  /// Builds a photo with a round icon that overlaps its lower edge. The icon is
  /// red for actions that remove something.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    return SizedBox(
      height: height + 34,
      child: Stack(
        children: [
          Positioned(
            left: 0,
            right: 0,
            top: 0,
            height: height,
            child: TripPhotoView(
              photo,
              alignment: _framing[photo] ?? Alignment.center,
            ),
          ),
          Positioned(
            left: 18,
            bottom: 0,
            child: Container(
              width: 72,
              height: 72,
              decoration: BoxDecoration(
                color: danger ? colors.errorTint : colors.messageTint,
                shape: BoxShape.circle,
                border: Border.all(color: colors.popup, width: 6),
              ),
              child: Icon(
                icon,
                size: 26,
                color: danger ? AppColors.error : colors.link,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class TripDialog extends StatelessWidget {
  const TripDialog({
    super.key,
    required this.photo,
    required this.icon,
    required this.title,
    this.overline,
    this.message,
    this.child,
    this.danger = false,
    this.busy = false,
    this.onCancel,
    this.cancelLabel = 'Cancel',
    this.actionLabel,
    this.onAction,
    this.canCancel = true,
  });

  final TripPhoto photo;
  final IconData icon;
  final String title;
  final String? overline;
  final String? message;
  final Widget? child;
  final bool danger;
  final bool busy;
  final VoidCallback? onCancel;
  final String cancelLabel;
  final String? actionLabel;
  final VoidCallback? onAction;
  final bool canCancel;

  /// Builds the popup. While a request runs, the buttons are off and the main
  /// one shows progress.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final size = MediaQuery.sizeOf(context);
    final free = size.height - MediaQuery.viewInsetsOf(context).bottom;
    final stacked =
        MediaQuery.textScalerOf(context).scale(1) > 1.3 || size.width < 330;

    final cancel = FilledButton(
      style: tripQuietButton(context, onPopup: true),
      onPressed: busy ? null : onCancel ?? () => Navigator.of(context).pop(),
      child: Text(cancelLabel, textAlign: TextAlign.center),
    );
    final action = actionLabel == null
        ? null
        : FilledButton(
            style: busy
                ? tripQuietButton(context, onPopup: true)
                : danger
                ? tripDangerButton()
                : null,
            onPressed: busy ? null : onAction,
            child: busy
                ? const TripSpinner()
                : Text(actionLabel!, textAlign: TextAlign.center),
          );

    return PopScope(
      canPop: canCancel && !busy,
      child: Dialog(
        insetPadding: const EdgeInsets.all(20),
        clipBehavior: Clip.antiAlias,
        shape: RoundedRectangleBorder(
          borderRadius: AppRadii.popupAll,
          side: BorderSide(
            color: Theme.of(context).brightness == Brightness.dark
                ? colors.surface3
                : colors.popup,
          ),
        ),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 400),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                TripBanner(
                  photo: photo,
                  icon: icon,
                  danger: danger,
                  height: (free * .2).clamp(84.0, 148.0),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(24, 10, 24, 24),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (overline != null)
                        Text(overline!, style: text.bodySmall),
                      Semantics(
                        header: true,
                        child: Text(title, style: text.headlineSmall),
                      ),
                      if (message != null) ...[
                        const SizedBox(height: 8),
                        Text(
                          message!,
                          style: text.bodyMedium?.copyWith(
                            color: colors.secondaryText,
                          ),
                        ),
                      ],
                      if (child != null) ...[
                        const SizedBox(height: 18),
                        child!,
                      ],
                      const SizedBox(height: 22),
                      if (action == null)
                        cancel
                      else if (stacked) ...[
                        action,
                        const SizedBox(height: 10),
                        cancel,
                      ] else
                        Row(
                          children: [
                            Expanded(flex: 3, child: cancel),
                            const SizedBox(width: 10),
                            Expanded(flex: 4, child: action),
                          ],
                        ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Asks the traveller to confirm something and returns true when they do.
Future<bool> confirmTripAction(
  BuildContext context, {
  required TripPhoto photo,
  required IconData icon,
  required String title,
  required String message,
  required String actionLabel,
}) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => TripDialog(
        photo: photo,
        icon: icon,
        title: title,
        message: message,
        danger: true,
        actionLabel: actionLabel,
        onCancel: () => Navigator.of(context).pop(false),
        onAction: () => Navigator.of(context).pop(true),
      ),
    ) ??
    false;

class TripPopupRow extends StatelessWidget {
  const TripPopupRow({
    super.key,
    required this.icon,
    required this.label,
    required this.onTap,
    this.iconColor,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final Color? iconColor;

  /// Builds a row that opens or chooses something as a single button.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    return Semantics(
      button: true,
      child: TripCard(
        color: colors.popupField,
        radius: AppRadii.fieldAll,
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 17),
        onTap: onTap,
        child: Row(
          children: [
            Icon(icon, size: 21, color: iconColor ?? colors.text),
            const SizedBox(width: 14),
            Expanded(
              child: Text(label, style: Theme.of(context).textTheme.titleSmall),
            ),
            const TripChevron(),
          ],
        ),
      ),
    );
  }
}
