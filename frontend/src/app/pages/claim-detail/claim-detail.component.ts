import {
  DatePipe,
  DecimalPipe,
  PercentPipe
} from '@angular/common';
import { Component, OnDestroy, OnInit, inject } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { DomSanitizer, SafeResourceUrl, SafeUrl } from '@angular/platform-browser';
import { MatButtonModule } from '@angular/material/button';
import { MatProgressBarModule } from '@angular/material/progress-bar';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { Observable, firstValueFrom } from 'rxjs';
import { ClaimApiService } from '../../core/claim-api.service';
import { apiErrorMessage } from '../../core/api-error';
import { AuthService } from '../../core/auth.service';
import {
  Claim,
  ClaimAssessment,
  ClaimEvidence,
  ClaimAssessmentSummary,
  DocumentEvidence,
  DocumentType,
  ImageEvidence,
  AssessmentReviewDecision
} from '../../core/models';

interface PendingUpload {
  file: File;
  previewUrl: string;
  error: string;
}

@Component({
  selector: 'app-claim-detail',
  imports: [
    DatePipe,
    DecimalPipe,
    PercentPipe,
    MatButtonModule,
    MatProgressBarModule,
    MatProgressSpinnerModule,
    RouterLink
  ],
  templateUrl: './claim-detail.component.html',
  styleUrl: './claim-detail.component.scss'
})
export class ClaimDetailComponent implements OnInit, OnDestroy {
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly api = inject(ClaimApiService);
  private readonly auth = inject(AuthService);
  private readonly sanitizer = inject(DomSanitizer);

  claimId = 0;
  claim: Claim | null = null;
  assessment: ClaimAssessment | null = null;
  evidence: ClaimEvidence = { images: [], documents: [] };
  imagePreviews = new Map<number, SafeUrl>();
  private readonly imageObjectUrls = new Map<number, string>();
  pendingImages: PendingUpload[] = [];
  pendingDocuments: PendingUpload[] = [];
  documentType: DocumentType = 'garage_estimate';
  loading = true;
  uploading = false;
  submitting = false;
  resubmitting = false;
  deletingClaim = false;
  confirmingClaimDeletion = false;
  deletingEvidenceId: number | null = null;
  previewLoading = false;
  errorMessage = '';
  assessmentError = '';
  assessmentLoading = false;
  reviewSubmitting = false;
  retryingAssessment = false;
  reviewReason = '';
  approvedAmountOverrideInput = '';
  reviewError = '';
  reviewMessage = '';
  uploadMessage = '';
  previewTitle = '';
  previewSafeUrl: SafeResourceUrl | null = null;
  previewImageSafeUrl: SafeUrl | null = null;
  previewIsImage = false;
  private previewObjectUrl: string | null = null;
  private journeyTimer: number | null = null;
  private journeyRefreshing = false;

  ngOnInit(): void {
    this.claimId = Number(this.route.snapshot.paramMap.get('id'));
    if (!Number.isInteger(this.claimId) || this.claimId < 1) {
      this.errorMessage = 'That claim could not be found.';
      this.loading = false;
      return;
    }
    void this.loadPage();
  }

  ngOnDestroy(): void {
    if (this.journeyTimer !== null) {
      window.clearInterval(this.journeyTimer);
    }
    this.clearImagePreviews();
    this.clearPending(this.pendingImages);
    this.clearPending(this.pendingDocuments);
    this.closePreview();
  }

  private startJourneyPolling(): void {
    if (!this.isCustomer || this.journeyTimer !== null) {
      return;
    }
    this.journeyTimer = window.setInterval(() => {
      if (!this.claim || !['processing', 'under_review'].includes(this.claim.status)) {
        if (this.journeyTimer !== null) {
          window.clearInterval(this.journeyTimer);
          this.journeyTimer = null;
        }
        return;
      }
      void this.refreshJourney();
    }, 15000);
  }

  get isDraft(): boolean {
    return this.claim?.status === 'draft';
  }

  get canEditDraft(): boolean {
    return this.isDraft && this.auth.currentUser()?.role === 'customer';
  }

