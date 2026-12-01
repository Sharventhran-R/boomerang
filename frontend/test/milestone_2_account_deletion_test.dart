import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:frontend/models/user_model.dart';
import 'package:frontend/services/auth_service.dart';
import 'package:frontend/ui/screens/settings_screen.dart';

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

  group('Milestone 2: Account Lifecycle & Security Closure Tests', () {
    test('UserModel parses isDeleted correctly', () {
      final jsonActive = {
        'id': 'user-123',
        'name': 'Active User',
        'email': 'active@example.com',
        'role': 'USER',
        'is_deleted': false,
      };
      final userActive = UserModel.fromJson(jsonActive);
      expect(userActive.isDeleted, false);

      final jsonDeleted = {
        'id': 'user-456',
        'name': 'Deleted User',
        'email': 'deleted@example.com',
        'role': 'USER',
        'is_deleted': true,
      };
      final userDeleted = UserModel.fromJson(jsonDeleted);
      expect(userDeleted.isDeleted, true);
    });

    testWidgets(
      'SettingsScreen renders Account Lifecycle section and Delete tile',
      (WidgetTester tester) async {
        AuthService.instance.setSessionForTesting(
          user: UserModel(
            id: 'user-789',
            name: 'Bob Test',
            email: 'bob@example.com',
            role: 'USER',
          ),
          accessToken: 'mock-token',
        );

        await tester.pumpWidget(buildTestableWidget(const SettingsScreen()));
        await tester.pumpAndSettle();

        // Scroll to ensure bottom tiles are visible
        await tester.drag(
          find.byType(SingleChildScrollView),
          const Offset(0, -600),
        );
        await tester.pumpAndSettle();

        expect(find.text('ACCOUNT LIFECYCLE & PRIVACY'), findsOneWidget);
        expect(find.text('Delete Account & Data'), findsOneWidget);
        expect(
          find.text(
            'Permanently remove personal data, cancel active reports, and revoke all sessions.',
          ),
          findsOneWidget,
        );
      },
    );

    testWidgets(
      'Tapping Delete Account displays confirmation consequences dialog',
      (WidgetTester tester) async {
        AuthService.instance.setSessionForTesting(
          user: UserModel(
            id: 'user-789',
            name: 'Bob Test',
            email: 'bob@example.com',
            role: 'USER',
          ),
          accessToken: 'mock-token',
        );

        await tester.pumpWidget(buildTestableWidget(const SettingsScreen()));
        await tester.pumpAndSettle();

        await tester.drag(
          find.byType(SingleChildScrollView),
          const Offset(0, -600),
        );
        await tester.pumpAndSettle();

        // Tap Delete Account tile
        await tester.tap(find.text('Delete Account & Data'));
        await tester.pumpAndSettle();

        // Verify dialog appears with consequences
        expect(find.text('Delete Account'), findsNWidgets(2)); // Title & button
        expect(
          find.textContaining('This action is permanent and irreversible'),
          findsOneWidget,
        );
        expect(
          find.textContaining(
            'Personal information (name, email) will be anonymized',
          ),
          findsOneWidget,
        );
        expect(
          find.textContaining(
            'Active Missing and Found reports will be cancelled',
          ),
          findsOneWidget,
        );
        expect(
          find.textContaining(
            'Push tokens, devices, and preferences will be purged',
          ),
          findsOneWidget,
        );
        expect(
          find.textContaining(
            'All active sessions will be terminated immediately',
          ),
          findsOneWidget,
        );

        // Verify inputs
        expect(find.text('Current Password'), findsOneWidget);
        expect(find.text("Type 'DELETE' to confirm"), findsOneWidget);

        // Cancel button dismisses dialog
        await tester.tap(find.text('Cancel'));
        await tester.pumpAndSettle();

        // Now dialog is closed
        expect(find.text('Current Password'), findsNothing);
      },
    );
  });
}
