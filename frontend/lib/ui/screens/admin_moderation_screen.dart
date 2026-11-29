import 'package:flutter/material.dart';
import '../../services/moderation_service.dart';
import '../../theme.dart';
import '../widgets/app_toast.dart';

class AdminModerationScreen extends StatefulWidget {
  const AdminModerationScreen({super.key});

  @override
  State<AdminModerationScreen> createState() => _AdminModerationScreenState();
}

class _AdminModerationScreenState extends State<AdminModerationScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  final ModerationService _service = ModerationService.instance;

  final List<String> _statuses = const [
    'OPEN',
    'UNDER_REVIEW',
    'ACTION_TAKEN',
    'DISMISSED',
  ];

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: _statuses.length, vsync: this);
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        backgroundColor: AppTheme.card,
        elevation: 0,
        title: const Text(
          'Moderation Console',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontWeight: FontWeight.w600,
            fontSize: 16,
          ),
        ),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back, color: AppTheme.primaryText),
          onPressed: () => Navigator.of(context).pop(),
        ),
        bottom: TabBar(
          controller: _tabController,
          indicatorColor: AppTheme.primaryText,
          labelColor: AppTheme.primaryText,
          unselectedLabelColor: AppTheme.secondaryText,
          labelStyle: const TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.bold,
          ),
          tabs: const [
            Tab(text: 'Open'),
            Tab(text: 'Under Review'),
            Tab(text: 'Action Taken'),
            Tab(text: 'Dismissed'),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tabController,
        children: _statuses
            .map((status) => _CaseListView(status: status, service: _service))
            .toList(),
      ),
    );
  }
}

class _CaseListView extends StatefulWidget {
  final String status;
  final ModerationService service;

  const _CaseListView({required this.status, required this.service});

  @override
  State<_CaseListView> createState() => _CaseListViewState();
}

class _CaseListViewState extends State<_CaseListView> {
  bool _isLoading = false;
  String? _errorMessage;
  List<dynamic> _cases = [];

  @override
  void initState() {
    super.initState();
    _fetchCases();
  }

  Future<void> _fetchCases() async {
    setState(() {
      _isLoading = true;
      _errorMessage = null;
    });

    try {
      final res = await widget.service.getCases(status: widget.status);
      if (!mounted) return;
      setState(() {
        _cases = res['items'] as List<dynamic>? ?? [];
        _isLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMessage = e.toString();
        _isLoading = false;
      });
    }
  }

