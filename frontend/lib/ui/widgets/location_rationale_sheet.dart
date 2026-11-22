import 'package:flutter/material.dart';
import '../../theme.dart';

/// Pre-permission location explanation sheet for Boomerang (Phase 10.6).
///
/// Informs the user why location access is requested and how their privacy
/// is protected before triggering the OS location permission dialog.
///
/// Returns:
/// - `true`: User agreed to enable GPS (proceed to system permission request).
/// - `false`: User declined GPS and chose manual location selection on map.
/// - `null`: User dismissed the sheet without choosing an option.
Future<bool?> showLocationRationaleSheet(BuildContext context) {
  return showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    backgroundColor: AppTheme.card,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(16)),
      side: BorderSide(color: AppTheme.borderSubtle),
    ),
    builder: (ctx) => const LocationRationaleSheet(),
  );
}

class LocationRationaleSheet extends StatelessWidget {
  const LocationRationaleSheet({super.key});

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // Drag handle
            Center(
              child: Container(
                width: 36,
                height: 4,
                margin: const EdgeInsets.only(bottom: 16),
                decoration: BoxDecoration(
                  color: AppTheme.borderMuted,
                  borderRadius: BorderRadius.circular(2),
                ),
              ),
            ),

            // Header Row with Icon
            Row(
              children: [
                Container(
                  width: 44,
                  height: 44,
                  decoration: BoxDecoration(
                    color: AppTheme.surface,
                    borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                    border: Border.all(color: AppTheme.borderSubtle),
                  ),
                  child: const Icon(
                    Icons.security_outlined,
                    color: AppTheme.primaryText,
                    size: 22,
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: const [
                      Text(
                        'Location Access & Privacy',
                        style: TextStyle(
                          fontFamily: 'Hanken Grotesk',
                          fontSize: 17,
                          fontWeight: FontWeight.bold,
                          color: AppTheme.primaryText,
                          letterSpacing: -0.3,
                        ),
                      ),
                      SizedBox(height: 2),
                      Text(
                        'How Boomerang uses and safeguards your location',
                        style: TextStyle(
                          fontSize: 12,
                          color: AppTheme.secondaryText,
                        ),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  icon: const Icon(Icons.close, size: 20),
                  color: AppTheme.secondaryText,
                  tooltip: 'Close',
                  onPressed: () => Navigator.of(context).pop(null),
                ),
              ],
            ),
            const SizedBox(height: 20),

            // Privacy Guarantees Container
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              decoration: BoxDecoration(
                color: AppTheme.surface,
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                border: Border.all(color: AppTheme.borderSubtle),
              ),
              child: Column(
                children: [
                  _buildRationaleItem(
                    icon: Icons.radar_outlined,
                    title: 'Discover Nearby Reports',
                    description:
                        'Positions your map search anchor to surface missing or found items in your local area.',
                  ),
                  const Divider(color: AppTheme.borderSubtle, height: 16),
                  _buildRationaleItem(
                    icon: Icons.shield_outlined,
                    title: 'Differential Privacy (~1.1 km)',
                    description:
                        'Your exact incident coordinates are never shared publicly. Other users only see coarsened approximate areas.',
                  ),
                  const Divider(color: AppTheme.borderSubtle, height: 16),
                  _buildRationaleItem(
                    icon: Icons.phonelink_ring_outlined,
                    title: 'While-Using-App Only',
                    description:
                        'Location is only accessed when actively needed. Zero background tracking or location logging occurs.',
                  ),
                  const Divider(color: AppTheme.borderSubtle, height: 16),
                  _buildRationaleItem(
                    icon: Icons.touch_app_outlined,
                    title: 'Full Manual Control',
                    description:
                        'You are never forced to use GPS. You can always select locations manually by tapping on the map.',
                  ),
                ],
              ),
            ),
            const SizedBox(height: 24),

            // Action Buttons
            ElevatedButton(
              onPressed: () => Navigator.of(context).pop(true),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppTheme.actionPrimary,
                foregroundColor: AppTheme.card,
                padding: const EdgeInsets.symmetric(vertical: 14),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                ),
                elevation: 0,
              ),
              child: const Text(
                'Enable GPS Location',
                style: TextStyle(
                  fontFamily: 'Hanken Grotesk',
                  fontSize: 14,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ),
            const SizedBox(height: 10),
            OutlinedButton(
              onPressed: () => Navigator.of(context).pop(false),
              style: OutlinedButton.styleFrom(
                foregroundColor: AppTheme.primaryText,
                side: const BorderSide(color: AppTheme.borderMuted),
                padding: const EdgeInsets.symmetric(vertical: 14),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                ),
              ),
              child: const Text(
                'Select Manually on Map',
                style: TextStyle(
                  fontFamily: 'Hanken Grotesk',
                  fontSize: 14,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildRationaleItem({
    required IconData icon,
    required String title,
    required String description,
  }) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 18, color: AppTheme.secondaryText),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                title,
                style: const TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                  color: AppTheme.primaryText,
                ),
              ),
              const SizedBox(height: 2),
              Text(
                description,
                style: const TextStyle(
                  fontSize: 11,
                  color: AppTheme.secondaryText,
                  height: 1.35,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