  get canUploadEvidence(): boolean {
    return (
      this.auth.currentUser()?.role === 'customer' &&
      (this.isDraft ||
        (this.claim?.status === 'action_required' &&
          this.assessment?.evidence_request_open === true))
    );
  }

  get canResubmit(): boolean {
    return (
      this.auth.currentUser()?.role === 'customer' &&
      this.claim?.status === 'action_required' &&
      this.assessment?.can_resubmit === true
    );
  }

  get evidenceRequestReason(): string {
    return (
      this.assessment?.evidence_request_message ??
      'Please upload the additional claim evidence requested.'
    );
  }

  get isCustomer(): boolean {
    return this.auth.currentUser()?.role === 'customer';
  }

  get customerJourneyTitle(): string {
    const lastEvent = this.latestJourneyEventType;
    switch (this.claim?.status) {
      case 'processing':
        return 'We’re assessing your claim';
      case 'under_review':
        if (lastEvent === 'additional_review_started') {
          return 'An additional specialist is reviewing your claim';
        }
        if (lastEvent === 'returned_to_claims_team') {
          return 'Your claim is back with the claims team';
        }
        return 'Your claim is with the claims team';
      case 'action_required':
        return 'We need something from you';
      case 'approved':
        return 'Your claim is approved';
      case 'rejected':
      case 'fraud_confirmed':
        return 'The review is complete';
      default:
        return 'Your claim journey';
    }
  }

  get customerJourneyMessage(): string {
    if (this.claim?.status === 'action_required') {
      return 'Please review the request below and upload the additional evidence to continue.';
    }
    if (this.claim?.status === 'approved') {
      return this.assessment?.settlement?.status === 'succeeded'
        ? 'Your payout calculation is ready.'
        : 'Your approval is recorded. Settlement details will appear here when available.';
    }
    if (this.claim?.status === 'under_review') {
      return this.latestJourneyEventType === 'additional_review_started'
        ? 'An additional check is in progress. You do not need to take any action right now.'
        : 'A claims specialist is reviewing the assessment. You do not need to take any action right now.';
    }
    if (this.claim?.status === 'rejected' || this.claim?.status === 'fraud_confirmed') {
      return 'The review is complete. Contact support if you need more information.';
    }
    return 'We’ll update this page as your claim moves through the assessment.';
  }

  get latestJourneyEventType(): string | null {
    const events = this.assessment?.timeline_events ?? [];
    return events.length ? events[events.length - 1].event_type : null;
  }

  get canAdjudicateFraud(): boolean {
    const role = this.auth.currentUser()?.role;
    return (
      (role === 'fraud_investigator' || role === 'admin') &&
      this.assessment?.status === 'review_required' &&
      this.assessment.route === 'fraud_investigation'
    );
  }

  get canSubmitFraudDecision(): boolean {
    return this.canAdjudicateFraud && this.reviewReason.trim().length >= 3;
  }

  get canReviewAsClaimsOfficer(): boolean {
    const role = this.auth.currentUser()?.role;
    return (
      (role === 'claims_officer' || role === 'admin') &&
      this.assessment?.status === 'review_required' &&
      (this.assessment.route === 'manual_review' ||
        this.assessment.route === 'fraud_cleared_review')
    );
  }

  get canRetryAssessment(): boolean {
    const role = this.auth.currentUser()?.role;
    const assessment = this.assessment;
    return (
      (role === 'claims_officer' || role === 'admin') &&
      this.claim?.status === 'under_review' &&
      assessment !== null &&
      assessment.route === null &&
      (assessment.status === 'failed' || assessment.status === 'failed_validation')
    );
  }

  get canSubmitClaimsOfficerDecision(): boolean {
    return this.canReviewAsClaimsOfficer && this.reviewReason.trim().length >= 3;
  }

  get canApproveClaim(): boolean {
    const summary = this.assessment?.assessment_summary;
    return (
      summary?.policy.status === 'succeeded' &&
      summary.policy.eligible === true &&
      summary.estimate.status === 'succeeded' &&
      summary.estimate.reported_amount !== undefined &&
      summary.estimate.reported_amount !== null
    );
  }

