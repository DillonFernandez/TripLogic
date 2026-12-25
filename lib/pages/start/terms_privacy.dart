// Shows the terms and the privacy policy.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/widgets/auth_shell.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

enum _LegalDocument { terms, privacy }

class TermsPrivacyPage extends StatefulWidget {
  const TermsPrivacyPage({
    super.key,
    this.onAgree,
    this.onDecline,
    this.initialDocument,
  });

  final VoidCallback? onAgree;
  final VoidCallback? onDecline;
  final String? initialDocument;

  /// Creates the state that holds the selected document and the agreement.
  @override
  State<TermsPrivacyPage> createState() => _TermsPrivacyPageState();
}

class _TermsPrivacyPageState extends State<TermsPrivacyPage> {
  final _documentTopKey = GlobalKey();

  late final ValueNotifier<_LegalDocument> _selectedDocument;
  final _hasAccepted = ValueNotifier(false);

  /// Opens the document that was asked for, or the terms by default.
  @override
  void initState() {
    super.initState();
    _selectedDocument = ValueNotifier(
      widget.initialDocument == 'privacy'
          ? _LegalDocument.privacy
          : _LegalDocument.terms,
    );
  }

  /// Closes the page without changing the agreement.
  void _goBack() {
    FocusManager.instance.primaryFocus?.unfocus();
    Navigator.maybePop(context);
  }

  /// Switches between the two documents and scrolls back to the top
  /// of the text.
  void _selectDocument(_LegalDocument document) {
    if (_selectedDocument.value == document) {
      return;
    }

    _selectedDocument.value = document;

    WidgetsBinding.instance.addPostFrameCallback((_) {
      final targetContext = _documentTopKey.currentContext;

      if (targetContext == null) {
        return;
      }

      Scrollable.ensureVisible(
        targetContext,
        duration: const Duration(milliseconds: 420),
        curve: Curves.easeInOutCubic,
      );
    });
  }

  /// Reports the agreement, but only when the box is ticked.
  void _agreeAndContinue() {
    if (!_hasAccepted.value) {
      return;
    }

    if (widget.onAgree != null) {
      widget.onAgree!();
      return;
    }

    Navigator.maybePop(context, true);
  }

  /// Reports that the traveller did not agree.
  void _decline() {
    if (widget.onDecline != null) {
      widget.onDecline!();
      return;
    }

    Navigator.maybePop(context, false);
  }

  /// Releases the notifiers.
  @override
  void dispose() {
    _selectedDocument.dispose();
    _hasAccepted.dispose();
    super.dispose();
  }

