import 'package:flutter/material.dart';
import '../../theme.dart';
import '../../services/moderation_service.dart';
import 'app_toast.dart';

Future<bool?> showReportListingSheet({
  required BuildContext context,
  required String reportId,
  required String reportTitle,
}) {
  return showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    backgroundColor: AppTheme.card,
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(16)),
      side: BorderSide(color: AppTheme.borderSubtle),
    ),
    builder: (ctx) =>
        ReportListingSheet(reportId: reportId, reportTitle: reportTitle),
  );
}

class ReportListingSheet extends StatefulWidget {
  final String reportId;
  final String reportTitle;

  const ReportListingSheet({
    super.key,
    required this.reportId,
    required this.reportTitle,
  });

  @override
  State<ReportListingSheet> createState() => _ReportListingSheetState();
}

class _ReportListingSheetState extends State<ReportListingSheet> {
  final _reasonController = TextEditingController();
  String _selectedCategory = 'SPAM';
  bool _isSubmitting = false;

  final Map<String, String> _categories = const {
    'SPAM': 'Spam or Misleading',
    'FRAUD': 'Suspicious or Fraudulent',
    'DUPLICATE': 'Duplicate Listing',
    'HARASSMENT': 'Harassment / Inappropriate',
    'POLICY_VIOLATION': 'Other Policy Violation',
  };

  @override
  void dispose() {
    _reasonController.dispose();
    super.dispose();
  }

  Future<void> _handleSubmit() async {
    setState(() => _isSubmitting = true);
    try {
      await ModerationService.instance.submitComplaint(
        subjectType: 'REPORT',
        subjectId: widget.reportId,
        category: _selectedCategory,
        reason: _reasonController.text.trim(),
      );

      if (!mounted) return;
      Navigator.of(context).pop(true);
      AppToast.success(
        context,
        message: 'Thank you. Your report has been submitted for review.',
        duration: const Duration(seconds: 3),
      );
    } catch (e) {
      if (!mounted) return;
      final errorMsg = e.toString();
      if (errorMsg.contains('already submitted')) {
        AppToast.info(
          context,
          message: 'You have already submitted a complaint for this listing.',
          duration: const Duration(seconds: 3),
        );
      } else if (errorMsg.contains('own listing')) {
        AppToast.error(
          context,
          message: 'You cannot report your own listing.',
          duration: const Duration(seconds: 3),
        );
      } else {
        AppToast.error(
          context,
          message: 'Unable to submit report. Please try again later.',
          duration: const Duration(seconds: 3),
        );
      }
    } finally {
      if (mounted) {
        setState(() => _isSubmitting = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final bottomInset = MediaQuery.of(context).viewInsets.bottom;

    return SingleChildScrollView(
      padding: EdgeInsets.fromLTRB(20, 16, 20, 24 + bottomInset),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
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
          Row(
            children: [
              Container(
                width: 40,
                height: 40,
                decoration: BoxDecoration(
                  color: AppTheme.surface,
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: const Icon(
                  Icons.flag_outlined,
                  color: AppTheme.primaryText,
                  size: 20,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Report Listing',
                      style: TextStyle(
                        fontSize: 16,
                        fontWeight: FontWeight.bold,
                        color: AppTheme.primaryText,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      widget.reportTitle,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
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
                onPressed: () => Navigator.of(context).pop(),
              ),
            ],
          ),
          const SizedBox(height: 18),
          const Text(
            'SELECT A REASON',
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.bold,
              color: AppTheme.secondaryText,
              letterSpacing: 0.8,
            ),
          ),
          const SizedBox(height: 8),
          Container(
            decoration: BoxDecoration(
              color: AppTheme.surface,
              borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
              border: Border.all(color: AppTheme.borderSubtle),
            ),
            child: Column(
              children: _categories.entries.map((entry) {
                final isSelected = _selectedCategory == entry.key;
                return InkWell(
                  onTap: () => setState(() => _selectedCategory = entry.key),
                  borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 14,
                      vertical: 10,
                    ),
                    child: Row(
                      children: [
                        Icon(
                          isSelected
                              ? Icons.radio_button_checked
                              : Icons.radio_button_off,
                          color: isSelected
                              ? AppTheme.primaryText
                              : AppTheme.secondaryText,
                          size: 18,
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Text(
                            entry.value,
                            style: TextStyle(
                              fontSize: 13,
                              color: isSelected
                                  ? AppTheme.primaryText
                                  : AppTheme.secondaryText,
                              fontWeight: isSelected
                                  ? FontWeight.w600
                                  : FontWeight.normal,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                );
              }).toList(),
            ),
          ),
          const SizedBox(height: 16),
          const Text(
            'ADDITIONAL DETAILS (OPTIONAL)',
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.bold,
              color: AppTheme.secondaryText,
              letterSpacing: 0.8,
            ),
          ),
          const SizedBox(height: 8),
          TextField(
            controller: _reasonController,
            maxLines: 3,
            maxLength: 500,
            style: const TextStyle(fontSize: 13, color: AppTheme.primaryText),
            decoration: InputDecoration(
              hintText: 'Describe the issue or policy violation...',
              hintStyle: const TextStyle(
                color: AppTheme.borderMuted,
                fontSize: 13,
              ),
              filled: true,
              fillColor: AppTheme.surface,
              counterStyle: const TextStyle(
                color: AppTheme.secondaryText,
                fontSize: 10,
              ),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                borderSide: const BorderSide(color: AppTheme.borderSubtle),
              ),
              enabledBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                borderSide: const BorderSide(color: AppTheme.borderSubtle),
              ),
              focusedBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                borderSide: const BorderSide(color: AppTheme.primaryText),
              ),
            ),
          ),
          const SizedBox(height: 14),
          ElevatedButton(
            onPressed: _isSubmitting ? null : _handleSubmit,
            style: ElevatedButton.styleFrom(
              backgroundColor: AppTheme.actionPrimary,
              foregroundColor: AppTheme.card,
              padding: const EdgeInsets.symmetric(vertical: 14),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
              ),
              elevation: 0,
            ),
            child: _isSubmitting
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(
                      strokeWidth: 2,
                      color: AppTheme.card,
                    ),
                  )
                : const Text(
                    'Submit Report',
                    style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold),
                  ),
          ),
          const SizedBox(height: 10),
          OutlinedButton(
            onPressed: () => Navigator.of(context).pop(),
            style: OutlinedButton.styleFrom(
              foregroundColor: AppTheme.secondaryText,
              side: const BorderSide(color: AppTheme.borderMuted),
              padding: const EdgeInsets.symmetric(vertical: 14),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
              ),
            ),
            child: const Text(
              'Cancel',
              style: TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }
}