  get canReferToFraud(): boolean {
    return this.assessment?.assessment_summary?.fraud.status === 'succeeded';
  }

  setReviewReason(event: Event): void {
    this.reviewReason = (event.target as HTMLTextAreaElement).value;
  }

  setApprovedAmountOverride(event: Event): void {
    this.approvedAmountOverrideInput = (event.target as HTMLInputElement).value;
  }

  parsedApprovedAmountOverride(): number | null {
    const trimmed = this.approvedAmountOverrideInput.trim();
    if (!trimmed) {
      return null;
    }
    const numeric = Number(trimmed);
    return Number.isFinite(numeric) ? numeric : Number.NaN;
  }

  applyReasonTemplate(template: string): void {
    this.reviewReason = template;
  }

  readonly claimsOfficerReasonTemplates: Array<{ label: string; text: string }> = [
    {
      label: 'Approve verified scope',
      text: 'Verified policy eligibility, damage photos, and itemized repair scope. Approved for settlement.'
    },
    {
      label: 'Request itemized clarification',
      text: 'Please upload clearer damage photos and an updated itemized estimate confirming provisional scopes.'
    },
    {
      label: 'Refer for fraud review',
      text: 'Cross-evidence inconsistencies require specialist fraud investigation before a payout decision.'
    },
    {
      label: 'Reject unsupported claim',
      text: 'Claim does not meet coverage or evidence requirements after manual review.'
    }
  ];

  estimatedPayoutPreview(summary: ClaimAssessmentSummary): number | null {
    const reported = summary.estimate.reported_amount;
    const limit = summary.policy.coverage_limit;
    const deductible = summary.policy.deductible;
    if (
      reported === undefined ||
      reported === null ||
      limit === undefined ||
      deductible === undefined
    ) {
      return null;
    }
    return Math.max(0, Math.min(reported, limit) - deductible);
  }

  catalogCoveragePercent(summary: ClaimAssessmentSummary): number | null {
    const coverage = summary.estimate.evidence_coverage;
    if (coverage === undefined || coverage === null) {
      return null;
    }
    return Math.round(coverage * 100);
  }

  claimStatusLabel(status: Claim['status']): string {
    if (this.isCustomer && status === 'fraud_confirmed') {
      return 'Closed after review';
    }
    const labels: Record<Claim['status'], string> = {
      draft: 'Draft',
      processing: 'Processing',
      under_review: 'Under review',
      action_required: 'Action required',
      approved: 'Approved',
      rejected: 'Rejected',
      fraud_confirmed: 'Fraud confirmed',
      submitted: 'Submitted'
    };
    return labels[status];
  }

  assessmentStatusLabel(status: ClaimAssessment['status']): string {
    if (!this.isCustomer) {
      return status.replaceAll('_', ' ');
    }
    const labels: Record<ClaimAssessment['status'], string> = {
      running: 'Assessment in progress',
      review_required: 'Under review',
      fraud_confirmed: 'Review complete',
      completed: 'Assessment complete',
      needs_input: 'Action needed',
      failed_validation: 'Additional review needed',
      failed: 'Additional review needed',
      closed: 'Closed'
    };
    return labels[status];
  }

  get hasGarageEstimate(): boolean {
    return this.evidence.documents.some((document) => document.document_type === 'garage_estimate');
  }

  get canSubmit(): boolean {
    return this.canEditDraft && this.evidence.images.length > 0 && this.hasGarageEstimate;
  }

  get submitRequirementsMet(): number {
    return Number(this.evidence.images.length > 0) + Number(this.hasGarageEstimate);
  }

  onImageSelection(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.addPendingFiles(this.pendingImages, Array.from(input.files ?? []));
    input.value = '';
  }

  onDocumentSelection(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.addPendingFiles(this.pendingDocuments, Array.from(input.files ?? []));
    input.value = '';
  }

  setDocumentType(event: Event): void {
    this.documentType = (event.target as HTMLSelectElement).value as DocumentType;
  }

  removePendingImage(index: number): void {
    this.removePendingFile(this.pendingImages, index);
  }

