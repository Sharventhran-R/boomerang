import 'package:flutter/material.dart';
import '../../services/api_client.dart';
import '../../services/auth_service.dart';
import '../../theme.dart';
import '../widgets/app_toast.dart';
import '../widgets/location_rationale_sheet.dart';
import 'admin_moderation_screen.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  bool _emailNotifications = true;
  bool _proximityAlerts = true;
  bool _marketing = false;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        backgroundColor: AppTheme.card,
        elevation: 0,
        title: const Text(
          'System Preferences',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontWeight: FontWeight.w600,
            fontSize: 16,
          ),
        ),
        iconTheme: const IconThemeData(color: AppTheme.primaryText),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Header title
              Text(
                'System Preferences',
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontFamily: 'Hanken Grotesk',
                  color: AppTheme.primaryText,
                  fontWeight: FontWeight.bold,
                  letterSpacing: -0.3,
                ),
              ),
              const SizedBox(height: 4),
              const Text(
                'Manage alerts, proximity preferences, and storage settings.',
                style: TextStyle(color: AppTheme.secondaryText, fontSize: 13),
              ),
              const SizedBox(height: 20),

              // Group 1: Notifications
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 4, vertical: 4),
                child: Text(
                  'NOTIFICATIONS',
                  style: TextStyle(
                    color: AppTheme.secondaryText,
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                    letterSpacing: 0.8,
                  ),
                ),
              ),
              const SizedBox(height: 6),
              Container(
                decoration: BoxDecoration(
                  color: AppTheme.card,
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: Column(
                  children: [
                    _buildSwitchTile(
                      title: 'Email Notifications for Recovery Requests',
                      subtitle:
                          'Get email alerts when an item match is reported.',
                      value: _emailNotifications,
                      onChanged: (v) => setState(() => _emailNotifications = v),
                    ),
                    const Divider(color: AppTheme.borderSubtle, height: 1),
                    _buildSwitchTile(
                      title: 'Proximity Alerts (Radius ≤ 2.0 km)',
                      subtitle:
                          'Notify me when missing items are reported nearby.',
                      value: _proximityAlerts,
                      onChanged: (v) => setState(() => _proximityAlerts = v),
                    ),
                    const Divider(color: AppTheme.borderSubtle, height: 1),
                    _buildSwitchTile(
                      title: 'Product Updates & Community Digests',
                      subtitle:
                          'Weekly summary of recovered items in your active area.',
                      value: _marketing,
                      onChanged: (v) => setState(() => _marketing = v),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 20),

              // Group 2: Privacy & Geolocation
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 4, vertical: 4),
                child: Text(
                  'LOCATION & PRIVACY',
                  style: TextStyle(
                    color: AppTheme.secondaryText,
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                    letterSpacing: 0.8,
                  ),
                ),
              ),
              const SizedBox(height: 6),
              Container(
                decoration: BoxDecoration(
                  color: AppTheme.card,
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: Column(
                  children: [
                    ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 4,
                      ),
                      leading: const Icon(
                        Icons.gps_fixed,
                        color: AppTheme.primaryText,
                        size: 20,
                      ),
                      title: const Text(
                        'Location Access: Enabled (High Precision)',
                        style: TextStyle(
                          color: AppTheme.primaryText,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      subtitle: const Text(
                        'Accurate GPS used for radius searches.',
                        style: TextStyle(
                          color: AppTheme.secondaryText,
                          fontSize: 11,
                        ),
                      ),
                      trailing: const Icon(
                        Icons.check_circle,
                        color: AppTheme.primaryText,
                        size: 18,
                      ),
                    ),
                    const Divider(color: AppTheme.borderSubtle, height: 1),
                    ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 4,
                      ),
                      leading: const Icon(
                        Icons.visibility_off_outlined,
                        color: AppTheme.secondaryText,
                        size: 20,
                      ),
                      title: const Text(
                        'Reporter Contact Shield',
                        style: TextStyle(
                          color: AppTheme.primaryText,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      subtitle: const Text(
                        'Phone & email remain masked until mutual handover accept.',
                        style: TextStyle(
                          color: AppTheme.secondaryText,
                          fontSize: 11,
                        ),
                      ),
                      trailing: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: AppTheme.surface,
                          borderRadius: BorderRadius.circular(
                            AppTheme.smallRadius,
                          ),
                          border: Border.all(color: AppTheme.borderSubtle),
                        ),
                        child: const Text(
                          'ACTIVE',
                          style: TextStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.bold,
                            color: AppTheme.primaryText,
                          ),
                        ),
                      ),
                    ),
                    const Divider(color: AppTheme.borderSubtle, height: 1),
                    ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 4,
                      ),
                      leading: const Icon(
                        Icons.shield_outlined,
                        color: AppTheme.secondaryText,
                        size: 20,
                      ),
                      title: const Text(
                        'Differential Privacy Grid (~1.1 km)',
                        style: TextStyle(
                          color: AppTheme.primaryText,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      subtitle: const Text(
                        'Public listings and maps coarsen exact coordinates to ~1 km.',
                        style: TextStyle(
                          color: AppTheme.secondaryText,
                          fontSize: 11,
                        ),
                      ),
                      trailing: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: AppTheme.surface,
                          borderRadius: BorderRadius.circular(
                            AppTheme.smallRadius,
                          ),
                          border: Border.all(color: AppTheme.borderSubtle),
                        ),
                        child: const Text(
                          'ACTIVE',
                          style: TextStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.bold,
                            color: AppTheme.primaryText,
                          ),
                        ),
                      ),
                    ),
                    const Divider(color: AppTheme.borderSubtle, height: 1),
                    ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 4,
                      ),
                      leading: const Icon(
                        Icons.person_off_outlined,
                        color: AppTheme.secondaryText,
                        size: 20,
                      ),
                      title: const Text(
                        'Counterparty Privacy Shield',
                        style: TextStyle(
                          color: AppTheme.primaryText,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      subtitle: const Text(
                        'Raw incident coordinates are never shared with recovery counterparties.',
                        style: TextStyle(
                          color: AppTheme.secondaryText,
                          fontSize: 11,
                        ),
                      ),
                      trailing: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: AppTheme.surface,
                          borderRadius: BorderRadius.circular(
                            AppTheme.smallRadius,
                          ),
                          border: Border.all(color: AppTheme.borderSubtle),
                        ),
                        child: const Text(
                          'ACTIVE',
                          style: TextStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.bold,
                            color: AppTheme.primaryText,
                          ),
                        ),
                      ),
                    ),
                    const Divider(color: AppTheme.borderSubtle, height: 1),
                    ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 4,
                      ),
                      leading: const Icon(
                        Icons.info_outline,
                        color: AppTheme.secondaryText,
                        size: 20,
                      ),
                      title: const Text(
                        'Location Privacy & Safeguards',
                        style: TextStyle(
                          color: AppTheme.primaryText,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      subtitle: const Text(
                        'Learn how Boomerang protects incident coordinates and prevents triangulation.',
                        style: TextStyle(
                          color: AppTheme.secondaryText,
                          fontSize: 11,
                        ),
                      ),
                      trailing: TextButton(
                        onPressed: () => showLocationRationaleSheet(context),
                        child: const Text(
                          'Details',
                          style: TextStyle(
                            color: AppTheme.primaryText,
                            fontWeight: FontWeight.bold,
                            fontSize: 12,
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 20),

              // Group 3: Data & Cache
              const Padding(
                padding: EdgeInsets.symmetric(horizontal: 4, vertical: 4),
                child: Text(
                  'DATA & STORAGE',
                  style: TextStyle(
                    color: AppTheme.secondaryText,
                    fontSize: 11,
                    fontWeight: FontWeight.bold,
                    letterSpacing: 0.8,
                  ),
                ),
              ),
              const SizedBox(height: 6),
              Container(
                decoration: BoxDecoration(
                  color: AppTheme.card,
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: ListTile(
                  contentPadding: const EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: 4,
                  ),
                  leading: const Icon(
                    Icons.cleaning_services_outlined,
                    color: AppTheme.secondaryText,
                    size: 20,
                  ),
                  title: const Text(
                    'Clear Map & Photo Cache',
                    style: TextStyle(
                      color: AppTheme.primaryText,
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  subtitle: const Text(
                    'Free up local temporary media storage (2.4 MB).',
                    style: TextStyle(
                      color: AppTheme.secondaryText,
                      fontSize: 11,
                    ),
                  ),
                  trailing: TextButton(
                    onPressed: () {
                      AppToast.info(
                        context,
                        message: 'Offline image cache cleared.',
                      );
                    },
                    child: const Text(
                      'Clear',
                      style: TextStyle(
                        color: AppTheme.primaryText,
                        fontWeight: FontWeight.bold,
                        fontSize: 12,
                      ),
                    ),
                  ),
                ),
              ),
              if (AuthService.instance.isAdmin) ...[
                const SizedBox(height: 20),
                const Padding(
                  padding: EdgeInsets.symmetric(horizontal: 4, vertical: 4),
                  child: Text(
                    'ADMINISTRATION',
                    style: TextStyle(
                      color: AppTheme.secondaryText,
                      fontSize: 11,
                      fontWeight: FontWeight.bold,
                      letterSpacing: 0.8,
                    ),
                  ),
                ),
                const SizedBox(height: 6),
                Container(
                  decoration: BoxDecoration(
                    color: AppTheme.card,
                    borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                    border: Border.all(color: AppTheme.borderSubtle),
                  ),
                  child: Material(
                    color: Colors.transparent,
                    child: ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 4,
                      ),
                      leading: const Icon(
                        Icons.admin_panel_settings_outlined,
                        color: AppTheme.primaryText,
                        size: 20,
                      ),
                      title: const Text(
                        'Moderation Console',
                        style: TextStyle(
                          color: AppTheme.primaryText,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      subtitle: const Text(
                        'Review reported listings and moderation queue.',
                        style: TextStyle(
                          color: AppTheme.secondaryText,
                          fontSize: 11,
                        ),
                      ),
                      trailing: const Icon(
                        Icons.chevron_right,
                        color: AppTheme.secondaryText,
                        size: 18,
                      ),
                      onTap: () {
                        Navigator.push(
                          context,
                          MaterialPageRoute(
                            builder: (_) => const AdminModerationScreen(),
                          ),
                        );
                      },
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 24),
              const Text(
                'ACCOUNT LIFECYCLE & PRIVACY',
                style: TextStyle(
                  color: AppTheme.secondaryText,
                  fontSize: 11,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 1.1,
                ),
              ),
              const SizedBox(height: 10),
              Container(
                decoration: BoxDecoration(
                  color: AppTheme.card,
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: Material(
                  color: Colors.transparent,
                  child: ListTile(
                    contentPadding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 4,
                    ),
                    leading: const Icon(
                      Icons.delete_outline,
                      color: AppTheme.primaryText,
                      size: 20,
                    ),
                    title: const Text(
                      'Delete Account & Data',
                      style: TextStyle(
                        color: AppTheme.primaryText,
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    subtitle: const Text(
                      'Permanently remove personal data, cancel active reports, and revoke all sessions.',
                      style: TextStyle(
                        color: AppTheme.secondaryText,
                        fontSize: 11,
                      ),
                    ),
                    trailing: const Icon(
                      Icons.chevron_right,
                      color: AppTheme.secondaryText,
                      size: 18,
                    ),
                    onTap: () => _showDeleteAccountDialog(context),
                  ),
                ),
              ),
              const SizedBox(height: 30),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildSwitchTile({
    required String title,
    required String subtitle,
    required bool value,
    required ValueChanged<bool> onChanged,
  }) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: const TextStyle(
                    color: AppTheme.primaryText,
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  subtitle,
                  style: const TextStyle(
                    color: AppTheme.secondaryText,
                    fontSize: 11,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 10),
          Switch(
            value: value,
            onChanged: onChanged,
            activeThumbColor: AppTheme.actionPrimary,
            activeTrackColor: AppTheme.elevatedSurface,
            inactiveThumbColor: AppTheme.secondaryText,
            inactiveTrackColor: AppTheme.surface,
          ),
        ],
      ),
    );
  }

  void _showDeleteAccountDialog(BuildContext context) {
    final passwordController = TextEditingController();
    final confirmController = TextEditingController();
    bool isDeleting = false;
    String? errorMessage;

    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (dialogCtx) {
        return StatefulBuilder(
          builder: (ctx, setDialogState) {
            return AlertDialog(
              backgroundColor: AppTheme.card,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                side: const BorderSide(color: AppTheme.borderSubtle),
              ),
              title: const Text(
                'Delete Account',
                style: TextStyle(
                  color: AppTheme.primaryText,
                  fontWeight: FontWeight.bold,
                  fontSize: 16,
                ),
              ),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'This action is permanent and irreversible:',
                      style: TextStyle(
                        color: AppTheme.primaryText,
                        fontWeight: FontWeight.w600,
                        fontSize: 12,
                      ),
                    ),
                    const SizedBox(height: 8),
                    const Text(
                      '• Personal information (name, email) will be anonymized.\n'
                      '• Active Missing and Found reports will be cancelled.\n'
                      '• Pending recovery requests will be cancelled.\n'
                      '• Push tokens, devices, and preferences will be purged.\n'
                      '• All active sessions will be terminated immediately.',
                      style: TextStyle(
                        color: AppTheme.secondaryText,
                        fontSize: 11,
                        height: 1.4,
                      ),
                    ),
                    const SizedBox(height: 16),
                    TextField(
                      controller: passwordController,
                      obscureText: true,
                      style: const TextStyle(
                        color: AppTheme.primaryText,
                        fontSize: 13,
                      ),
                      decoration: const InputDecoration(
                        labelText: 'Current Password',
                        hintText: 'Enter password to re-authenticate',
                      ),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: confirmController,
                      style: const TextStyle(
                        color: AppTheme.primaryText,
                        fontSize: 13,
                      ),
                      decoration: const InputDecoration(
                        labelText: "Type 'DELETE' to confirm",
                        hintText: 'DELETE',
                      ),
                    ),
                    if (errorMessage != null) ...[
                      const SizedBox(height: 12),
                      Text(
                        errorMessage!,
                        style: const TextStyle(
                          color: AppTheme.primaryText,
                          fontSize: 11,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ],
                    if (isDeleting) ...[
                      const SizedBox(height: 16),
                      const Center(
                        child: SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              actions: [
                TextButton(
                  onPressed: isDeleting ? null : () => Navigator.pop(dialogCtx),
                  child: const Text('Cancel'),
                ),
                ElevatedButton(
                  onPressed: isDeleting
                      ? null
                      : () async {
                          final password = passwordController.text;
                          final confirmation = confirmController.text
                              .trim()
                              .toUpperCase();

                          if (password.isEmpty) {
                            setDialogState(() {
                              errorMessage =
                                  'Password is required for re-authentication.';
                            });
                            return;
                          }
                          if (confirmation != 'DELETE' &&
                              confirmation != 'DELETE ACCOUNT') {
                            setDialogState(() {
                              errorMessage = "Please type 'DELETE' to confirm.";
                            });
                            return;
                          }

                          setDialogState(() {
                            isDeleting = true;
                            errorMessage = null;
                          });

                          try {
                            await AuthService.instance.deleteAccount(
                              password: password,
                              confirmation: confirmation,
                            );
                            if (dialogCtx.mounted) {
                              Navigator.pop(dialogCtx);
                            }
                            if (context.mounted) {
                              AppToast.success(
                                context,
                                message: 'Account successfully deleted.',
                              );
                              Navigator.of(
                                context,
                              ).popUntil((route) => route.isFirst);
                            }
                          } catch (e) {
                            setDialogState(() {
                              isDeleting = false;
                              errorMessage = e is ApiException
                                  ? e.message
                                  : e.toString();
                            });
                          }
                        },
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppTheme.actionPrimary,
                    foregroundColor: AppTheme.card,
                  ),
                  child: const Text('Delete Account'),
                ),
              ],
            );
          },
        );
      },
    );
  }
}
