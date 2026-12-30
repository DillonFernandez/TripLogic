// Provides the grouped text fields used in forms and popups.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// The outline of the field that is being edited or has a problem.
BoxDecoration tripFieldOutline(
  BuildContext context, {
  required bool focused,
  required bool failed,
  BorderRadius radius = AppRadii.fieldAll,
}) => BoxDecoration(
  borderRadius: radius,
  border: Border.all(
    color: failed
        ? AppColors.error
        : focused
        ? TripColors.of(context).link
        : AppColors.transparent,
    width: 1.8,
  ),
);

class TripFieldGroup extends StatelessWidget {
  const TripFieldGroup({
    super.key,
    required this.children,
    this.onPopup = false,
  });

  final List<Widget> children;
  final bool onPopup;

  /// Builds one card around several fields, with a line between them.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    return Material(
      color: onPopup ? colors.popupField : colors.surface1,
      borderRadius: AppRadii.fieldAll,
      // Rounds a field's fill only where it meets the corners of the card.
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final (index, child) in children.indexed) ...[
            if (index > 0) const Divider(indent: 18),
            child,
          ],
        ],
      ),
    );
  }
}

class TripField extends StatefulWidget {
  const TripField({
    super.key,
    required this.label,
    this.filledLabel,
    this.controller,
    this.initialValue,
    this.hint,
    this.errorText,
    this.validator,
    this.enabled = true,
    this.password = false,
    this.keyboardType,
    this.textInputAction,
    this.textCapitalization = TextCapitalization.none,
    this.autofillHints,
    this.inputFormatters,
    this.onChanged,
    this.onSubmitted,
    this.minLines,
    this.maxLines = 1,
    this.tinted = false,
  });

  final String label;
  final String? filledLabel;
  final TextEditingController? controller;
  final String? initialValue;
  final String? hint;
  final String? errorText;
  final FormFieldValidator<String>? validator;
  final bool enabled;
  final bool password;
  final TextInputType? keyboardType;
  final TextInputAction? textInputAction;
  final TextCapitalization textCapitalization;
  final Iterable<String>? autofillHints;
  final List<TextInputFormatter>? inputFormatters;
  final ValueChanged<String>? onChanged;
  final ValueChanged<String>? onSubmitted;
  final int? minLines;
  final int? maxLines;
  final bool tinted;

  /// Creates the state that knows whether the field is being edited.
  @override
  State<TripField> createState() => _TripFieldState();
}

class _TripFieldState extends State<TripField> {
  final _focus = FocusNode();
  late final TextEditingController _controller =
      widget.controller ?? TextEditingController(text: widget.initialValue);
  bool _hidden = true;

  /// Redraws the outline and label when the field gains focus or text.
  @override
  void initState() {
    super.initState();
    _focus.addListener(_refresh);
    _controller.addListener(_refresh);
  }

  /// Redraws the field.
  void _refresh() => setState(() {});

  /// Releases the focus and the text, unless the page owns the text.
  @override
  void dispose() {
    _controller.removeListener(_refresh);
    if (widget.controller == null) _controller.dispose();
    _focus.dispose();
    super.dispose();
  }

  /// Builds the field. With a validator it also takes part in the form
  /// around it.
  @override
  Widget build(BuildContext context) {
    final validator = widget.validator;
    if (validator == null) return _field(context, widget.errorText);
    return FormField<String>(
      validator: (_) => validator(_controller.text),
      builder: (state) => _field(context, state.errorText ?? widget.errorText),
    );
  }

  /// Builds the text field with its outline and the problem below it. A field
  /// with text can show a shorter label. A tinted field marks editing with a
  /// soft fill and a side bar in place of the outline.
  Widget _field(BuildContext context, String? error) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final filled = _controller.text.isNotEmpty;
    final password = widget.password;
    final tint = widget.tinted && _focus.hasFocus && error == null;