  removePendingDocument(index: number): void {
    this.removePendingFile(this.pendingDocuments, index);
  }

  async uploadImages(): Promise<void> {
    if (!this.canUploadEvidence || this.uploading || !this.pendingImages.length) {
      return;
    }
    this.uploading = true;
    this.uploadMessage = '';
    this.errorMessage = '';
    let uploadedCount = 0;
    let failedCount = 0;

    for (const pending of [...this.pendingImages]) {
      try {
        await firstValueFrom(this.api.uploadImage(this.claimId, pending.file));
        this.removePendingFile(this.pendingImages, this.pendingImages.indexOf(pending));
        uploadedCount += 1;
      } catch (error: unknown) {
        pending.error = apiErrorMessage(error);
        failedCount += 1;
      }
    }

    this.uploading = false;
    await this.reloadEvidence();
    if (!this.isDraft) {
      await this.loadAssessment();
      this.startJourneyPolling();
    }
    this.uploadMessage = this.uploadMessageFor(uploadedCount, failedCount, 'image');
  }

  async uploadDocuments(): Promise<void> {
    if (!this.canUploadEvidence || this.uploading || !this.pendingDocuments.length) {
      return;
    }
    this.uploading = true;
    this.uploadMessage = '';
    this.errorMessage = '';
    let uploadedCount = 0;
    let failedCount = 0;

    for (const pending of [...this.pendingDocuments]) {
      try {
        await firstValueFrom(
          this.api.uploadDocument(this.claimId, pending.file, this.documentType)
        );
        this.removePendingFile(this.pendingDocuments, this.pendingDocuments.indexOf(pending));
        uploadedCount += 1;
      } catch (error: unknown) {
        pending.error = apiErrorMessage(error);
        failedCount += 1;
      }
    }

    this.uploading = false;
    await this.reloadEvidence();
    if (!this.isDraft) {
      await this.loadAssessment();
    }
    this.uploadMessage = this.uploadMessageFor(uploadedCount, failedCount, 'document');
  }

  async removeImage(image: ImageEvidence): Promise<void> {
    if (!this.canEditDraft || this.deletingEvidenceId !== null) {
      return;
    }
    this.deletingEvidenceId = image.id;
    this.errorMessage = '';
    try {
      await firstValueFrom(this.api.deleteImage(this.claimId, image.id));
      await this.reloadEvidence();
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
    } finally {
      this.deletingEvidenceId = null;
    }
  }

  async removeDocument(document: DocumentEvidence): Promise<void> {
    if (!this.canEditDraft || this.deletingEvidenceId !== null) {
      return;
    }
    this.deletingEvidenceId = document.id;
    this.errorMessage = '';
    try {
      await firstValueFrom(this.api.deleteDocument(this.claimId, document.id));
      await this.reloadEvidence();
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
    } finally {
      this.deletingEvidenceId = null;
    }
  }

  async openDocument(document: DocumentEvidence): Promise<void> {
    const title =
      document.document_type === 'garage_estimate' ? 'Garage estimate' : 'Other document';
    await this.openPreview(
      this.api.getDocumentContent(this.claimId, document.id),
      title,
      document.mime_type
    );
  }

  async openImage(image: ImageEvidence): Promise<void> {
    await this.openPreview(
      this.api.getImageContent(this.claimId, image.id),
      'Vehicle photo',
      image.mime_type
    );
  }

  private async openPreview(
    request: Observable<Blob>,
    title: string,
    mimeType: string
  ): Promise<void> {
    this.closePreview();
    this.previewLoading = true;
    this.errorMessage = '';
    this.previewTitle = title;
    this.previewIsImage = mimeType.startsWith('image/');
    try {
      const blob = await firstValueFrom(request);
      this.previewObjectUrl = URL.createObjectURL(blob);
      this.previewSafeUrl =
        this.sanitizer.bypassSecurityTrustResourceUrl(this.previewObjectUrl);
      this.previewImageSafeUrl =
        this.sanitizer.bypassSecurityTrustUrl(this.previewObjectUrl);
    } catch (error: unknown) {
      this.previewTitle = '';
      this.errorMessage = apiErrorMessage(error);
    } finally {
      this.previewLoading = false;
    }
  }

