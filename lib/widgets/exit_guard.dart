// Stops a single Back gesture from closing the app.

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class ExitGuard extends StatefulWidget {
  const ExitGuard({super.key, this.onBack, required this.child});

  /// Goes back within the page and says whether there was anywhere to go.
  final bool Function()? onBack;
  final Widget child;

  /// Creates the state that remembers the first Back.
  @override
  State<ExitGuard> createState() => _ExitGuardState();
}

class _ExitGuardState extends State<ExitGuard> {
  static const _window = Duration(seconds: 2);

  bool _canExit = false;
  Timer? _timer;

  /// Releases the timer.
  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  /// Asks for a second Back. Android handles that one itself, so it can show
  /// its own animation of leaving the app.
  void _handleBack(bool didPop, Object? result) {
    if (didPop || (widget.onBack?.call() ?? false)) return;
    setState(() => _canExit = true);
    showTripMessage(
      context,
      'Go back again to close Trip Logic.',
      status: AppStatus.warning,
      duration: _window,
    );
    _timer?.cancel();
    _timer = Timer(_window, () => setState(() => _canExit = false));
  }

  /// Watches for Back on the first page of the app.
  @override
  Widget build(BuildContext context) => PopScope<Object?>(
    canPop: _canExit,
    onPopInvokedWithResult: _handleBack,
    child: widget.child,
  );
}
