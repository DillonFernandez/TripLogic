// Draws the arcs that show time and scores.

import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';

enum ArcStyle { visit, travel, extra }

class ArcSegment {
  const ArcSegment(this.style, this.minutes, {this.number});

  final ArcStyle style;
  final double minutes;
  final int? number;
}

/// The upper half of an oval that fills the given size.
Path _halfOval(Size size, double inset) => Path()
  ..addArc(
    Rect.fromLTRB(inset, inset, size.width - inset, size.height * 2 - inset),
    math.pi,
    math.pi,
  );

class DayArc extends StatelessWidget {
  const DayArc({super.key, required this.segments, this.small = false});

  final List<ArcSegment> segments;
  final bool small;

  /// Draws a day as an arc of visits, travel and extra time. The steps below
  /// say the same in words, so screen readers skip it.
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: CustomPaint(
      size: Size.infinite,
      painter: _DayArcPainter(segments, small, TripColors.of(context)),
    ),
  );
}

class _DayArcPainter extends CustomPainter {
  const _DayArcPainter(this.segments, this.small, this.colors);

  final TripColors colors;

  final List<ArcSegment> segments;
  final bool small;

  /// Draws each part in proportion to its time, then the numbers of the stops
  /// on top.
  @override
  void paint(Canvas canvas, Size size) {
    final total = segments.fold(0.0, (sum, part) => sum + part.minutes);
    if (total <= 0) {
      canvas.drawPath(
        _halfOval(size, small ? 4 : 14),
        Paint()
          ..color = colors.surface3
          ..style = PaintingStyle.stroke
          ..strokeCap = StrokeCap.round
          ..strokeWidth = 1.8,
      );
      return;
    }
    final metric = _halfOval(size, small ? 4 : 14).computeMetrics().first;
    final gap = small ? 1.6 : 3.0;
    final wide = small ? 5.0 : 9.0;
    final labels = <(Offset, int)>[];
    var at = 0.0;

    for (final part in segments) {
      final start = at / total * metric.length;
      at += part.minutes;
      final end = at / total * metric.length;
      switch (part.style) {
        case ArcStyle.visit:
          final inset = math.min((end - start) / 2.2, wide / 2 + gap);
          canvas.drawPath(
            metric.extractPath(start + inset, end - inset),
            Paint()
              ..color = colors.link
              ..style = PaintingStyle.stroke
              ..strokeCap = StrokeCap.round
              ..strokeWidth = wide,
          );
          final centre = metric.getTangentForOffset((start + end) / 2);
          if (!small && part.number != null && centre != null) {
            labels.add((centre.position, part.number!));
          }
        case ArcStyle.travel:
          canvas.drawPath(
            metric.extractPath(start + gap, math.max(start + gap, end - gap)),
            Paint()
              ..color = colors.text
              ..style = PaintingStyle.stroke
              ..strokeCap = StrokeCap.round
              ..strokeWidth = small ? 1.8 : 2.4,
          );
        case ArcStyle.extra:
          final step = small ? 4.0 : 5.5;
          for (var dot = start + gap; dot <= end - gap / 2; dot += step) {
            final point = metric.getTangentForOffset(dot);
            if (point == null) continue;
            canvas.drawCircle(
              point.position,
              small ? .9 : 1.3,
              Paint()..color = colors.secondaryText,
            );
          }
      }
    }

    for (final (centre, number) in labels) {
      canvas.drawCircle(centre, 12, Paint()..color = colors.text);
      final text = TextPainter(
        textDirection: TextDirection.ltr,
        text: TextSpan(
          text: '$number',
          style: TextStyle(
            fontFamily: AppTheme.font,
            fontSize: 12.5,
            fontWeight: FontWeight.w600,
            color: colors.background,
          ),
        ),
      )..layout();
      text
        ..paint(canvas, centre - Offset(text.width / 2, text.height / 2))
        ..dispose();
    }
  }

  /// Draws again only for another day.
  @override
  bool shouldRepaint(_DayArcPainter oldDelegate) =>
      oldDelegate.segments != segments || oldDelegate.small != small;
}

class ShareArc extends StatelessWidget {
  const ShareArc({
    super.key,
    required this.share,
    required this.width,
    required this.rest,
    this.gap = 0,
  });

  final double share;
  final double width;
  final Color rest;
  final double gap;

  /// Draws an arc that is filled up to a share, such as a match score. The
  /// figure next to it says the same in words.
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: CustomPaint(
      size: Size.infinite,
      painter: _ShareArcPainter(share.clamp(0, 1), width, rest, gap),
    ),
  );
}

class _ShareArcPainter extends CustomPainter {
  const _ShareArcPainter(this.share, this.width, this.rest, this.gap);

  final double share;
  final double width;
  final Color rest;
  final double gap;

  /// Draws the second colour first, so the filled part lies on top.
  @override
  void paint(Canvas canvas, Size size) {
    final metric = _halfOval(size, width / 2).computeMetrics().first;
    final split = metric.length * share;
    final stroke = Paint()
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeWidth = width;
    canvas
      ..drawPath(
        metric.extractPath(gap == 0 ? 0 : split + gap / 2, metric.length),
        stroke..color = rest,
      )
      ..drawPath(
        metric.extractPath(0, math.max(1, split - gap / 2)),
        stroke..color = AppColors.primary,
      );
  }

  /// Draws again only when the figures or colours have changed.
  @override
  bool shouldRepaint(_ShareArcPainter oldDelegate) =>
      oldDelegate.share != share || oldDelegate.rest != rest;
}