  closePreview(): void {
    if (this.previewObjectUrl) {
      URL.revokeObjectURL(this.previewObjectUrl);
    }
    this.previewObjectUrl = null;
    this.previewSafeUrl = null;
    this.previewImageSafeUrl = null;
    this.previewTitle = '';
  }

  imageUrl(imageId: number): SafeUrl | null {
    return this.imagePreviews.get(imageId) ?? null;
  }

  refresh(): void {
    void this.loadPage();
  }

  async refreshJourney(): Promise<void> {
    if (!this.claim || this.assessmentLoading || this.journeyRefreshing) {
      return;
    }
    this.journeyRefreshing = true;
    try {
      const [claim, assessment] = await Promise.all([
        firstValueFrom(this.api.getClaim(this.claimId)),
        firstValueFrom(this.api.getClaimAssessment(this.claimId))
      ]);
      this.claim = claim;
      this.assessment = assessment;
      this.assessmentError = '';
    } catch (error: unknown) {
      this.assessmentError = apiErrorMessage(error);
    } finally {
      this.journeyRefreshing = false;
    }
  }

  formatBytes(size: number): string {
    if (size < 1024) {
      return `${size} B`;
    }
    if (size < 1024 * 1024) {
      return `${Math.round(size / 1024)} KB`;
    }
    return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  }

  async submitClaim(): Promise<void> {
    if (!this.claim || !this.canSubmit || this.submitting) {
      return;
    }
    this.submitting = true;
    this.errorMessage = '';
    try {
      this.claim = await firstValueFrom(this.api.submitClaim(this.claimId));
      await Promise.all([this.loadAssessment(), this.reloadEvidence()]);
      this.startJourneyPolling();
    } catch (error: unknown) {
      const message = apiErrorMessage(error);
      await this.loadPage();
      this.errorMessage = message;
    } finally {
      this.submitting = false;
    }
  }

  async resubmitClaim(): Promise<void> {
    if (!this.canResubmit || this.resubmitting) {
      return;
    }
    this.resubmitting = true;
    this.errorMessage = '';
    this.uploadMessage = '';
    try {
      this.claim = await firstValueFrom(this.api.resubmitClaim(this.claimId));
      await Promise.all([this.loadAssessment(), this.reloadEvidence()]);
      this.startJourneyPolling();
      this.uploadMessage = 'Additional evidence submitted. Your claim has been reassessed.';
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
    } finally {
      this.resubmitting = false;
    }
  }

  async submitFraudDecision(decision: 'fraud_confirmed' | 'not_fraud'): Promise<void> {
    if (!this.canAdjudicateFraud || this.reviewSubmitting || this.reviewReason.trim().length < 3) {
      return;
    }
    this.reviewSubmitting = true;
    this.reviewError = '';
    this.reviewMessage = '';
    try {
      this.assessment = await firstValueFrom(
        this.api.reviewClaimAssessment(this.claimId, decision, this.reviewReason.trim())
      );
      if (this.claim) {
        this.claim = {
          ...this.claim,
          status: decision === 'fraud_confirmed' ? 'fraud_confirmed' : 'under_review'
        };
      }
      this.reviewReason = '';
      this.approvedAmountOverrideInput = '';
      this.reviewMessage =
        decision === 'fraud_confirmed'
          ? 'Fraud was confirmed. The claim is now closed as fraud confirmed.'
          : 'Fraud was not confirmed. The claim has been handed off to the claims officer queue.';
    } catch (error: unknown) {
      this.reviewError = apiErrorMessage(error);
    } finally {
      this.reviewSubmitting = false;
    }
  }

