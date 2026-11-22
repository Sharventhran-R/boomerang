import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/report_model.dart';
import 'package:frontend/services/location_service.dart';
import 'package:frontend/ui/screens/create_report_screen.dart';
import 'package:frontend/ui/screens/report_details_screen.dart';
import 'package:frontend/ui/screens/settings_screen.dart';
import 'package:frontend/ui/widgets/location_rationale_sheet.dart';
import 'package:frontend/ui/widgets/status_label.dart';

void main() {
  Widget buildTestableWidget(Widget child) {
    return MaterialApp(
      theme: ThemeData.dark(),
      home: Scaffold(body: child),
    );
  }

  group('Phase 10.6: Location Rationale & Pre-Permission Tests', () {
    testWidgets('LocationRationaleSheet renders all key privacy disclosures', (
      WidgetTester tester,
    ) async {
      await tester.pumpWidget(
        buildTestableWidget(const LocationRationaleSheet()),
      );
      await tester.pumpAndSettle();

      expect(find.text('Location Access & Privacy'), findsOneWidget);
      expect(find.text('Discover Nearby Reports'), findsOneWidget);
      expect(find.text('Differential Privacy (~1.1 km)'), findsOneWidget);
      expect(find.text('While-Using-App Only'), findsOneWidget);
      expect(find.text('Full Manual Control'), findsOneWidget);
      expect(find.text('Enable GPS Location'), findsOneWidget);
      expect(find.text('Select Manually on Map'), findsOneWidget);
    });

    testWidgets('Tapping Enable GPS Location returns true', (
      WidgetTester tester,
    ) async {
      bool? result;

      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData.dark(),
          home: Scaffold(
            body: Builder(
              builder: (context) {
                return ElevatedButton(
                  onPressed: () async {
                    result = await showLocationRationaleSheet(context);
                  },
                  child: const Text('Open Sheet'),
                );
              },
            ),
          ),
        ),
      );

      await tester.tap(find.text('Open Sheet'));
      await tester.pumpAndSettle();

      expect(find.text('Enable GPS Location'), findsOneWidget);
      await tester.tap(find.text('Enable GPS Location'));
      await tester.pumpAndSettle();

      expect(result, isTrue);
    });

    testWidgets('Tapping Select Manually on Map returns false', (
      WidgetTester tester,
    ) async {
      bool? result;

      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData.dark(),
          home: Scaffold(
            body: Builder(
              builder: (context) {
                return ElevatedButton(
                  onPressed: () async {
                    result = await showLocationRationaleSheet(context);
                  },
                  child: const Text('Open Sheet'),
                );
              },
            ),
          ),
        ),
      );

      await tester.tap(find.text('Open Sheet'));
      await tester.pumpAndSettle();

      expect(find.text('Select Manually on Map'), findsOneWidget);
      await tester.tap(find.text('Select Manually on Map'));
      await tester.pumpAndSettle();

      expect(result, isFalse);
    });
  });

  group('Phase 10.6: User-Facing Coordinate Privacy Badges', () {
    testWidgets(
      'ReportDetailsScreen shows Approximate Location badge for non-owner reports',
      (WidgetTester tester) async {
        await tester.pumpWidget(
          buildTestableWidget(
            const ReportDetailsScreen(
              title: 'Lost Backpack',
              category: 'Bag',
              locationDescription: 'Central Station Terminal',
            ),
          ),
        );
        await tester.pumpAndSettle();

        expect(
          find.textContaining('Approximate Location (~1.1 km area'),
          findsOneWidget,
        );
      },
    );

    testWidgets(
      'CreateReportScreen displays location privacy protection banner',
      (WidgetTester tester) async {
        await tester.pumpWidget(
          buildTestableWidget(
            const CreateReportScreen(initialStatus: ReportStatus.missing),
          ),
        );
        await tester.pumpAndSettle();

        expect(
          find.textContaining(
            'Location Privacy: Exact incident coordinates are visible only to you.',
          ),
          findsOneWidget,
        );
      },
    );

    testWidgets(
      'SettingsScreen displays differential privacy and safeguards section',
      (WidgetTester tester) async {
        await tester.pumpWidget(buildTestableWidget(const SettingsScreen()));
        await tester.pumpAndSettle();

        expect(find.text('LOCATION & PRIVACY'), findsOneWidget);
        expect(
          find.text('Location Access: Enabled (High Precision)'),
          findsOneWidget,
        );
        expect(
          find.text('Differential Privacy Grid (~1.1 km)'),
          findsOneWidget,
        );
        expect(find.text('Counterparty Privacy Shield'), findsOneWidget);
        expect(find.text('Location Privacy & Safeguards'), findsOneWidget);

        // Ensure mandatory privacy protections are ACTIVE and cannot be toggled/disabled by the user
        final diffPrivacyTile = find.widgetWithText(
          ListTile,
          'Differential Privacy Grid (~1.1 km)',
        );
        final counterpartyTile = find.widgetWithText(
          ListTile,
          'Counterparty Privacy Shield',
        );

        expect(
          find.descendant(of: diffPrivacyTile, matching: find.text('ACTIVE')),
          findsOneWidget,
        );
        expect(
          find.descendant(of: diffPrivacyTile, matching: find.byType(Switch)),
          findsNothing,
        );

        expect(
          find.descendant(of: counterpartyTile, matching: find.text('ACTIVE')),
          findsOneWidget,
        );
        expect(
          find.descendant(of: counterpartyTile, matching: find.byType(Switch)),
          findsNothing,
        );
      },
    );
  });

  group('Phase 10.6: ReportModel Coordinate Privacy Flags', () {
    test(
      'ReportModel defaults isApproximateLocation to true for public json',
      () {
        final json = {
          'id': '123e4567-e89b-12d3-a456-426614174000',
          'title': 'Lost Keys',
          'type': 'MISSING',
          'category': 'KEYS',
          'description': 'Keychain with 3 keys',
          'latitude': 37.77,
          'longitude': -122.42,
          'is_approximate_location': true,
          'created_by_user_id': 'other-user-uuid',
        };

        final report = ReportModel.fromBackendJson(
          json,
          currentUserId: 'my-user-uuid',
        );
        expect(report.isApproximateLocation, isTrue);
        expect(report.isUserReport, isFalse);
      },
    );

    test('ReportModel sets isApproximateLocation to false for owner', () {
      final json = {
        'id': '123e4567-e89b-12d3-a456-426614174000',
        'title': 'My Lost Keys',
        'type': 'MISSING',
        'category': 'KEYS',
        'description': 'Keychain with 3 keys',
        'latitude': 37.774929,
        'longitude': -122.419415,
        'is_approximate_location': false,
        'created_by_user_id': 'my-user-uuid',
      };

      final report = ReportModel.fromBackendJson(
        json,
        currentUserId: 'my-user-uuid',
      );
      expect(report.isApproximateLocation, isFalse);
      expect(report.isUserReport, isTrue);
    });
  });

  group('Phase 10.6: LocationService Manual Fallback Verification', () {
    test(
      'setManualLocation correctly establishes manual search anchor without GPS',
      () {
        final service = LocationService.instance;
        service.clearLocation();

        expect(service.hasLocation, isFalse);
        expect(service.currentLocation, isNull);

        service.setManualLocation(
          latitude: 12.9716,
          longitude: 77.5946,
          label: 'Bangalore City Center',
        );

        expect(service.hasLocation, isTrue);
        final loc = service.currentLocation!;
        expect(loc.latitude, equals(12.9716));
        expect(loc.longitude, equals(77.5946));
        expect(loc.isManual, isTrue);
        expect(loc.label, equals('Bangalore City Center'));
        expect(service.errorMessage, isNull);

        service.clearLocation();
        expect(service.hasLocation, isFalse);
        expect(service.currentLocation, isNull);
      },
    );
  });
}
