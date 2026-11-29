import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/user_model.dart';
import 'package:frontend/services/auth_service.dart';
import 'package:frontend/ui/screens/admin_moderation_screen.dart';
import 'package:frontend/ui/screens/report_details_screen.dart';
import 'package:frontend/ui/screens/settings_screen.dart';
import 'package:frontend/ui/widgets/report_listing_sheet.dart';
import 'package:frontend/ui/widgets/status_label.dart';

void main() {
  Widget buildTestableWidget(Widget child) {
    return MaterialApp(
      theme: ThemeData.dark(),
      home: Scaffold(body: child),
    );
  }

  tearDown(() {
    AuthService.instance.clearSessionForTesting();
  });

  group('Phase 10.7: ReportListingSheet Tests', () {
    testWidgets('ReportListingSheet renders categories and input fields', (
      WidgetTester tester,
    ) async {
      await tester.pumpWidget(
        buildTestableWidget(
          const ReportListingSheet(
            reportId: 'rep-1234-abcd',
            reportTitle: 'Lost Leather Wallet',
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Report Listing'), findsOneWidget);
      expect(find.text('SELECT A REASON'), findsOneWidget);
      expect(find.text('Spam or Misleading'), findsOneWidget);
      expect(find.text('Suspicious or Fraudulent'), findsOneWidget);
      expect(find.text('Duplicate Listing'), findsOneWidget);
      expect(find.text('Harassment / Inappropriate'), findsOneWidget);
      expect(find.text('Other Policy Violation'), findsOneWidget);
      expect(find.text('ADDITIONAL DETAILS (OPTIONAL)'), findsOneWidget);
      expect(find.text('Submit Report'), findsOneWidget);
      expect(find.text('Cancel'), findsOneWidget);
    });

    testWidgets('Selecting category updates selection state', (
      WidgetTester tester,
    ) async {
      await tester.pumpWidget(
        buildTestableWidget(
          const ReportListingSheet(
            reportId: 'rep-1234-abcd',
            reportTitle: 'Lost Leather Wallet',
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Tap on 'Suspicious or Fraudulent'
      await tester.tap(find.text('Suspicious or Fraudulent'));
      await tester.pumpAndSettle();

      // Enter additional text details
      final textField = find.byType(TextField);
      expect(textField, findsOneWidget);
      await tester.enterText(textField, 'Demanding money upfront for return.');
      await tester.pumpAndSettle();

      expect(find.text('Demanding money upfront for return.'), findsOneWidget);
    });

    testWidgets('Cancel button dismisses the sheet', (
      WidgetTester tester,
    ) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData.dark(),
          home: Scaffold(
            body: Builder(
              builder: (context) {
                return ElevatedButton(
                  onPressed: () {
                    showReportListingSheet(
                      context: context,
                      reportId: 'rep-test',
                      reportTitle: 'Test Item',
                    );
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

      expect(find.text('Report Listing'), findsOneWidget);

      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();

      expect(find.text('Report Listing'), findsNothing);
    });
  });

  group('Phase 10.7: ReportDetailsScreen Moderation Action', () {
    testWidgets('ReportDetailsScreen shows report listing flag button', (
      WidgetTester tester,
    ) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData.dark(),
          home: const ReportDetailsScreen(
            reportId: 'report-mod-99',
            title: 'Lost Backpack',
            category: 'BAGS',
            status: ReportStatus.missing,
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Verify flag icon button exists in AppBar actions
      expect(find.byIcon(Icons.flag_outlined), findsOneWidget);
      expect(find.byTooltip('Report Listing'), findsOneWidget);
    });
  });

  group('Phase 10.7: SettingsScreen RBAC Navigation', () {
    testWidgets('Ordinary user does NOT see Administration section', (
      WidgetTester tester,
    ) async {
      AuthService.instance.setSessionForTesting(
        user: UserModel(
          id: 'user-regular-1',
          name: 'Regular Joe',
          email: 'joe@example.com',
          role: 'USER',
        ),
        accessToken: 'mock-token',
      );

      await tester.pumpWidget(buildTestableWidget(const SettingsScreen()));
      await tester.pumpAndSettle();

      expect(find.text('ADMINISTRATION'), findsNothing);
      expect(find.text('Moderation Console'), findsNothing);
    });

    testWidgets(
      'Admin user DOES see Administration section with Moderation Console',
      (WidgetTester tester) async {
        AuthService.instance.setSessionForTesting(
          user: UserModel(
            id: 'user-admin-1',
            name: 'Admin Jane',
            email: 'admin@example.com',
            role: 'ADMIN',
          ),
          accessToken: 'mock-admin-token',
        );

        await tester.pumpWidget(buildTestableWidget(const SettingsScreen()));
        await tester.pumpAndSettle();

        expect(find.text('ADMINISTRATION'), findsOneWidget);
        expect(find.text('Moderation Console'), findsOneWidget);
      },
    );
  });

  group('Phase 10.7: AdminModerationScreen UI Tests', () {
    testWidgets('AdminModerationScreen renders tabs and queue controls', (
      WidgetTester tester,
    ) async {
      AuthService.instance.setSessionForTesting(
        user: UserModel(
          id: 'user-admin-1',
          name: 'Admin Jane',
          email: 'admin@example.com',
          role: 'ADMIN',
        ),
        accessToken: 'mock-admin-token',
      );

      await tester.pumpWidget(
        buildTestableWidget(const AdminModerationScreen()),
      );
      await tester.pumpAndSettle();

      expect(find.text('Moderation Console'), findsOneWidget);
      expect(find.text('Open'), findsOneWidget);
      expect(find.text('Under Review'), findsOneWidget);
      expect(find.text('Action Taken'), findsOneWidget);
      expect(find.text('Dismissed'), findsOneWidget);

      // Tap on 'Under Review' tab
      await tester.tap(find.text('Under Review'));
      await tester.pumpAndSettle();

      // Tap on 'Action Taken' tab
      await tester.tap(find.text('Action Taken'));
      await tester.pumpAndSettle();

      // Tap on 'Dismissed' tab
      await tester.tap(find.text('Dismissed'));
      await tester.pumpAndSettle();
    });
  });
}