  async submitClaimsOfficerDecision(
    decision: 'approve' | 'close' | 'request_more_evidence' | 'refer_fraud'
  ): Promise<void> {
    if (
      !this.canReviewAsClaimsOfficer ||
      this.reviewSubmitting ||
      this.reviewReason.trim().length < 3
    ) {
      return;
    }
    const overrideAmount =
      decision === 'approve' ? this.parsedApprovedAmountOverride() : null;
    if (overrideAmount !== null) {
      if (Number.isNaN(overrideAmount) || overrideAmount <= 0) {
        this.reviewError = 'Adjusted approved amount must be greater than zero.';
        return;
      }
      const reportedAmount = this.assessment?.assessment_summary?.estimate.reported_amount;
      if (
        reportedAmount !== undefined &&
        reportedAmount !== null &&
        overrideAmount > reportedAmount
      ) {
        this.reviewError =
          'Adjusted approved amount cannot exceed the garage estimate total.';
        return;
      }
    }
    this.reviewSubmitting = true;
    this.reviewError = '';
    this.reviewMessage = '';
    try {
      this.assessment = await firstValueFrom(
        this.api.reviewClaimAssessment(
          this.claimId,
          decision,
          this.reviewReason.trim(),
          overrideAmount
        )
      );
      if (this.claim) {
        let nextStatus: Claim['status'] = 'under_review';
        if (decision === 'close') {
          nextStatus = 'rejected';
        } else if (decision === 'request_more_evidence') {
          nextStatus = 'action_required';
        } else if (decision === 'approve') {
          nextStatus =
            this.assessment.status === 'completed'
              ? 'approved'
              : this.assessment.status === 'needs_input'
                ? 'action_required'
                : 'under_review';
        }
        this.claim = {
          ...this.claim,
          status: nextStatus
        };
      }
      this.reviewReason = '';
      this.approvedAmountOverrideInput = '';
      this.reviewMessage =
        decision === 'refer_fraud'
          ? 'The claim was referred to the fraud investigator. It remains under review.'
          : decision === 'close'
            ? 'The claim was rejected after claims-officer review.'
            : decision === 'request_more_evidence'
              ? 'The customer has been asked to upload additional evidence.'
              : this.assessment.status === 'completed'
                ? 'The claim was approved and settlement was calculated.'
                : 'The decision was saved, but settlement needs further review.';
    } catch (error: unknown) {
      this.reviewError = apiErrorMessage(error);
    } finally {
      this.reviewSubmitting = false;
    }
  }

  async retryAssessment(): Promise<void> {
    if (!this.canRetryAssessment || this.retryingAssessment) {
      return;
    }
    this.retryingAssessment = true;
    this.reviewError = '';
    this.reviewMessage = '';
    try {
      this.assessment = await firstValueFrom(
        this.api.retryClaimAssessment(this.claimId)
      );
      this.claim = await firstValueFrom(this.api.getClaim(this.claimId));
      this.reviewMessage = 'Assessment restarted. The new result will appear here.';
    } catch (error: unknown) {
      this.reviewError = apiErrorMessage(error);
    } finally {
      this.retryingAssessment = false;
    }
  }

  reviewDecisionLabel(decision: AssessmentReviewDecision): string {
    const labels: Record<AssessmentReviewDecision, string> = {
      approve: 'Approved',
      request_more_evidence: 'More evidence requested',
      close: 'Closed',
      refer_fraud: 'Referred to fraud investigation',
      fraud_confirmed: 'Fraud confirmed',
      not_fraud: 'Fraud not confirmed'
    };
    return labels[decision];
  }

  aiRecommendationLabel(summary: ClaimAssessmentSummary): string {
    const labels: Record<string, string> = {
      auto_approval: 'Automated checks passed',
      claims_officer_review: 'Claims-officer review recommended',
      consider_fraud_referral: 'Consider fraud referral based on listed signals'
    };
    return labels[summary.ai_recommendation] ?? summary.ai_recommendation;
  }

  fraudComponentEntries(
    summary: ClaimAssessmentSummary
  ): { key: string; value: number; scoreInput: boolean }[] {
    return Object.entries(summary.fraud.components ?? {}).map(([key, value]) => ({
      key: key.replaceAll('_', ' '),
      value,
      scoreInput: [
        'claim_frequency',
        'anomaly_indicators',
        'corroborated_evidence_risk_floor'
      ].includes(key)
    }));
  }

