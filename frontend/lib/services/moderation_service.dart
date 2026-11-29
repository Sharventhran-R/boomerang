import 'api_client.dart';
import 'auth_service.dart';

class ModerationService {
  static final ModerationService _instance = ModerationService._internal();
  factory ModerationService({ApiClient? client, AuthService? auth}) {
    if (client != null || auth != null) {
      return ModerationService._internal(client: client, auth: auth);
    }
    return _instance;
  }
  ModerationService._internal({ApiClient? client, AuthService? auth})
    : apiClient = client ?? ApiClient(),
      authService = auth ?? AuthService.instance;

  static ModerationService get instance => _instance;

  final ApiClient apiClient;
  final AuthService authService;

  Future<Map<String, dynamic>> submitComplaint({
    required String subjectType,
    required String subjectId,
    required String category,
    String? reason,
  }) async {
    final response = await apiClient.post(
      '/api/v1/moderation/report',
      body: {
        'subject_type': subjectType,
        'subject_id': subjectId,
        'category': category,
        if (reason != null && reason.trim().isNotEmpty) 'reason': reason.trim(),
      },
    );
    return response as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getCases({
    String? status,
    int page = 1,
    int pageSize = 20,
  }) async {
    final queryParams = <String, String>{
      'page': page.toString(),
      'page_size': pageSize.toString(),
      if (status != null && status.isNotEmpty) 'status': status,
    };

    final queryString = Uri(queryParameters: queryParams).query;
    final response = await apiClient.get(
      '/api/v1/admin/moderation/cases?$queryString',
    );
    return response as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getCaseDetails(String caseId) async {
    final response = await apiClient.get(
      '/api/v1/admin/moderation/cases/$caseId',
    );
    return response as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> addCaseNote(String caseId, String note) async {
    final response = await apiClient.post(
      '/api/v1/admin/moderation/cases/$caseId/notes',
      body: {'note': note},
    );
    return response as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> executeCaseAction(
    String caseId, {
    required String action,
    required String reason,
    String? internalNotes,
    int? suspensionDays,
  }) async {
    final body = <String, dynamic>{
      'action': action,
      'reason': reason,
      if (internalNotes != null && internalNotes.trim().isNotEmpty)
        'internal_notes': internalNotes.trim(),
      'suspension_days': ?suspensionDays,
    };

    final response = await apiClient.post(
      '/api/v1/admin/moderation/cases/$caseId/actions',
      body: body,
    );
    return response as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> getAuditLogs({
    int page = 1,
    int pageSize = 20,
  }) async {
    final response = await apiClient.get(
      '/api/v1/admin/moderation/audit-logs?page=$page&page_size=$pageSize',
    );
    return response as Map<String, dynamic>;
  }
}
