import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../environments/environment';
import {
  Claim,
  ClaimAssessment,
  ClaimCreateRequest,
  ClaimEvidence,
  ClaimPage,
  ClaimStatus,
  DemoVehicleProfile,
  DocumentEvidence,
  DocumentType,
  ImageEvidence,
  Policy,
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
    status?: ClaimStatus
  ): Observable<ClaimPage> {
    let params = new HttpParams().set('offset', offset).set('limit', limit);
    if (status) {
      params = params.set('status', status);
    }
    return this.http.get<ClaimPage>(`${this.apiUrl}/claims`, { params });
  }

  getClaim(claimId: number): Observable<Claim> {
    return this.http.get<Claim>(`${this.apiUrl}/claims/${claimId}`);
  }

  getClaimAssessment(claimId: number): Observable<ClaimAssessment> {
    return this.http.get<ClaimAssessment>(`${this.apiUrl}/claims/${claimId}/assessment`);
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

  retryClaimAssessment(claimId: number): Observable<ClaimAssessment> {
    return this.http.post<ClaimAssessment>(
      `${this.apiUrl}/claims/${claimId}/assessment/retry`,
      null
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

  submitClaim(claimId: number): Observable<Claim> {
    return this.http.post<Claim>(`${this.apiUrl}/claims/${claimId}/submit`, null);
  }

  resubmitClaim(claimId: number): Observable<Claim> {
    return this.http.post<Claim>(`${this.apiUrl}/claims/${claimId}/resubmit`, null);
  }

  deleteClaim(claimId: number): Observable<void> {
    return this.http.delete<void>(`${this.apiUrl}/claims/${claimId}`);
  }

  listPolicies(): Observable<Policy[]> {
    return this.http.get<Policy[]>(`${this.apiUrl}/policies/mine`);
  }

  listDemoVehicles(): Observable<DemoVehicleProfile[]> {
    return this.http.get<DemoVehicleProfile[]>(`${this.apiUrl}/policies/demo-vehicles`);
  }

  getEvidence(claimId: number): Observable<ClaimEvidence> {
    return this.http.get<ClaimEvidence>(`${this.apiUrl}/claims/${claimId}/evidence`);
  }

  uploadImage(claimId: number, file: File): Observable<ImageEvidence> {
    const body = new FormData();
    body.append('file', file);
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