  activeFraudComponents(
    summary: ClaimAssessmentSummary
  ): { key: string; value: number; scoreInput: boolean }[] {
    return this.fraudComponentEntries(summary).filter(
      (entry) => entry.scoreInput || entry.value > 0
    );
  }

  inactiveFraudComponents(
    summary: ClaimAssessmentSummary
  ): { key: string; value: number; scoreInput: boolean }[] {
    return this.fraudComponentEntries(summary).filter(
      (entry) => !entry.scoreInput && entry.value === 0
    );
  }

  shortClaimNumber(claimNumber: string): string {
    return claimNumber.length <= 14 ? claimNumber : claimNumber.slice(0, 12) + '…';
  }

  async deleteDraftClaim(): Promise<void> {
    if (!this.canEditDraft || this.deletingClaim) {
      return;
    }
    this.deletingClaim = true;
    this.errorMessage = '';
    try {
      await firstValueFrom(this.api.deleteClaim(this.claimId));
      void this.router.navigateByUrl('/claims');
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
      this.deletingClaim = false;
    }
  }

  private async loadPage(): Promise<void> {
    this.loading = true;
    this.errorMessage = '';
    try {
      const [claim, evidence] = await Promise.all([
        firstValueFrom(this.api.getClaim(this.claimId)),
        firstValueFrom(this.api.getEvidence(this.claimId))
      ]);
      this.claim = claim;
      this.evidence = evidence;
      this.loading = false;
      await this.loadImagePreviews();
      if (!this.isDraft) {
        await this.loadAssessment();
      }
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
      this.loading = false;
    }
  }

  private async reloadEvidence(): Promise<void> {
    try {
      this.evidence = await firstValueFrom(this.api.getEvidence(this.claimId));
      await this.loadImagePreviews();
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
    }
  }

  private async loadAssessment(): Promise<void> {
    this.assessmentLoading = true;
    this.assessmentError = '';
    try {
      this.assessment = await firstValueFrom(this.api.getClaimAssessment(this.claimId));
    } catch (error: unknown) {
      this.assessment = null;
      this.assessmentError = apiErrorMessage(error);
    } finally {
      this.assessmentLoading = false;
    }
  }

  private async loadImagePreviews(): Promise<void> {
    this.clearImagePreviews();
    for (const image of this.evidence.images) {
      try {
        const blob = await firstValueFrom(
          this.api.getImageContent(this.claimId, image.id)
        );
        const objectUrl = URL.createObjectURL(blob);
        this.imageObjectUrls.set(image.id, objectUrl);
        this.imagePreviews.set(
          image.id,
          this.sanitizer.bypassSecurityTrustUrl(objectUrl)
        );
      } catch {
        this.errorMessage = 'Some image previews could not be loaded. Try refreshing the claim.';
      }
    }
  }

  private addPendingFiles(target: PendingUpload[], files: File[]): void {
    for (const file of files) {
      target.push({
        file,
        previewUrl: file.type.startsWith('image/') ? URL.createObjectURL(file) : '',
        error: ''
      });
    }
  }

  private removePendingFile(target: PendingUpload[], index: number): void {
    if (index < 0 || index >= target.length) {
      return;
    }
    const [removed] = target.splice(index, 1);
    if (removed.previewUrl) {
      URL.revokeObjectURL(removed.previewUrl);
    }
  }

  private clearPending(target: PendingUpload[]): void {
    for (const pending of target) {
      if (pending.previewUrl) {
        URL.revokeObjectURL(pending.previewUrl);
      }
    }
    target.length = 0;
  }

  private clearImagePreviews(): void {
    for (const url of this.imageObjectUrls.values()) {
      URL.revokeObjectURL(url);
    }
    this.imageObjectUrls.clear();
    this.imagePreviews.clear();
  }

  private uploadMessageFor(
    uploadedCount: number,
    failedCount: number,
    fileType: string
  ): string {
    if (!uploadedCount) {
      return '';
    }
    const message = `${uploadedCount} ${fileType}${uploadedCount === 1 ? '' : 's'} uploaded.`;
    return failedCount ? `${message} Review the files with errors and try again.` : message;
  }
}