  void _openCaseDetails(Map<String, dynamic> caseData) {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => AdminCaseDetailScreen(
          caseData: caseData,
          onActionTaken: _fetchCases,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (_isLoading) {
      return const Center(
        child: CircularProgressIndicator(color: AppTheme.primaryText),
      );
    }

    if (_errorMessage != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(
                Icons.error_outline,
                color: AppTheme.secondaryText,
                size: 36,
              ),
              const SizedBox(height: 12),
              Text(
                _errorMessage!,
                textAlign: TextAlign.center,
                style: const TextStyle(
                  color: AppTheme.secondaryText,
                  fontSize: 13,
                ),
              ),
              const SizedBox(height: 16),
              OutlinedButton(
                onPressed: _fetchCases,
                child: const Text('Retry'),
              ),
            ],
          ),
        ),
      );
    }

    if (_cases.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(
              Icons.inbox_outlined,
              color: AppTheme.borderMuted,
              size: 40,
            ),
            const SizedBox(height: 12),
            Text(
              'No ${widget.status.toLowerCase().replaceAll('_', ' ')} cases',
              style: const TextStyle(
                color: AppTheme.secondaryText,
                fontSize: 13,
              ),
            ),
          ],
        ),
      );
    }

    return RefreshIndicator(
      onRefresh: _fetchCases,
      color: AppTheme.primaryText,
      child: ListView.separated(
        padding: const EdgeInsets.all(16),
        itemCount: _cases.length,
        separatorBuilder: (context, index) => const SizedBox(height: 12),
        itemBuilder: (context, idx) {
          final item = _cases[idx] as Map<String, dynamic>;
          final category = item['category'] as String;
          final subjectType = item['subject_type'] as String;
          final reporterCount = item['reporter_count'] as int? ?? 1;
          final createdAt = item['created_at'] != null
              ? item['created_at'].toString().split('T').first
              : '';

          return InkWell(
            onTap: () => _openCaseDetails(item),
            borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
            child: Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: AppTheme.card,
                borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                border: Border.all(color: AppTheme.borderSubtle),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: AppTheme.surface,
                          borderRadius: BorderRadius.circular(
                            AppTheme.smallRadius,
                          ),
                          border: Border.all(color: AppTheme.borderSubtle),
                        ),
                        child: Text(
                          '$subjectType • $category',
                          style: const TextStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.bold,
                            color: AppTheme.primaryText,
                          ),
                        ),
                      ),
                      const Spacer(),
                      Text(
                        createdAt,
                        style: const TextStyle(
                          fontSize: 11,
                          color: AppTheme.secondaryText,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Text(
                    'Subject ID: ${item['subject_id']}',
                    style: const TextStyle(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: AppTheme.primaryText,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Row(
                    children: [
                      const Icon(
                        Icons.people_alt_outlined,
                        size: 14,
                        color: AppTheme.secondaryText,
                      ),
                      const SizedBox(width: 4),
                      Text(
                        '$reporterCount complaint(s)',
                        style: const TextStyle(
                          fontSize: 12,
                          color: AppTheme.secondaryText,
                        ),
                      ),
                      if (item['action_taken'] != null) ...[
                        const SizedBox(width: 12),
                        const Icon(
                          Icons.gavel_outlined,
                          size: 14,
                          color: AppTheme.secondaryText,
                        ),
                        const SizedBox(width: 4),
                        Text(
                          item['action_taken'].toString(),
                          style: const TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: AppTheme.primaryText,
                          ),
                        ),
                      ],
                    ],
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

class AdminCaseDetailScreen extends StatefulWidget {
  final Map<String, dynamic> caseData;
  final VoidCallback onActionTaken;

  const AdminCaseDetailScreen({
    super.key,
    required this.caseData,
    required this.onActionTaken,
  });

  @override
  State<AdminCaseDetailScreen> createState() => _AdminCaseDetailScreenState();
}

class _AdminCaseDetailScreenState extends State<AdminCaseDetailScreen> {
  final ModerationService _service = ModerationService.instance;
  late Map<String, dynamic> _currentCase;
  bool _isLoading = false;

  @override
  void initState() {
    super.initState();
    _currentCase = widget.caseData;
    _refreshDetails();
  }

  Future<void> _refreshDetails() async {
    try {
      final res = await _service.getCaseDetails(_currentCase['id'] as String);
      if (mounted) {
        setState(() => _currentCase = res);
      }
    } catch (_) {}
  }

  Future<void> _handleAddNote() async {
    final controller = TextEditingController();
    final note = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppTheme.card,
        title: const Text(
          'Add Internal Note',
          style: TextStyle(color: AppTheme.primaryText, fontSize: 15),
        ),
        content: TextField(
          controller: controller,
          maxLines: 4,
          style: const TextStyle(color: AppTheme.primaryText, fontSize: 13),
          decoration: const InputDecoration(
            hintText: 'Enter internal notes (visible only to admins)...',
            hintStyle: TextStyle(color: AppTheme.borderMuted, fontSize: 13),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, controller.text.trim()),
            style: ElevatedButton.styleFrom(
              backgroundColor: AppTheme.actionPrimary,
              foregroundColor: AppTheme.card,
            ),
            child: const Text('Save Note'),
          ),
        ],
      ),
    );

    if (note != null && note.isNotEmpty) {
      setState(() => _isLoading = true);
      try {
        final updated = await _service.addCaseNote(
          _currentCase['id'] as String,
          note,
        );
        if (!mounted) return;
        setState(() => _currentCase = updated);
        widget.onActionTaken();
        AppToast.success(context, message: 'Internal note saved.');
      } catch (e) {
        if (!mounted) return;
        AppToast.error(context, message: 'Failed to add note: $e');
      } finally {
        if (mounted) setState(() => _isLoading = false);
      }
    }
  }

  Future<void> _promptAction(String action, String title) async {
    final reasonController = TextEditingController();
    final noteController = TextEditingController();
    int suspensionDays = 7;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          backgroundColor: AppTheme.card,
          title: Text(
            title,
            style: const TextStyle(color: AppTheme.primaryText, fontSize: 15),
          ),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                TextField(
                  controller: reasonController,
                  maxLines: 2,
                  style: const TextStyle(
                    color: AppTheme.primaryText,
                    fontSize: 13,
                  ),
                  decoration: const InputDecoration(
                    labelText: 'Action Reason (Required)',
                    hintText: 'Explanation for audit log...',
                  ),
                ),
                if (action == 'SUSPEND_USER') ...[
                  const SizedBox(height: 12),
                  const Text(
                    'Suspension Duration:',
                    style: TextStyle(
                      color: AppTheme.secondaryText,
                      fontSize: 12,
                    ),
                  ),
                  DropdownButton<int>(
                    value: suspensionDays,
                    dropdownColor: AppTheme.card,
                    style: const TextStyle(
                      color: AppTheme.primaryText,
                      fontSize: 13,
                    ),
                    items: const [
                      DropdownMenuItem(value: 1, child: Text('1 Day')),
                      DropdownMenuItem(value: 3, child: Text('3 Days')),
                      DropdownMenuItem(value: 7, child: Text('7 Days')),
                      DropdownMenuItem(value: 30, child: Text('30 Days')),
                    ],
                    onChanged: (v) {
                      if (v != null) setDialogState(() => suspensionDays = v);
                    },
                  ),
                ],
                const SizedBox(height: 12),
                TextField(
                  controller: noteController,
                  maxLines: 2,
                  style: const TextStyle(
                    color: AppTheme.primaryText,
                    fontSize: 13,
                  ),
                  decoration: const InputDecoration(
                    labelText: 'Optional Internal Notes',
                    hintText: 'Additional case notes...',
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () {
                if (reasonController.text.trim().length >= 3) {
                  Navigator.pop(ctx, true);
                } else {
                  AppToast.error(
                    ctx,
                    message: 'Reason must be at least 3 characters.',
                  );
                }
              },
              style: ElevatedButton.styleFrom(
                backgroundColor: AppTheme.actionPrimary,
                foregroundColor: AppTheme.card,
              ),
              child: const Text('Confirm Action'),
            ),
          ],
        ),
      ),
    );

    if (confirmed == true) {
      setState(() => _isLoading = true);
      try {
        final updated = await _service.executeCaseAction(
          _currentCase['id'] as String,
          action: action,
          reason: reasonController.text.trim(),
          internalNotes: noteController.text.trim().isNotEmpty
              ? noteController.text.trim()
              : null,
          suspensionDays: action == 'SUSPEND_USER' ? suspensionDays : null,
        );
        if (!mounted) return;
        setState(() => _currentCase = updated);
        widget.onActionTaken();
        AppToast.success(context, message: 'Action executed successfully.');
      } catch (e) {
        if (!mounted) return;
        AppToast.error(context, message: 'Failed to execute action: $e');
      } finally {
        if (mounted) setState(() => _isLoading = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final complaints = _currentCase['complaints'] as List<dynamic>? ?? [];
    final internalNotes = _currentCase['internal_notes'] as String?;
    final resolutionReason = _currentCase['resolution_reason'] as String?;
    final status = _currentCase['status'] as String? ?? 'OPEN';
    final actionTaken = _currentCase['action_taken'] as String?;

    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        backgroundColor: AppTheme.card,
        elevation: 0,
        title: const Text(
          'Case Details',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontSize: 16,
            fontWeight: FontWeight.w600,
          ),
        ),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back, color: AppTheme.primaryText),
          onPressed: () => Navigator.of(context).pop(),
        ),
      ),
      body: _isLoading
          ? const Center(
              child: CircularProgressIndicator(color: AppTheme.primaryText),
            )
          : SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  // Status Header
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: AppTheme.card,
                      borderRadius: BorderRadius.circular(
                        AppTheme.defaultRadius,
                      ),
                      border: Border.all(color: AppTheme.borderSubtle),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Text(
                              'CASE STATUS: $status',
                              style: const TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.bold,
                                color: AppTheme.primaryText,
                              ),
                            ),
                            const Spacer(),
                            if (actionTaken != null)
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 8,
                                  vertical: 2,
                                ),
                                decoration: BoxDecoration(
                                  color: AppTheme.surface,
                                  borderRadius: BorderRadius.circular(4),
                                  border: Border.all(
                                    color: AppTheme.borderSubtle,
                                  ),
                                ),
                                child: Text(
                                  actionTaken,
                                  style: const TextStyle(
                                    fontSize: 10,
                                    fontWeight: FontWeight.bold,
                                    color: AppTheme.primaryText,
                                  ),
                                ),
                              ),
                          ],
                        ),
                        if (resolutionReason != null) ...[
                          const SizedBox(height: 8),
                          Text(
                            'Resolution: $resolutionReason',
                            style: const TextStyle(
                              fontSize: 12,
                              color: AppTheme.secondaryText,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  const SizedBox(height: 16),

                  // Complaints List
                  const Text(
                    'COMPLAINTS RECEIVED',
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
                      color: AppTheme.card,
                      borderRadius: BorderRadius.circular(
                        AppTheme.defaultRadius,
                      ),
                      border: Border.all(color: AppTheme.borderSubtle),
                    ),
                    child: complaints.isEmpty
                        ? const Padding(
                            padding: EdgeInsets.all(14),
                            child: Text(
                              'No complaint records.',
                              style: TextStyle(
                                color: AppTheme.secondaryText,
                                fontSize: 12,
                              ),
                            ),
                          )
                        : ListView.separated(
                            shrinkWrap: true,
                            physics: const NeverScrollableScrollPhysics(),
                            itemCount: complaints.length,
                            separatorBuilder: (context, index) => const Divider(
                              color: AppTheme.borderSubtle,
                              height: 1,
                            ),
                            itemBuilder: (ctx, i) {
                              final c = complaints[i] as Map<String, dynamic>;
                              return ListTile(
                                dense: true,
                                title: Text(
                                  c['category'] ?? 'UNKNOWN',
                                  style: const TextStyle(
                                    fontSize: 12,
                                    fontWeight: FontWeight.bold,
                                    color: AppTheme.primaryText,
                                  ),
                                ),
                                subtitle: Text(
                                  c['reason'] ?? 'No explanation provided.',
                                  style: const TextStyle(
                                    fontSize: 12,
                                    color: AppTheme.secondaryText,
                                  ),
                                ),
                              );
                            },
                          ),
                  ),
                  const SizedBox(height: 16),

                  // Internal Notes
                  Row(
                    children: [
                      const Text(
                        'INTERNAL NOTES',
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.bold,
                          color: AppTheme.secondaryText,
                          letterSpacing: 0.8,
                        ),
                      ),
                      const Spacer(),
                      TextButton.icon(
                        icon: const Icon(Icons.add, size: 14),
                        label: const Text(
                          'Add Note',
                          style: TextStyle(fontSize: 11),
                        ),
                        onPressed: _handleAddNote,
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: AppTheme.card,
                      borderRadius: BorderRadius.circular(
                        AppTheme.defaultRadius,
                      ),
                      border: Border.all(color: AppTheme.borderSubtle),
                    ),
                    child: Text(
                      internalNotes?.isNotEmpty == true
                          ? internalNotes!
                          : 'No internal notes recorded.',
                      style: const TextStyle(
                        fontSize: 12,
                        color: AppTheme.secondaryText,
                        height: 1.4,
                      ),
                    ),
                  ),
                  const SizedBox(height: 24),

                  // Action Buttons
                  const Text(
                    'MODERATION ACTIONS',
                    style: TextStyle(
                      fontSize: 11,
                      fontWeight: FontWeight.bold,
                      color: AppTheme.secondaryText,
                      letterSpacing: 0.8,
                    ),
                  ),
                  const SizedBox(height: 10),
                  Wrap(
                    spacing: 10,
                    runSpacing: 10,
                    children: [
                      OutlinedButton.icon(
                        icon: const Icon(
                          Icons.visibility_off_outlined,
                          size: 16,
                        ),
                        label: const Text('Hide Listing'),
                        onPressed: () => _promptAction(
                          'HIDE_REPORT',
                          'Hide Listing from Discovery',
                        ),
                      ),
                      OutlinedButton.icon(
                        icon: const Icon(Icons.visibility_outlined, size: 16),
                        label: const Text('Restore Listing'),
                        onPressed: () => _promptAction(
                          'RESTORE_REPORT',
                          'Restore Hidden Listing',
                        ),
                      ),
                      OutlinedButton.icon(
                        icon: const Icon(Icons.block_outlined, size: 16),
                        label: const Text('Suspend Account'),
                        onPressed: () => _promptAction(
                          'SUSPEND_USER',
                          'Temporarily Restrict User Account',
                        ),
                      ),
                      OutlinedButton.icon(
                        icon: const Icon(Icons.check_circle_outline, size: 16),
                        label: const Text('Dismiss Complaint'),
                        onPressed: () => _promptAction(
                          'DISMISS',
                          'Dismiss Unsubstantiated Complaint',
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
    );
  }
}
