import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';
import {
  AnalyticsOverview,
  AssessmentProgress,
  CaseCopilotResponse,
  Claim,
  ClaimAssessment,
  ClaimCreateRequest,
  ClaimEvidence,
  ClaimPage,
  ClaimStatus,
  CopilotTurnItem,
  DemoVehicleProfile,
  DocumentEvidence,
  DocumentType,
  ImageEvidence,
  Policy,
  PolicyExtractionResponse,
  AssessmentReviewDecision,
  ReviewQueuePage,
  ReviewQueueBucket
} from './models';

@Injectable({ providedIn: 'root' })
export class ClaimApiService {
  private readonly http = inject(HttpClient);
  private readonly apiUrl = environment.apiBaseUrl;

  listClaims(
    offset = 0,
    limit = 20,
    status?: ClaimStatus,
    policyNumber?: string
  ): Observable<ClaimPage> {
    let params = new HttpParams().set('offset', offset).set('limit', limit);
    if (status) {
      params = params.set('status', status);
    }
    if (policyNumber) {
      params = params.set('policy_number', policyNumber);
    }
    return this.http.get<ClaimPage>(`${this.apiUrl}/claims`, { params });
  }

  getClaim(claimId: number): Observable<Claim> {
    return this.http.get<Claim>(`${this.apiUrl}/claims/${claimId}`);
  }

  getClaimAssessment(claimId: number): Observable<ClaimAssessment> {
    return this.http.get<ClaimAssessment>(`${this.apiUrl}/claims/${claimId}/assessment`);
  }

  getClaimAssessmentProgress(claimId: number): Observable<AssessmentProgress> {
    return this.http.get<AssessmentProgress>(
      `${this.apiUrl}/claims/${claimId}/assessment/progress`
    );
  }

  getAnalyticsOverview(days: number | null = 30): Observable<AnalyticsOverview> {
    let params = new HttpParams();
    if (days !== null) {
      params = params.set('days', days);
    }
    return this.http.get<AnalyticsOverview>(`${this.apiUrl}/analytics/overview`, { params });
  }

  downloadSettlementAdvicePdf(claimId: number): Observable<Blob> {
    return this.http.get(`${this.apiUrl}/claims/${claimId}/settlement/advice.pdf`, {
      responseType: 'blob'
    });
  }

  askCaseCopilot(
    claimId: number,
    question: string,
    history: CopilotTurnItem[] = []
  ): Observable<CaseCopilotResponse> {
    return this.http.post<CaseCopilotResponse>(`${this.apiUrl}/claims/${claimId}/copilot`, {
      question,
      history
    });
  }

  reviewClaimAssessment(
    claimId: number,
    decision: AssessmentReviewDecision,
    reason: string,
    approvedAmountOverride?: number | null
  ): Observable<ClaimAssessment> {
    const body: {
      decision: AssessmentReviewDecision;
      reason: string;
      approved_amount_override?: number;
    } = { decision, reason };
    if (approvedAmountOverride !== null && approvedAmountOverride !== undefined) {
      body.approved_amount_override = approvedAmountOverride;
    }
    return this.http.post<ClaimAssessment>(
      `${this.apiUrl}/claims/${claimId}/assessment/review`,
      body
    );
  }

  retryClaimAssessment(claimId: number, asyncMode = true): Observable<ClaimAssessment> {
    const params = asyncMode ? new HttpParams().set('async_mode', 'true') : undefined;
    return this.http.post<ClaimAssessment>(
      `${this.apiUrl}/claims/${claimId}/assessment/retry`,
      null,
      { params }
    );
  }

  getReviewQueue(
    offset = 0,
    limit = 20,
    bucket: ReviewQueueBucket = 'all'
  ): Observable<ReviewQueuePage> {
    const params = new HttpParams()
      .set('offset', offset)
      .set('limit', limit)
      .set('bucket', bucket);
    return this.http.get<ReviewQueuePage>(`${this.apiUrl}/claims/review-queue`, { params });
  }

  createClaim(request: ClaimCreateRequest): Observable<Claim> {
    return this.http.post<Claim>(`${this.apiUrl}/claims`, request);
  }

  submitClaim(claimId: number, asyncMode = true): Observable<Claim> {
    const params = asyncMode ? new HttpParams().set('async_mode', 'true') : undefined;
    return this.http.post<Claim>(`${this.apiUrl}/claims/${claimId}/submit`, null, { params });
  }

  resubmitClaim(claimId: number, asyncMode = true): Observable<Claim> {
    const params = asyncMode ? new HttpParams().set('async_mode', 'true') : undefined;
    return this.http.post<Claim>(`${this.apiUrl}/claims/${claimId}/resubmit`, null, { params });
  }

  deleteClaim(claimId: number): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/claims/${claimId}`);
  }

  listPolicies(): Observable<Policy[]> {
    return this.http.get<Policy[]>(`${this.apiUrl}/policies/mine`);
  }

  extractPolicy(file: File): Observable<PolicyExtractionResponse> {
    const body = new FormData();
    body.append('file', file);
    return this.http.post<PolicyExtractionResponse>(
      `${this.apiUrl}/policies/extract`,
      body
    );
  }

  addPolicy(
    policyDocumentId: number,
    confirmedPolicy: Record<string, unknown>
  ): Observable<Policy> {
    return this.http.post<Policy>(`${this.apiUrl}/policies`, {
      policy_document_id: policyDocumentId,
      confirmed_policy: confirmedPolicy
    });
  }

  listDemoVehicles(): Observable<DemoVehicleProfile[]> {
    return this.http.get<DemoVehicleProfile[]>(`${this.apiUrl}/policies/demo-vehicles`);
  }

  getEvidence(claimId: number): Observable<ClaimEvidence> {
    return this.http.get<ClaimEvidence>(`${this.apiUrl}/claims/${claimId}/evidence`);
  }

  uploadImage(
    claimId: number,
    file: File,
    captureSource: 'gallery_upload' | 'live_camera' = 'gallery_upload'
  ): Observable<ImageEvidence> {
    const body = new FormData();
    body.append('file', file);
    body.append('capture_source', captureSource);
    return this.http.post<ImageEvidence>(`${this.apiUrl}/claims/${claimId}/images`, body);
  }

  uploadDocument(
    claimId: number,
    file: File,
    documentType: DocumentType
  ): Observable<DocumentEvidence> {
    const body = new FormData();
    body.append('file', file);
    body.append('document_type', documentType);
    return this.http.post<DocumentEvidence>(
      `${this.apiUrl}/claims/${claimId}/documents`,
      body
    );
  }

  getImageContent(claimId: number, evidenceId: number): Observable<Blob> {
    return this.http.get(
      `${this.apiUrl}/claims/${claimId}/images/${evidenceId}/content`,
      { responseType: 'blob' }
    );
  }

  getDocumentContent(claimId: number, evidenceId: number): Observable<Blob> {
    return this.http.get(
      `${this.apiUrl}/claims/${claimId}/documents/${evidenceId}/content`,
      { responseType: 'blob' }
    );
  }

  deleteImage(claimId: number, evidenceId: number): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/claims/${claimId}/images/${evidenceId}`);
  }

  deleteDocument(claimId: number, evidenceId: number): Observable<void> {
    return this.http.delete<void>(
      `${this.apiUrl}/claims/${claimId}/documents/${evidenceId}`
    );
  }
}
