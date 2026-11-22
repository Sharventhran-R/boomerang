import 'package:flutter/material.dart';
import '../../services/recovery_repository.dart';
import '../../theme.dart';
import '../widgets/app_toast.dart';

class RecoveryRequestsScreen extends StatefulWidget {
  final String? initialTab;
  final String? targetRequestId;

  const RecoveryRequestsScreen({
    super.key,
    this.initialTab,
    this.targetRequestId,
  });

  @override
  State<RecoveryRequestsScreen> createState() => _RecoveryRequestsScreenState();
}

class _RecoveryRequestsScreenState extends State<RecoveryRequestsScreen> {
  late String _selectedTab;
  final Map<String, String> _requestStatuses = {};
  bool _hasCheckedTarget = false;

  @override
  void initState() {
    super.initState();
    _selectedTab = (widget.initialTab == 'sent') ? 'sent' : 'received';
    RecoveryRepository.instance.addListener(_onRepoChanged);
    RecoveryRepository.instance.loadRequests();

    if (widget.targetRequestId != null && widget.targetRequestId!.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        _checkTargetRequestAvailability();
      });
    }
  }

  @override
  void dispose() {
    RecoveryRepository.instance.removeListener(_onRepoChanged);
    super.dispose();
  }

  void _onRepoChanged() {
    if (mounted) {
      setState(() {});
      if (widget.targetRequestId != null && !_hasCheckedTarget) {
        _checkTargetRequestAvailability();
      }
    }
  }

  bool _isRequestTargeted(String requestId) {
    final target = widget.targetRequestId?.trim();
    if (target == null || target.isEmpty) return false;
    final normalizedReqId = requestId.trim().toLowerCase();
    final normalizedTarget = target.toLowerCase();
    return normalizedReqId == normalizedTarget ||
        normalizedReqId.endsWith(normalizedTarget) ||
        normalizedTarget.endsWith(normalizedReqId);
  }

  void _checkTargetRequestAvailability() {
    if (!mounted || widget.targetRequestId == null || _hasCheckedTarget) return;
    final received = RecoveryRepository.instance.receivedRequests;
    final sent = RecoveryRepository.instance.sentRequests;

    final inReceived = received.any((r) => _isRequestTargeted(r.id));
    final inSent = sent.any((r) => _isRequestTargeted(r.id));

    if (inReceived && _selectedTab != 'received') {
      setState(() => _selectedTab = 'received');
      _hasCheckedTarget = true;
    } else if (inSent && _selectedTab != 'sent') {
      setState(() => _selectedTab = 'sent');
      _hasCheckedTarget = true;
    } else if (inReceived || inSent) {
      _hasCheckedTarget = true;
    } else if (!RecoveryRepository.instance.isLoading) {
      _hasCheckedTarget = true;
      AppToast.info(
        context,
        message:
            'The requested recovery handover is no longer active or accessible.',
      );
    }
  }

  void _handleAccept(String id, String senderName, String contact) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppTheme.card,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
          side: const BorderSide(color: AppTheme.borderSubtle),
        ),
        title: const Text(
          'Accept Handover Request',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontWeight: FontWeight.bold,
          ),
        ),
        content: Text(
          'Accepting will reveal verified contact details for $senderName to coordinate an in-person public handover.',
          style: const TextStyle(color: AppTheme.secondaryText, height: 1.4),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text(
              'Cancel',
              style: TextStyle(color: AppTheme.secondaryText),
            ),
          ),
          ElevatedButton(
            onPressed: () async {
              Navigator.pop(ctx);
              setState(() {
                _requestStatuses[id] = 'accepted';
              });
              try {
                await RecoveryRepository.instance.updateRequestStatus(
                  requestId: id,
                  status: 'ACCEPTED',
                );
              } catch (_) {}
              if (!mounted) return;
              AppToast.success(
                context,
                message: 'Handover accepted for $id. Direct contact: $contact',
              );
            },
            style: ElevatedButton.styleFrom(
              backgroundColor: AppTheme.actionPrimary,
              foregroundColor: AppTheme.onActionPrimary,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTheme.smallRadius),
              ),
            ),
            child: const Text('Reveal Contact & Accept'),
          ),
        ],
      ),
    );
  }

  void _handleDecline(String id, String senderName) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppTheme.card,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
          side: const BorderSide(color: AppTheme.borderSubtle),
        ),
        title: const Text(
          'Decline Request',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontWeight: FontWeight.bold,
          ),
        ),
        content: Text(
          'Are you sure you want to decline this request from $senderName? The requester will be notified that the match was declined.',
          style: const TextStyle(color: AppTheme.secondaryText, height: 1.4),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text(
              'Cancel',
              style: TextStyle(color: AppTheme.secondaryText),
            ),
          ),
          ElevatedButton(
            onPressed: () async {
              Navigator.pop(ctx);
              setState(() {
                _requestStatuses[id] = 'declined';
              });
              try {
                await RecoveryRepository.instance.updateRequestStatus(
                  requestId: id,
                  status: 'REJECTED',
                );
              } catch (_) {}
              if (!mounted) return;
              AppToast.info(context, message: 'Request $id declined.');
            },
            style: ElevatedButton.styleFrom(
              backgroundColor: AppTheme.elevatedSurface,
              foregroundColor: AppTheme.primaryText,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTheme.smallRadius),
              ),
            ),
            child: const Text('Decline Request'),
          ),
        ],
      ),
    );
  }

  void _handleConfirmHandover(String id) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppTheme.card,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
          side: const BorderSide(color: AppTheme.borderSubtle),
        ),
        title: const Text(
          'Confirm Physical Handover',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontWeight: FontWeight.bold,
          ),
        ),
        content: const Text(
          'Have you physically exchanged the item? Both participants must independently confirm before the recovery is completed.',
          style: TextStyle(color: AppTheme.secondaryText, height: 1.4),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text(
              'Cancel',
              style: TextStyle(color: AppTheme.secondaryText),
            ),
          ),
          ElevatedButton(
            onPressed: () async {
              Navigator.pop(ctx);
              try {
                final updated = await RecoveryRepository.instance
                    .confirmHandover(requestId: id);
                if (!mounted) return;
                if (updated.status == 'completed') {
                  setState(() => _requestStatuses[id] = 'completed');
                  AppToast.success(
                    context,
                    message: 'Mutual confirmation complete! Report resolved.',
                  );
                } else {
                  setState(() => _requestStatuses[id] = 'accepted');
                  AppToast.info(
                    context,
                    message:
                        'Your confirmation recorded. Waiting for counterparty.',
                  );
                }
              } catch (_) {
                if (!mounted) return;
                AppToast.error(context, message: 'Failed to confirm handover.');
              }
            },
            style: ElevatedButton.styleFrom(
              backgroundColor: AppTheme.actionPrimary,
              foregroundColor: AppTheme.onActionPrimary,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTheme.smallRadius),
              ),
            ),
            child: const Text('Confirm Handover'),
          ),
        ],
      ),
    );
  }

  void _handleCancelHandover(String id) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppTheme.card,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
          side: const BorderSide(color: AppTheme.borderSubtle),
        ),
        title: const Text(
          'Cancel Handover',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontWeight: FontWeight.bold,
          ),
        ),
        content: const Text(
          'Are you sure you want to cancel this accepted handover? The report will remain active for other matches.',
          style: TextStyle(color: AppTheme.secondaryText, height: 1.4),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text(
              'Back',
              style: TextStyle(color: AppTheme.secondaryText),
            ),
          ),
          ElevatedButton(
            onPressed: () async {
              Navigator.pop(ctx);
              try {
                await RecoveryRepository.instance.updateRequestStatus(
                  requestId: id,
                  status: 'CANCELLED',
                );
                setState(() => _requestStatuses[id] = 'cancelled');
                if (!mounted) return;
                AppToast.info(context, message: 'Recovery request cancelled.');
              } catch (_) {
                if (!mounted) return;
                AppToast.error(context, message: 'Failed to cancel handover.');
              }
            },
            style: ElevatedButton.styleFrom(
              backgroundColor: AppTheme.elevatedSurface,
              foregroundColor: AppTheme.primaryText,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppTheme.smallRadius),
              ),
            ),
            child: const Text('Cancel Handover'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final receivedList = RecoveryRepository.instance.receivedRequests;
    final sentList = RecoveryRepository.instance.sentRequests;

    return Scaffold(
      backgroundColor: AppTheme.background,
      appBar: AppBar(
        backgroundColor: AppTheme.card,
        elevation: 0,
        title: const Text(
          'Recovery Requests',
          style: TextStyle(
            color: AppTheme.primaryText,
            fontWeight: FontWeight.w600,
            fontSize: 16,
          ),
        ),
        leading: Tooltip(
          message: 'Back',
          child: IconButton(
            icon: const Icon(Icons.arrow_back, color: AppTheme.primaryText),
            tooltip: 'Back',
            onPressed: () => Navigator.of(context).pop(),
          ),
        ),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Header Block
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Flexible(
                              child: Text(
                                'Recovery Requests',
                                style: Theme.of(context)
                                    .textTheme
                                    .headlineMedium
                                    ?.copyWith(
                                      fontFamily: 'Hanken Grotesk',
                                      fontWeight: FontWeight.bold,
                                      letterSpacing: -0.5,
                                      color: AppTheme.primaryText,
                                    ),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            const SizedBox(width: 8),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 7,
                                vertical: 3,
                              ),
                              decoration: BoxDecoration(
                                color: AppTheme.elevatedSurface,
                                borderRadius: BorderRadius.circular(
                                  AppTheme.smallRadius,
                                ),
                                border: Border.all(
                                  color: AppTheme.borderSubtle,
                                ),
                              ),
                              child: Text(
                                '${receivedList.where((r) => r.status == 'pending').length} ACTIVE',
                                style: const TextStyle(
                                  fontSize: 10,
                                  fontWeight: FontWeight.bold,
                                  letterSpacing: 0.8,
                                  color: AppTheme.primaryText,
                                ),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 2),
                        const Text(
                          'Handover coordination & verified direct contacts',
                          style: TextStyle(
                            color: AppTheme.secondaryText,
                            fontSize: 12,
                          ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 10),
                  Container(
                    width: 32,
                    height: 32,
                    decoration: BoxDecoration(
                      color: AppTheme.card,
                      borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                      border: Border.all(color: AppTheme.borderSubtle),
                    ),
                    child: const Icon(
                      Icons.sync_alt,
                      color: AppTheme.secondaryText,
                      size: 16,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),

              // Interactive Tabs
              Container(
                padding: const EdgeInsets.all(4),
                decoration: BoxDecoration(
                  color: AppTheme.card,
                  borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: Row(
                  children: [
                    Expanded(
                      child: Semantics(
                        button: true,
                        label: 'Received requests tab',
                        selected: _selectedTab == 'received',
                        child: Tooltip(
                          message: 'Show Received Requests',
                          child: InkWell(
                            onTap: () =>
                                setState(() => _selectedTab = 'received'),
                            borderRadius: BorderRadius.circular(
                              AppTheme.smallRadius,
                            ),
                            child: Container(
                              constraints: const BoxConstraints(minHeight: 40),
                              padding: const EdgeInsets.symmetric(vertical: 8),
                              decoration: BoxDecoration(
                                color: _selectedTab == 'received'
                                    ? AppTheme.actionPrimary
                                    : Colors.transparent,
                                borderRadius: BorderRadius.circular(
                                  AppTheme.smallRadius,
                                ),
                              ),
                              alignment: Alignment.center,
                              child: Text(
                                'Received (${receivedList.length})',
                                style: TextStyle(
                                  color: _selectedTab == 'received'
                                      ? AppTheme.onActionPrimary
                                      : AppTheme.secondaryText,
                                  fontWeight: FontWeight.bold,
                                  fontSize: 13,
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                    Expanded(
                      child: Semantics(
                        button: true,
                        label: 'Sent requests tab',
                        selected: _selectedTab == 'sent',
                        child: Tooltip(
                          message: 'Show Sent Requests',
                          child: InkWell(
                            onTap: () => setState(() => _selectedTab = 'sent'),
                            borderRadius: BorderRadius.circular(
                              AppTheme.smallRadius,
                            ),
                            child: Container(
                              constraints: const BoxConstraints(minHeight: 40),
                              padding: const EdgeInsets.symmetric(vertical: 8),
                              decoration: BoxDecoration(
                                color: _selectedTab == 'sent'
                                    ? AppTheme.actionPrimary
                                    : Colors.transparent,
                                borderRadius: BorderRadius.circular(
                                  AppTheme.smallRadius,
                                ),
                              ),
                              alignment: Alignment.center,
                              child: Text(
                                'Sent (${sentList.length})',
                                style: TextStyle(
                                  color: _selectedTab == 'sent'
                                      ? AppTheme.onActionPrimary
                                      : AppTheme.secondaryText,
                                  fontWeight: FontWeight.bold,
                                  fontSize: 13,
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 10),

              // Notice Banner
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  color: AppTheme.card,
                  borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: const Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      Icons.shield_outlined,
                      size: 16,
                      color: AppTheme.secondaryText,
                    ),
                    SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'DIRECT HANDOVER ONLY',
                            style: TextStyle(
                              color: AppTheme.primaryText,
                              fontSize: 10,
                              fontWeight: FontWeight.bold,
                              letterSpacing: 1.0,
                            ),
                          ),
                          SizedBox(height: 2),
                          Text(
                            'Boomerang does not run in-app chat or payments. Accepting reveals direct contacts to arrange safe public handovers.',
                            style: TextStyle(
                              color: AppTheme.secondaryText,
                              fontSize: 11,
                              height: 1.3,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 10),

              // Requests List based on Tab
              if (_selectedTab == 'received') ...[
                if (receivedList.isEmpty)
                  Container(
                    padding: const EdgeInsets.symmetric(vertical: 40),
                    alignment: Alignment.center,
                    child: const Text(
                      'No received recovery requests',
                      style: TextStyle(color: AppTheme.secondaryText),
                    ),
                  )
                else
                  for (int i = 0; i < receivedList.length; i++) ...[
                    if (i > 0) const SizedBox(height: 12),
                    _buildRequestCard(
                      type: receivedList[i].reportType ?? 'MISSING',
                      id: receivedList[i].id,
                      title: receivedList[i].reportTitle ?? 'Item Recovery',
                      subtitle: receivedList[i].reportType == 'MISSING'
                          ? 'Reported lost at Podil / Central'
                          : 'Found item handover coordinate',
                      senderInitials: (receivedList[i].requesterName ?? 'User')
                          .split(' ')
                          .map((s) => s.isNotEmpty ? s[0] : '')
                          .take(2)
                          .join(),
                      senderName: receivedList[i].requesterName ?? 'Maksym D.',
                      senderRole: 'Finder · In-person witness',
                      time:
                          '${receivedList[i].createdAt.hour.toString().padLeft(2, '0')}:${receivedList[i].createdAt.minute.toString().padLeft(2, '0')}',
                      message:
                          receivedList[i].message ??
                          '“I believe I have your item with verified details.”',
                      contact:
                          receivedList[i].requesterEmail ??
                          '+380 67 482 8921 (Direct counter)',
                      currentStatus: receivedList[i].status,
                      isTargeted: _isRequestTargeted(receivedList[i].id),
                      hasMyConfirmation: receivedList[i].isRecipientConfirmed,
                      isAwaitingCounterparty:
                          receivedList[i].isRecipientConfirmed &&
                          !receivedList[i].isRequesterConfirmed,
                    ),
                  ],
              ] else ...[
                if (sentList.isEmpty)
                  Container(
                    padding: const EdgeInsets.symmetric(vertical: 40),
                    alignment: Alignment.center,
                    child: const Text(
                      'No sent recovery requests',
                      style: TextStyle(color: AppTheme.secondaryText),
                    ),
                  )
                else
                  for (int i = 0; i < sentList.length; i++) ...[
                    if (i > 0) const SizedBox(height: 12),
                    _buildRequestCard(
                      type: sentList[i].reportType ?? 'MISSING',
                      id: sentList[i].id,
                      title: sentList[i].reportTitle ?? 'Item Recovery',
                      subtitle: 'Lost query sent to Station Lost & Found',
                      senderInitials: (sentList[i].recipientName ?? 'CP')
                          .split(' ')
                          .map((s) => s.isNotEmpty ? s[0] : '')
                          .take(2)
                          .join(),
                      senderName:
                          sentList[i].recipientName ??
                          'Central Station Dispatch',
                      senderRole: 'Municipal Transit Custodian',
                      time:
                          '${sentList[i].createdAt.hour.toString().padLeft(2, '0')}:${sentList[i].createdAt.minute.toString().padLeft(2, '0')}',
                      message:
                          sentList[i].message ??
                          '“Inquiry dispatched to custodian registry.”',
                      contact:
                          sentList[i].recipientEmail ??
                          'desk4@railway.transit.kiev.ua',
                      isOutgoing: true,
                      currentStatus: sentList[i].status,
                      isTargeted: _isRequestTargeted(sentList[i].id),
                      hasMyConfirmation: sentList[i].isRequesterConfirmed,
                      isAwaitingCounterparty:
                          sentList[i].isRequesterConfirmed &&
                          !sentList[i].isRecipientConfirmed,
                    ),
                  ],
              ],
              const SizedBox(height: 40),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildRequestCard({
    required String type,
    required String id,
    required String title,
    required String subtitle,
    required String senderInitials,
    required String senderName,
    required String senderRole,
    required String time,
    required String message,
    required String contact,
    bool isOutgoing = false,
    String? currentStatus,
    bool isTargeted = false,
    bool hasMyConfirmation = false,
    bool isAwaitingCounterparty = false,
  }) {
    final status = (_requestStatuses[id] ?? currentStatus ?? 'pending')
        .toLowerCase();
    final isMissing = type == 'MISSING';

    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: isTargeted ? AppTheme.elevatedSurface : AppTheme.card,
        borderRadius: BorderRadius.circular(AppTheme.defaultRadius),
        border: Border.all(
          color: isTargeted
              ? AppTheme.actionPrimary
              : (status == 'completed'
                    ? AppTheme.actionPrimary
                    : status == 'accepted'
                    ? AppTheme.borderHighlight
                    : AppTheme.borderSubtle),
          width: isTargeted ? 1.8 : 1.0,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Row(
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 3,
                    ),
                    decoration: BoxDecoration(
                      color: isMissing
                          ? AppTheme.highlightSurface
                          : AppTheme.surface,
                      borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                      border: Border.all(
                        color: isMissing
                            ? AppTheme.borderHighlight
                            : AppTheme.borderSubtle,
                      ),
                    ),
                    child: Text(
                      type,
                      style: TextStyle(
                        fontSize: 10,
                        fontWeight: FontWeight.bold,
                        color: isMissing
                            ? AppTheme.primaryText
                            : AppTheme.secondaryText,
                        letterSpacing: 1.0,
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    id,
                    style: const TextStyle(
                      color: AppTheme.mutedText,
                      fontSize: 10,
                      fontWeight: FontWeight.bold,
                      letterSpacing: 0.5,
                    ),
                  ),
                  if (isTargeted) ...[
                    const SizedBox(width: 8),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 6,
                        vertical: 2,
                      ),
                      decoration: BoxDecoration(
                        color: AppTheme.actionPrimary,
                        borderRadius: BorderRadius.circular(
                          AppTheme.smallRadius,
                        ),
                      ),
                      child: const Text(
                        'TARGETED',
                        style: TextStyle(
                          fontSize: 9,
                          fontWeight: FontWeight.w800,
                          color: AppTheme.onActionPrimary,
                          letterSpacing: 0.5,
                        ),
                      ),
                    ),
                  ],
                ],
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: AppTheme.elevatedSurface,
                  borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                  border: Border.all(color: AppTheme.borderSubtle),
                ),
                child: Row(
                  children: [
                    Container(
                      width: 6,
                      height: 6,
                      decoration: BoxDecoration(
                        color: status == 'completed' || status == 'accepted'
                            ? AppTheme.actionPrimary
                            : status == 'declined' ||
                                  status == 'rejected' ||
                                  status == 'cancelled'
                            ? AppTheme.mutedText
                            : AppTheme.primaryText,
                        shape: BoxShape.circle,
                      ),
                    ),
                    const SizedBox(width: 6),
                    Text(
                      status == 'completed'
                          ? 'COMPLETED'
                          : status == 'accepted'
                          ? (RecoveryRepository.instance.isMockMode
                                ? 'ACCEPTED (MOCK)'
                                : 'ACCEPTED')
                          : status == 'declined' || status == 'rejected'
                          ? (RecoveryRepository.instance.isMockMode
                                ? 'DECLINED (MOCK)'
                                : 'DECLINED')
                          : status == 'cancelled'
                          ? 'CANCELLED'
                          : isOutgoing
                          ? 'SENT'
                          : 'PENDING',
                      style: TextStyle(
                        color: status == 'completed' || status == 'accepted'
                            ? AppTheme.primaryText
                            : status == 'declined' ||
                                  status == 'rejected' ||
                                  status == 'cancelled'
                            ? AppTheme.mutedText
                            : AppTheme.secondaryText,
                        fontSize: 10,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Text(
            title,
            style: const TextStyle(
              fontFamily: 'Hanken Grotesk',
              color: AppTheme.primaryText,
              fontSize: 16,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            subtitle,
            style: const TextStyle(color: AppTheme.secondaryText, fontSize: 12),
          ),
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: AppTheme.elevatedSurface,
              borderRadius: BorderRadius.circular(AppTheme.smallRadius),
              border: Border.all(color: AppTheme.borderSubtle),
            ),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Expanded(
                  child: Row(
                    children: [
                      Container(
                        width: 32,
                        height: 32,
                        decoration: BoxDecoration(
                          color: AppTheme.surface,
                          borderRadius: BorderRadius.circular(
                            AppTheme.smallRadius,
                          ),
                          border: Border.all(color: AppTheme.borderSubtle),
                        ),
                        alignment: Alignment.center,
                        child: Text(
                          senderInitials,
                          style: const TextStyle(
                            color: AppTheme.primaryText,
                            fontSize: 11,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              senderName,
                              style: const TextStyle(
                                color: AppTheme.primaryText,
                                fontSize: 12,
                                fontWeight: FontWeight.w600,
                              ),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                            Text(
                              senderRole,
                              style: const TextStyle(
                                color: AppTheme.secondaryText,
                                fontSize: 10,
                              ),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                Text(
                  time,
                  style: const TextStyle(
                    color: AppTheme.mutedText,
                    fontSize: 10,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 10),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: AppTheme.surface,
              borderRadius: BorderRadius.circular(AppTheme.smallRadius),
              border: Border.all(color: AppTheme.borderSubtle),
            ),
            child: Text(
              message,
              style: const TextStyle(
                color: AppTheme.secondaryText,
                fontSize: 12,
                fontStyle: FontStyle.italic,
                height: 1.4,
              ),
            ),
          ),

          if (status == 'accepted' || status == 'completed') ...[
            const SizedBox(height: 10),
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: AppTheme.elevatedSurface,
                borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                border: Border.all(
                  color: status == 'completed'
                      ? AppTheme.actionPrimary
                      : AppTheme.borderHighlight,
                ),
              ),
              child: Row(
                children: [
                  Icon(
                    status == 'completed'
                        ? Icons.check_circle
                        : Icons.lock_open,
                    size: 16,
                    color: status == 'completed'
                        ? AppTheme.actionPrimary
                        : AppTheme.primaryText,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      status == 'completed'
                          ? 'Physical handover verified by both parties. Report is resolved.'
                          : 'Direct contact coordinates: $contact',
                      style: const TextStyle(
                        color: AppTheme.primaryText,
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],

          const SizedBox(height: 14),

          // Action Buttons
          if (status == 'completed') ...[
            Container(
              padding: const EdgeInsets.symmetric(vertical: 8),
              alignment: Alignment.center,
              child: const Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Icon(Icons.verified, size: 14, color: AppTheme.actionPrimary),
                  SizedBox(width: 6),
                  Text(
                    'Handover Complete & Verified',
                    style: TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                      color: AppTheme.actionPrimary,
                    ),
                  ),
                ],
              ),
            ),
          ] else if (status == 'cancelled') ...[
            Container(
              padding: const EdgeInsets.symmetric(vertical: 8),
              alignment: Alignment.center,
              child: const Text(
                'Handover Cancelled',
                style: TextStyle(
                  fontSize: 12,
                  color: AppTheme.mutedText,
                  fontStyle: FontStyle.italic,
                ),
              ),
            ),
          ] else if (status == 'accepted') ...[
            if (hasMyConfirmation || isAwaitingCounterparty) ...[
              Row(
                children: [
                  Expanded(
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 8,
                      ),
                      decoration: BoxDecoration(
                        color: AppTheme.surface,
                        borderRadius: BorderRadius.circular(
                          AppTheme.smallRadius,
                        ),
                        border: Border.all(color: AppTheme.borderHighlight),
                      ),
                      child: const Row(
                        children: [
                          SizedBox(
                            width: 12,
                            height: 12,
                            child: CircularProgressIndicator(
                              strokeWidth: 1.5,
                              color: AppTheme.actionPrimary,
                            ),
                          ),
                          SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              'Awaiting counterparty confirmation...',
                              style: TextStyle(
                                fontSize: 11,
                                color: AppTheme.secondaryText,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton(
                    onPressed: () => _handleCancelHandover(id),
                    style: OutlinedButton.styleFrom(
                      foregroundColor: AppTheme.secondaryText,
                      side: const BorderSide(color: AppTheme.borderMuted),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 12,
                        vertical: 10,
                      ),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(
                          AppTheme.smallRadius,
                        ),
                      ),
                    ),
                    child: const Text('Cancel', style: TextStyle(fontSize: 12)),
                  ),
                ],
              ),
            ] else ...[
              Row(
                children: [
                  Expanded(
                    flex: 2,
                    child: ElevatedButton.icon(
                      onPressed: () => _handleConfirmHandover(id),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: AppTheme.actionPrimary,
                        foregroundColor: AppTheme.onActionPrimary,
                        padding: const EdgeInsets.symmetric(vertical: 10),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(
                            AppTheme.smallRadius,
                          ),
                        ),
                        elevation: 0,
                      ),
                      icon: const Icon(Icons.handshake_outlined, size: 16),
                      label: const Text(
                        'Confirm Handover',
                        style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => _handleCancelHandover(id),
                      style: OutlinedButton.styleFrom(
                        foregroundColor: AppTheme.secondaryText,
                        side: const BorderSide(color: AppTheme.borderMuted),
                        padding: const EdgeInsets.symmetric(vertical: 10),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(
                            AppTheme.smallRadius,
                          ),
                        ),
                      ),
                      child: const Text(
                        'Cancel',
                        style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ] else if (isOutgoing) ...[
            OutlinedButton.icon(
              onPressed: () {
                AppToast.info(
                  context,
                  message:
                      'Outgoing match inquiry is active. Awaiting custodian update.',
                );
              },
              style: OutlinedButton.styleFrom(
                side: const BorderSide(color: AppTheme.borderMuted),
                foregroundColor: AppTheme.primaryText,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                ),
              ),
              icon: const Icon(Icons.track_changes, size: 16),
              label: const Text('View Telemetry Trace'),
            ),
          ] else if (status == 'pending') ...[
            Row(
              children: [
                Expanded(
                  flex: 2,
                  child: ElevatedButton(
                    onPressed: () => _handleAccept(id, senderName, contact),
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppTheme.actionPrimary,
                      foregroundColor: AppTheme.onActionPrimary,
                      padding: const EdgeInsets.symmetric(vertical: 10),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(
                          AppTheme.smallRadius,
                        ),
                      ),
                      elevation: 0,
                    ),
                    child: const Text(
                      'Review & Accept',
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => _handleDecline(id, senderName),
                    style: OutlinedButton.styleFrom(
                      foregroundColor: AppTheme.secondaryText,
                      side: const BorderSide(color: AppTheme.borderMuted),
                      padding: const EdgeInsets.symmetric(vertical: 10),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(
                          AppTheme.smallRadius,
                        ),
                      ),
                    ),
                    child: const Text(
                      'Decline',
                      style: TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                InkWell(
                  onTap: () {
                    AppToast.info(
                      context,
                      message:
                          'Handover Safety: Always meet in well-lit, public locations.',
                    );
                  },
                  borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                  child: Container(
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: AppTheme.elevatedSurface,
                      borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                      border: Border.all(color: AppTheme.borderSubtle),
                    ),
                    child: const Icon(
                      Icons.info_outline,
                      color: AppTheme.secondaryText,
                      size: 18,
                    ),
                  ),
                ),
              ],
            ),
          ] else ...[
            OutlinedButton(
              onPressed: () {
                setState(() => _requestStatuses.remove(id));
              },
              style: OutlinedButton.styleFrom(
                side: const BorderSide(color: AppTheme.borderSubtle),
                foregroundColor: AppTheme.secondaryText,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AppTheme.smallRadius),
                ),
              ),
              child: const Text('Reset Decision (Dev Sim)'),
            ),
          ],
        ],
      ),
    );
  }
}