  /// Builds the header, the document and the agreement area, which stays
  /// visible at the bottom.
  @override
  Widget build(BuildContext context) {
    final colorScheme = Theme.of(context).colorScheme;

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: startupOverlayStyle(colorScheme),
      child: Scaffold(
        resizeToAvoidBottomInset: false,
        backgroundColor: AppTheme.card(colorScheme),
        body: LayoutBuilder(
          builder: (_, constraints) {
            final screenHeight = constraints.maxHeight;
            final heroHeight = (screenHeight * 0.40)
                .clamp(226.0, 280.0)
                .toDouble();
            final panelTop = (heroHeight - 34).clamp(0.0, screenHeight);

            return Stack(
              children: [
                Positioned(
                  top: 0,
                  left: 0,
                  right: 0,
                  height: heroHeight,
                  child: AuthHero(
                    compact: false,
                    onBack: _goBack,
                    badgeLabel: 'LEGAL',
                    badgeIcon: Icons.policy_outlined,
                    badgeSemanticsLabel: 'Trip Logic legal documents',
                    titleLead: 'Legal & ',
                    titleAccent: 'Privacy',
                    subtitle:
                        'Please review these documents before continuing.',
                  ),
                ),
                Positioned.fill(
                  top: panelTop,
                  child: AuthSheet(
                    maxWidth: 720,
                    padding: const EdgeInsets.fromLTRB(22, 28, 22, 30),
                    child: Column(
                      key: _documentTopKey,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const _SectionLabel(),
                        const SizedBox(height: 16),
                        const AuthSheetHeading(
                          title: 'Before you continue',
                          subtitle:
                              'Trip Logic uses location and travel preferences to provide recommendations, routes and itineraries.',
                        ),
                        const SizedBox(height: 22),
                        const _LegalNotice(),
                        const SizedBox(height: 24),
                        ValueListenableBuilder<_LegalDocument>(
                          valueListenable: _selectedDocument,
                          builder: (_, selectedDocument, _) => Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              _DocumentPill(
                                selectedDocument: selectedDocument,
                                onTermsPressed: () =>
                                    _selectDocument(_LegalDocument.terms),
                                onPrivacyPressed: () =>
                                    _selectDocument(_LegalDocument.privacy),
                              ),
                              const SizedBox(height: 22),
                              selectedDocument == _LegalDocument.terms
                                  ? const _LegalDocumentView(
                                      key: ValueKey('terms'),
                                      title: 'Terms and Conditions',
                                      subtitle:
                                          'Responsible and lawful use of Trip Logic.',
                                      sections: _termsSections,
                                      contactDescription:
                                          'For questions about these Terms and Conditions, contact:',
                                    )
                                  : const _LegalDocumentView(
                                      key: ValueKey('privacy'),
                                      title: 'Privacy Policy',
                                      subtitle:
                                          'How Trip Logic handles your information.',
                                      sections: _privacySections,
                                      contactDescription:
                                          'For questions about the Privacy Policy, contact:',
                                    ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
            );
          },
        ),
        bottomNavigationBar: ValueListenableBuilder<bool>(
          valueListenable: _hasAccepted,
          builder: (_, value, _) => _AgreementArea(
            value: value,
            onChanged: (value) => _hasAccepted.value = value,
            onAgree: _agreeAndContinue,
            onDecline: _decline,
          ),
        ),
      ),
    );
  }
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel();

  /// Builds the small label above the document.
  @override
  Widget build(BuildContext context) {
    return const TripTag(
      label: 'YOUR TRIP, YOUR CHOICE',
      icon: Icons.verified_user_outlined,
      tone: TripTagTone.accent,
    );
  }
}

class _LegalNotice extends StatelessWidget {
  const _LegalNotice();

  /// Builds the notice about booked accommodation and data protection law.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final noticeStyle = theme.textTheme.bodySmall?.copyWith(height: 1.5);

    return TripCard(
      color: colorScheme.surface,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TripIconTile(
            icon: Icons.info_outline_rounded,
            size: 42,
            color: AppTheme.onAccentSoft(Theme.of(context).colorScheme),
            background: AppTheme.accentSoft(Theme.of(context).colorScheme),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Important notice', style: theme.textTheme.titleSmall),
                const SizedBox(height: 6),
                Text(
                  'Trip Logic can use accommodation you arranged elsewhere as a location for trip planning.',
                  style: noticeStyle,
                ),
                const SizedBox(height: 6),
                Text(
                  'Sri Lanka’s Personal Data Protection Act, No. 9 of 2022 regulates personal-data processing and was amended by Act No. 22 of 2025.',
                  style: noticeStyle,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _DocumentPill extends StatelessWidget {
  const _DocumentPill({
    required this.selectedDocument,
    required this.onTermsPressed,
    required this.onPrivacyPressed,
  });

  final _LegalDocument selectedDocument;
  final VoidCallback onTermsPressed;
  final VoidCallback onPrivacyPressed;

  /// Builds the switch between the terms and the privacy policy.
  @override
  Widget build(BuildContext context) {
    return TripSegmentedControl<_LegalDocument>(
      selected: selectedDocument,
      trackColor: Theme.of(context).brightness == Brightness.dark
          ? AppTheme.fieldFill(Theme.of(context).colorScheme)
          : null,
      segments: const [
        TripSegment(
          value: _LegalDocument.terms,
          label: 'Terms & Conditions',
          icon: Icons.description_outlined,
        ),
        TripSegment(
          value: _LegalDocument.privacy,
          label: 'Privacy Policy',
          icon: Icons.shield_outlined,
        ),
      ],
      onSelected: (document) => document == _LegalDocument.terms
          ? onTermsPressed()
          : onPrivacyPressed(),
    );
  }
}

class _LegalDocumentView extends StatelessWidget {
  const _LegalDocumentView({
    super.key,
    required this.title,
    required this.subtitle,
    required this.sections,
    required this.contactDescription,
  });

  final String title;
  final String subtitle;
  final List<_LegalSectionData> sections;
  final String contactDescription;

  /// Builds one document with its title and folding sections, of which the
  /// first is open.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final expansionTheme = theme.copyWith(
      splashFactory: NoSplash.splashFactory,
      dividerColor: AppColors.transparent,
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TripCard(
          color: colorScheme.primary,
          border: false,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              TripIconTile(
                icon: title == 'Privacy Policy'
                    ? Icons.shield_outlined
                    : Icons.description_outlined,
                size: 46,
                color: AppTheme.onAccent,
                background: AppTheme.accent,
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: theme.textTheme.titleLarge?.copyWith(
                        color: colorScheme.onPrimary,
                      ),
                    ),
                    const SizedBox(height: 5),
                    Text(
                      subtitle,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: colorScheme.onPrimary.withValues(alpha: .9),
                      ),
                    ),
                    const SizedBox(height: 12),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 5,
                      ),
                      decoration: BoxDecoration(
                        color: colorScheme.onPrimary.withValues(alpha: .12),
                        borderRadius: AppRadii.pillAll,
                      ),
                      child: Text(
                        'Last updated: 13 July 2026',
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: colorScheme.onPrimary,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 20),
        SelectableText(
          sections.first.paragraphs.first,
          style: theme.textTheme.bodyMedium?.copyWith(
            color: colorScheme.onSurfaceVariant,
            height: 1.6,
          ),
        ),
        const SizedBox(height: 20),
        TripCard(
          padding: EdgeInsets.zero,
          color: colorScheme.surface,
          child: Theme(
            data: expansionTheme,
            child: Column(
              children: [
                for (var index = 0; index < sections.length; index++) ...[
                  _LegalExpansionTile(
                    section: sections[index],
                    initiallyExpanded: index == 0,
                  ),
                  if (index != sections.length - 1)
                    const Divider(indent: 18, endIndent: 18),
                ],
              ],
            ),
          ),
        ),
        const SizedBox(height: 22),
        _ContactSection(description: contactDescription),
      ],
    );
  }
}

class _LegalExpansionTile extends StatelessWidget {
  const _LegalExpansionTile({
    required this.section,
    required this.initiallyExpanded,
  });

  final _LegalSectionData section;
  final bool initiallyExpanded;

  /// Builds one folding section that remembers whether it is open.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    return ExpansionTile(
      key: PageStorageKey<String>('${section.number}-${section.title}'),
      initiallyExpanded: initiallyExpanded,
      maintainState: true,
      tilePadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
      childrenPadding: const EdgeInsets.fromLTRB(18, 0, 18, 18),
      iconColor: colorScheme.onSurface,
      collapsedIconColor: colorScheme.onSurfaceVariant,
      leading: Container(
        width: 36,
        height: 36,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          color: AppTheme.accentSoft(colorScheme),
          borderRadius: AppRadii.smallAll,
        ),
        child: Text(
          section.number,
          style: theme.textTheme.labelLarge?.copyWith(
            color: AppTheme.onAccentSoft(colorScheme),
            fontWeight: FontWeight.w800,
          ),
        ),
      ),
      title: Text(section.title, style: theme.textTheme.titleSmall),
      children: [_SectionContent(section: section)],
    );
  }
}

class _SectionContent extends StatelessWidget {
  const _SectionContent({required this.section});

  final _LegalSectionData section;

  /// Builds the paragraphs of a section. Selectable text scrolls, so each one
  /// needs a saved position separate from the open or closed section.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final paragraphStyle = theme.textTheme.bodyMedium?.copyWith(
      color: theme.colorScheme.onSurfaceVariant,
      fontSize: 13.5,
      height: 1.58,
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (var index = 0; index < section.paragraphs.length; index++) ...[
          SelectableText(
            section.paragraphs[index],
            key: PageStorageKey<String>(
              'legal-paragraph-${section.number}-${section.title}-$index',
            ),
            style: paragraphStyle,
          ),
          if (index != section.paragraphs.length - 1)
            const SizedBox(height: 10),
        ],
      ],
    );
  }
}