    final box = Container(
      // Always decorated: adding one on focus would rebuild the text field.
      decoration: BoxDecoration(
        color: tint ? colors.messageTint : AppColors.transparent,
      ),
      foregroundDecoration: tripFieldOutline(
        context,
        focused: _focus.hasFocus && !widget.tinted,
        failed: error != null,
      ),
      constraints: const BoxConstraints(minHeight: 58),
      padding: EdgeInsets.only(left: 18, right: password ? 6 : 18),
      alignment: Alignment.centerLeft,
      child: Material(
        type: MaterialType.transparency,
        child: Row(
          children: [
            Expanded(
              child: TextField(
                controller: _controller,
                focusNode: _focus,
                enabled: widget.enabled,
                obscureText: password && _hidden,
                autocorrect: !password && widget.keyboardType == null,
                enableSuggestions: !password && widget.keyboardType == null,
                keyboardType: widget.keyboardType,
                textInputAction: widget.textInputAction,
                textCapitalization: widget.textCapitalization,
                autofillHints: widget.autofillHints,
                inputFormatters: widget.inputFormatters,
                onChanged: widget.onChanged,
                onSubmitted: widget.onSubmitted,
                minLines: widget.minLines,
                maxLines: widget.maxLines,
                style: text.bodyLarge?.copyWith(
                  height: 1.25,
                  color: widget.enabled ? null : colors.secondaryText,
                ),
                decoration: InputDecoration(
                  labelText: filled
                      ? widget.filledLabel ?? widget.label
                      : widget.label,
                  hintText: widget.hint,
                  contentPadding: const EdgeInsets.symmetric(vertical: 9),
                ),
              ),
            ),
            if (password)
              IconButton(
                tooltip: _hidden ? 'Show password' : 'Hide password',
                onPressed: widget.enabled
                    ? () => setState(() => _hidden = !_hidden)
                    : null,
                icon: Icon(
                  _hidden ? TripIcons.eyeOff : TripIcons.eye,
                  size: 22,
                ),
              ),
          ],
        ),
      ),
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Stack(
          children: [
            box,
            if (tint)
              Positioned(
                left: 0,
                top: 14,
                bottom: 14,
                child: Container(
                  width: 4,
                  decoration: BoxDecoration(
                    color: colors.link,
                    borderRadius: const BorderRadius.horizontal(
                      right: Radius.circular(4),
                    ),
                  ),
                ),
              ),
          ],
        ),
        if (error != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(6, 10, 6, 4),
            child: TripStatusLine(error),
          ),
      ],
    );
  }
}

class TripSearchField extends StatefulWidget {
  const TripSearchField({
    super.key,
    required this.hint,
    required this.onChanged,
  });

  final String hint;
  final ValueChanged<String> onChanged;

  /// Creates the state that knows whether the box is being edited.
  @override
  State<TripSearchField> createState() => _TripSearchFieldState();
}

class _TripSearchFieldState extends State<TripSearchField> {
  final _focus = FocusNode();

  /// Redraws the outline when the focus changes.
  @override
  void initState() {
    super.initState();
    _focus.addListener(() => setState(() {}));
  }

  /// Releases the focus.
  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  /// Builds the pill-shaped search box with its icon and outline.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    return Container(
      constraints: const BoxConstraints(minHeight: 48),
      padding: const EdgeInsets.symmetric(horizontal: 16),
      decoration: BoxDecoration(
        color: colors.surface1,
        borderRadius: AppRadii.pillAll,
      ),
      foregroundDecoration: tripFieldOutline(
        context,
        focused: _focus.hasFocus,
        failed: false,
        radius: AppRadii.pillAll,
      ),
      child: Row(
        children: [
          Icon(TripIcons.search, size: 20, color: colors.secondaryText),
          const SizedBox(width: 10),
          Expanded(
            child: TextField(
              focusNode: _focus,
              onChanged: widget.onChanged,
              textInputAction: TextInputAction.search,
              style: Theme.of(context).textTheme.bodyLarge,
              decoration: InputDecoration(
                hintText: widget.hint,
                contentPadding: const EdgeInsets.symmetric(vertical: 11),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
