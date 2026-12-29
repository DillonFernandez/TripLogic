// Shows the terms and the privacy policy.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/photo_credits.dart';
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

  /// Builds the photo header, the document and the agreement area, which stays
  /// visible at the bottom.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final dark = Theme.of(context).brightness == Brightness.dark;
    final top = MediaQuery.paddingOf(context).top;
    final secondary = text.bodyMedium?.copyWith(color: colors.secondaryText);

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: AppTheme.overlayStyle(context),
      child: Scaffold(
        resizeToAvoidBottomInset: false,
        body: Column(
          children: [
            Expanded(
              child: TripStatusVeil(
                child: SingleChildScrollView(
                  child: Stack(
                    children: [
                      SizedBox(
                        height: top + 320,
                        width: double.infinity,
                        child: Stack(
                          fit: StackFit.expand,
                          children: [
                            if (dark)
                              const TripPhotoView(
                                TripPhoto.lighthouseDusk,
                                alignment: Alignment(-.55, 0),
                              )
                            else
                              const TripSkyPhoto(
                                TripPhoto.lighthouse,
                                sky: Color(0xFFD3DADF),
                                horizon: .36,
                                alignment: Alignment(-.5, 0),
                              ),
                            TripPhotoFade(
                              from: dark ? .5 : .58,
                              veil: dark ? .42 : 0,
                            ),
                          ],
                        ),
                      ),
                      Center(
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 720),
                          child: Padding(
                            padding: EdgeInsets.fromLTRB(20, top + 10, 20, 28),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                Align(
                                  alignment: Alignment.centerLeft,
                                  child: Transform.translate(
                                    offset: const Offset(-6, 0),
                                    child: TripCircleButton(
                                      icon: TripIcons.back,
                                      tooltip: 'Back',
                                      style: TripCircleStyle.glass,
                                      onPressed: _goBack,
                                    ),
                                  ),
                                ),
                                const SizedBox(height: 16),
                                Semantics(
                                  header: true,
                                  child: Text(
                                    'Legal &\nPrivacy',
                                    style: text.displaySmall,
                                  ),
                                ),
                                const SizedBox(height: 118),
                                Text(
                                  'Before you continue',
                                  style: text.titleLarge,
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  'Your trip, your choice. Please review these documents. Trip Logic uses location and travel preferences to provide recommendations, routes and itineraries.',
                                  style: secondary,
                                ),
                                const SizedBox(height: 20),
                                const _LegalNotice(),
                                const SizedBox(height: 20),
                                ValueListenableBuilder<_LegalDocument>(
                                  valueListenable: _selectedDocument,
                                  builder: (_, selected, _) => Column(
                                    key: _documentTopKey,
                                    crossAxisAlignment:
                                        CrossAxisAlignment.stretch,
                                    children: [
                                      TripSegmentedControl<_LegalDocument>(
                                        selected: selected,
                                        segments: const [
                                          TripSegment(
                                            value: _LegalDocument.terms,
                                            label: 'Terms & Conditions',
                                          ),
                                          TripSegment(
                                            value: _LegalDocument.privacy,
                                            label: 'Privacy Policy',
                                          ),
                                        ],
                                        onSelected: _selectDocument,
                                      ),
                                      const SizedBox(height: 26),
                                      selected == _LegalDocument.terms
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
                      ),
                    ],
                  ),
                ),
              ),
            ),
            ValueListenableBuilder<bool>(
              valueListenable: _hasAccepted,
              builder: (_, hasAccepted, _) => _AgreementArea(
                value: hasAccepted,
                onChanged: (value) => _hasAccepted.value = value,
                onAgree: _agreeAndContinue,
                onDecline: _decline,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _LegalNotice extends StatelessWidget {
  const _LegalNotice();

  /// Builds the notice about booked accommodation and data protection law.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return TripCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Important notice', style: text.titleSmall),
          const SizedBox(height: 6),
          Text(
            'Trip Logic can use accommodation you arranged elsewhere as a location for trip planning.',
            style: text.bodySmall,
          ),
          const SizedBox(height: 8),
          Text(
            'Sri Lanka’s Personal Data Protection Act, No. 9 of 2022 regulates personal-data processing and was amended by Act No. 22 of 2025.',
            style: text.bodySmall,
          ),
        ],
      ),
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
    final text = Theme.of(context).textTheme;
    final secondary = text.bodyMedium?.copyWith(
      color: TripColors.of(context).secondaryText,
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Semantics(header: true, child: Text(title, style: text.headlineSmall)),
        const SizedBox(height: 4),
        Text(subtitle, style: secondary),
        const SizedBox(height: 4),
        Text('Last updated: 13 July 2026', style: text.labelSmall),
        const SizedBox(height: 18),
        SelectableText(sections.first.paragraphs.first, style: text.bodyMedium),
        const SizedBox(height: 10),
        Theme(
          data: Theme.of(context).copyWith(
            splashFactory: NoSplash.splashFactory,
            highlightColor: AppColors.transparent,
          ),
          child: Column(
            children: [
              for (final (index, section) in sections.indexed) ...[
                if (index > 0) const Divider(),
                _LegalExpansionTile(
                  section: section,
                  initiallyExpanded: index == 0,
                ),
              ],
            ],
          ),
        ),
        const SizedBox(height: 16),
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

  /// Builds one folding section that remembers whether it is open. Selectable
  /// text scrolls, so each paragraph needs a saved position of its own.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);

    return ExpansionTile(
      key: PageStorageKey<String>('${section.number}-${section.title}'),
      initiallyExpanded: initiallyExpanded,
      maintainState: true,
      shape: const Border(),
      collapsedShape: const Border(),
      tilePadding: const EdgeInsets.symmetric(horizontal: 4),
      childrenPadding: const EdgeInsets.fromLTRB(36, 0, 24, 18),
      expandedCrossAxisAlignment: CrossAxisAlignment.start,
      iconColor: colors.secondaryText,
      collapsedIconColor: colors.secondaryText,
      title: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 32,
            child: Text(
              section.number,
              style: text.titleSmall?.copyWith(color: colors.secondaryText),
            ),
          ),
          Expanded(child: Text(section.title, style: text.titleSmall)),
        ],
      ),
      children: [
        for (final (index, paragraph) in section.paragraphs.indexed) ...[
          if (index > 0) const SizedBox(height: 10),
          SelectableText(
            paragraph,
            key: PageStorageKey<String>(
              'legal-paragraph-${section.number}-${section.title}-$index',
            ),
            style: text.bodySmall?.copyWith(height: 1.5),
          ),
        ],
      ],
    );
  }
}

class _ContactSection extends StatelessWidget {
  const _ContactSection({required this.description});

  final String description;

  /// Builds the card with the support contact and the photo credits.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return TripCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text('Contact', style: text.titleSmall),
          const SizedBox(height: 6),
          Text(description, style: text.bodySmall),
          const SizedBox(height: 14),
          const _ContactRow(label: 'Support', value: 'Trip Logic Support'),
          const SizedBox(height: 14),
          const _ContactRow(label: 'Email', value: 'support@triplogic.app'),
          const SizedBox(height: 4),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text('Photos', style: text.bodySmall),
              TextButton(
                style: TextButton.styleFrom(
                  padding: EdgeInsets.zero,
                  textStyle: text.labelMedium,
                ),
                onPressed: () => showPhotoCredits(context),
                child: const Text('View photo credits'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ContactRow extends StatelessWidget {
  const _ContactRow({required this.label, required this.value});

  final String label;
  final String value;

  /// Builds one line of contact details.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(label, style: text.bodySmall),
        const SizedBox(width: 16),
        Expanded(
          child: SelectableText(
            value,
            textAlign: TextAlign.end,
            style: text.labelMedium,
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
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final stacked =
        MediaQuery.sizeOf(context).width < 340 ||
        MediaQuery.textScalerOf(context).scale(1) > 1.25;
    final emphasis = TextStyle(color: colors.text, fontWeight: FontWeight.w600);
    final decline = FilledButton(
      style: tripQuietButton(context),
      onPressed: onDecline,
      child: const Text('Decline'),
    );
    final agree = FilledButton(
      onPressed: value ? onAgree : null,
      child: const Text('Agree and Continue', textAlign: TextAlign.center),
    );

    return DecoratedBox(
      decoration: BoxDecoration(
        color: colors.background,
        border: Border(top: BorderSide(color: colors.separator)),
      ),
      child: SafeArea(
        top: false,
        child: Center(
          heightFactor: 1,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 720),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 12),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  MergeSemantics(
                    child: InkWell(
                      onTap: () => onChanged(!value),
                      borderRadius: AppRadii.thumbAll,
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(4, 8, 4, 12),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            SizedBox.square(
                              dimension: 24,
                              child: Transform.scale(
                                scale: 1.25,
                                child: Checkbox(
                                  value: value,
                                  materialTapTargetSize:
                                      MaterialTapTargetSize.shrinkWrap,
                                  onChanged: (newValue) =>
                                      onChanged(newValue ?? false),
                                ),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Text.rich(
                                TextSpan(
                                  style: text.bodySmall,
                                  children: [
                                    const TextSpan(
                                      text: 'I have read and agree to the ',
                                    ),
                                    TextSpan(
                                      text: 'Trip Logic Terms and Conditions',
                                      style: emphasis,
                                    ),
                                    const TextSpan(text: ' and '),
                                    TextSpan(
                                      text: 'Privacy Policy.',
                                      style: emphasis,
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
                  if (stacked) ...[
                    agree,
                    const SizedBox(height: 10),
                    decline,
                  ] else
                    Row(
                      children: [
                        Expanded(flex: 7, child: decline),
                        const SizedBox(width: 10),
                        Expanded(flex: 11, child: agree),
                      ],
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
      'Place photos come from Wikimedia Commons and Wikidata. Each photo belongs to its author and is used under the free licence shown in the photo credits.',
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
      'To find photos, the app sends the names and coordinates of places to Wikimedia. Your own location is never sent for this.',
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