class _ContactSection extends StatelessWidget {
  const _ContactSection({required this.description});

  final String description;

  /// Builds the card with the support contact.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    return TripCard(
      color: colorScheme.surface,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const TripIconTile(icon: Icons.support_agent_rounded, size: 40),
              const SizedBox(width: 12),
              Text('Contact', style: theme.textTheme.titleMedium),
            ],
          ),
          const SizedBox(height: 13),
          Text(description, style: theme.textTheme.bodySmall),
          const SizedBox(height: 15),
          const _ContactRow(
            icon: Icons.person_outline_rounded,
            label: 'Support',
            value: 'Trip Logic Support',
          ),
          const SizedBox(height: 12),
          const _ContactRow(
            icon: Icons.mail_outline_rounded,
            label: 'Email',
            value: 'support@triplogic.app',
          ),
        ],
      ),
    );
  }
}

class _ContactRow extends StatelessWidget {
  const _ContactRow({
    required this.icon,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final String label;
  final String value;

  /// Builds one line of contact details.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 19, color: colorScheme.onSurfaceVariant),
        const SizedBox(width: 11),
        SizedBox(
          width: 76,
          child: Text(
            label,
            style: theme.textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w600,
            ),
          ),
        ),
        Expanded(
          child: SelectableText(
            value,
            style: theme.textTheme.bodySmall?.copyWith(
              color: colorScheme.onSurface,
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
      ],
    );
  }
}

class _AgreementArea extends StatelessWidget {
  const _AgreementArea({
    required this.value,
    required this.onChanged,
    required this.onAgree,
    required this.onDecline,
  });

  final bool value;
  final ValueChanged<bool> onChanged;
  final VoidCallback onAgree;
  final VoidCallback onDecline;

  /// Builds the tick box and both buttons. The agree button works only after
  /// the box is ticked.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final textScale = MediaQuery.textScalerOf(context).scale(1);
    final emphasisStyle = TextStyle(
      color: colorScheme.onSurface,
      fontWeight: FontWeight.w700,
    );
    final declineButton = OutlinedButton(
      onPressed: onDecline,
      style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(54)),
      child: const Text('Decline'),
    );
    final agreeButton = FilledButton(
      onPressed: value ? onAgree : null,
      style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(54)),
      child: const Text('Agree and Continue', textAlign: TextAlign.center),
    );

    return DecoratedBox(
      decoration: BoxDecoration(
        color: AppTheme.card(colorScheme),
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadii.large),
        ),
        boxShadow: [
          BoxShadow(
            color: AppColors.black.withValues(
              alpha: colorScheme.brightness == Brightness.dark ? .40 : .10,
            ),
            blurRadius: 24,
            offset: const Offset(0, -6),
          ),
        ],
      ),
      child: SafeArea(
        top: false,
        child: Center(
          heightFactor: 1,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 720),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(18, 12, 18, 14),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  MergeSemantics(
                    child: InkWell(
                      onTap: () => onChanged(!value),
                      borderRadius: AppRadii.mediumAll,
                      child: Padding(
                        padding: const EdgeInsets.all(10),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            SizedBox.square(
                              dimension: 24,
                              child: Checkbox(
                                value: value,
                                materialTapTargetSize:
                                    MaterialTapTargetSize.shrinkWrap,
                                onChanged: (newValue) =>
                                    onChanged(newValue ?? false),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Text.rich(
                                TextSpan(
                                  style: theme.textTheme.bodySmall?.copyWith(
                                    height: 1.45,
                                  ),
                                  children: [
                                    const TextSpan(
                                      text: 'I have read and agree to the ',
                                    ),
                                    TextSpan(
                                      text: 'Trip Logic Terms and Conditions',
                                      style: emphasisStyle,
                                    ),
                                    const TextSpan(text: ' and '),
                                    TextSpan(
                                      text: 'Privacy Policy.',
                                      style: emphasisStyle,
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 10),
                  LayoutBuilder(
                    builder: (_, constraints) {
                      final stackButtons =
                          constraints.maxWidth < 320 || textScale > 1.25;

                      if (stackButtons) {
                        return Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            declineButton,
                            const SizedBox(height: 10),
                            agreeButton,
                          ],
                        );
                      }

                      return Row(
                        children: [
                          Expanded(flex: 2, child: declineButton),
                          const SizedBox(width: 12),
                          Expanded(flex: 3, child: agreeButton),
                        ],
                      );
                    },
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _LegalSectionData {
  const _LegalSectionData({
    required this.number,
    required this.title,
    required this.paragraphs,
  });

  final String number;
  final String title;
  final List<String> paragraphs;
}

const _termsSections = <_LegalSectionData>[
  _LegalSectionData(
    number: '1',
    title: 'Using the App',
    paragraphs: [
      'By using Trip Logic, you agree to use the application responsibly and only for lawful travel-planning purposes.',
      'Trip Logic provides recommendations for attractions, hotels, restaurants, routes, and itinerary plans based on information such as your location, available time, travel partner type, and weather conditions.',
    ],
  ),
  _LegalSectionData(
    number: '2',
    title: 'Recommendations and Guidance',
    paragraphs: [
      'Recommendations are provided for general guidance. Place details and weather conditions can change.',
      'You should verify important information with the relevant venue or official service before travelling.',
    ],
  ),
  _LegalSectionData(
    number: '3',
    title: 'Third-Party Services',
    paragraphs: [
      'Trip Logic depends on third-party services for maps, location data, places, routes, weather, and recommendation explanations.',
      'Place data comes from the Overture Maps Foundation (CDLA-Permissive-2.0 and CC0-1.0, docs.overturemaps.org/attribution) and © OpenStreetMap contributors (ODbL 1.0, openstreetmap.org/copyright), using the Sri Lanka extract by Geofabrik. Records were filtered, categorised and deduplicated. The data and licence terms are at github.com/DillonFernandez/TripLogic/tree/main/backend/data/places-20261222.',
      'We are not responsible for errors, service interruptions, delays, losses, or injuries resulting from inaccurate third-party information or decisions made using the application.',
    ],
  ),
  _LegalSectionData(
    number: '4',
    title: 'Your Responsibility',
    paragraphs: [
      'You remain responsible for your travel choices, personal safety, and compliance with local laws and official instructions.',
    ],
  ),
  _LegalSectionData(
    number: '5',
    title: 'Acceptance',
    paragraphs: [
      'By selecting Agree and Continue, you confirm that you have read and accepted these Terms and Conditions and the Privacy Policy.',
    ],
  ),
];

const _privacySections = <_LegalSectionData>[
  _LegalSectionData(
    number: '1',
    title: 'Information Processed',
    paragraphs: [
      'Trip Logic respects your privacy and only processes information required to provide its features.',
      'With your permission, the application can access your current location to provide nearby recommendations, calculate routes, and create suitable itinerary plans.',
    ],
  ),
  _LegalSectionData(
    number: '2',
    title: 'How It Is Used',
    paragraphs: [
      'Trip Logic can also process information you provide, including your available time, travel partner type, and selected destinations.',
      'This information is used to improve recommendations and generate suitable itinerary plans.',
    ],
  ),
  _LegalSectionData(
    number: '3',
    title: 'Location Permission',
    paragraphs: [
      'You can disable location permission at any time through your device settings. Some location-based features may not function correctly without this permission.',
      'Trip Logic does not access your location when it is not needed for an active feature.',
    ],
  ),
  _LegalSectionData(
    number: '4',
    title: 'Sharing With External Services',
    paragraphs: [
      'Limited information can be shared with trusted third-party services when required for place searches, maps, routes, weather information, and recommendation explanations.',
      'Trip Logic does not sell your personal information.',
    ],
  ),
  _LegalSectionData(
    number: '5',
    title: 'Protection and Rights',
    paragraphs: [
      'Reasonable measures are used to protect information processed through the application. However, no mobile application or online service can guarantee complete security.',
      'Sri Lanka’s Personal Data Protection Act provides rights relating to access, correction, and withdrawal of consent for personal-data processing.',
    ],
  ),
];
