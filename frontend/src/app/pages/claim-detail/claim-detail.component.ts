import {
  DatePipe,
  DecimalPipe,
  PercentPipe
} from '@angular/common';
import { Component, ElementRef, OnDestroy, OnInit, ViewChild, inject } from '@angular/core';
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
  AssessmentProgress,
  AssessmentProgressNode,
  AssessmentReviewDecision,
  Claim,
  ClaimAssessment,
  ClaimAssessmentSummary,
  ClaimEvidence,
  CopilotMessage,
  CopilotTurnItem,
  DocumentEvidence,
  DocumentType,
  ImageEvidence
} from '../../core/models';

interface PendingUpload {
  file: File;
  previewUrl: string;
  error: string;
  captureSource?: 'live_camera' | 'gallery_upload';
}

export interface PipelineStageView {
  id: string;
  title: string;
  subtitle: string;
  status: 'queued' | 'running' | 'done' | 'skipped' | 'failed';
  latencyMs: number | null;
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
  draggingImages = false;
  draggingDocuments = false;
  liveProgress: AssessmentProgress | null = null;
  liveElapsedSeconds = 0;
  lineFilter: 'all' | 'flagged' | 'within' | 'unpriced' = 'all';
  downloadingAdvice = false;
  copilotMessages: CopilotMessage[] = [];
  copilotInput = '';
  copilotLoading = false;
  copilotError = '';
  readonly copilotPrompts: string[] = [
    'Summarize discrepancies and applicable IMT clauses',
    'What is a safe payout excluding unconfirmed estimate parts?',
    'Draft a polite customer clarification request'
  ];
  @ViewChild('cameraVideo') cameraVideoRef?: ElementRef<HTMLVideoElement>;
  cameraOpen = false;
  cameraError = '';
  private cameraStream: MediaStream | null = null;
  private previewObjectUrl: string | null = null;
  private journeyTimer: number | null = null;
  private progressPollTimer: number | null = null;
  private elapsedTimer: number | null = null;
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
    this.stopLiveProgressPolling();
    this.closeCameraCapture();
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
    if (
      (role !== 'claims_officer' && role !== 'admin') ||
      this.claim?.status !== 'under_review' ||
      assessment === null
    ) {
      return false;
    }
    if (
      assessment.route === null &&
      (assessment.status === 'failed' || assessment.status === 'failed_validation')
    ) {
      return true;
    }
    if (assessment.status === 'review_required' && assessment.assessment_summary) {
      const s = assessment.assessment_summary;
      return [s.policy?.status, s.damage?.status, s.estimate?.status, s.fraud?.status, s.investigation?.status].some(
        (st) => st === 'failed' || st === 'degraded'
      );
    }
    return false;
  }

  get canSubmitClaimsOfficerDecision(): boolean {
    return this.canReviewAsClaimsOfficer && this.reviewReason.trim().length >= 3;
  }

  get approvalBlockingReasons(): string[] {
    const summary = this.assessment?.assessment_summary;
    const eligibility = summary?.fraud.approval_eligibility;
    if (
      eligibility?.status === 'blocked' &&
      this.assessment?.route !== 'fraud_cleared_review'
    ) {
      return eligibility.blocking_reasons ?? [];
    }
    return [];
  }

  get canApproveClaim(): boolean {
    const summary = this.assessment?.assessment_summary;
    const inputsValid =
      summary?.policy.status === 'succeeded' &&
      summary.policy.eligible === true &&
      summary.estimate.status === 'succeeded' &&
      summary.estimate.reported_amount !== undefined &&
      summary.estimate.reported_amount !== null;
    if (!inputsValid) {
      return false;
    }
    return this.approvalBlockingReasons.length === 0;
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
    this.addPendingFiles(this.pendingImages, Array.from(input.files ?? []), 'gallery_upload');
    input.value = '';
  }

  onLiveCameraFileSelection(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.addPendingFiles(this.pendingImages, Array.from(input.files ?? []), 'live_camera');
    input.value = '';
  }

  async openCameraCapture(): Promise<void> {
    this.cameraError = '';
    if (!navigator.mediaDevices?.getUserMedia) {
      this.cameraError = 'Live camera stream is unavailable in this browser; use Mobile Camera Capture or Choose photos.';
      return;
    }
    this.closeCameraCapture();
    this.cameraOpen = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'environment' }
      });
      this.cameraStream = stream;
      window.setTimeout(() => {
        const video = this.cameraVideoRef?.nativeElement;
        if (video) {
          video.srcObject = stream;
          void video.play();
        }
      }, 0);
    } catch {
      this.cameraOpen = false;
      this.cameraError = 'Camera access was denied or no camera device was found.';
    }
  }

  captureLivePhoto(): void {
    const video = this.cameraVideoRef?.nativeElement;
    if (!video || !video.videoWidth || !video.videoHeight) {
      this.cameraError = 'Camera preview is still warming up. Try again in a moment.';
      return;
    }
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      return;
    }
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          return;
        }
        const file = new File([blob], `live-capture-${Date.now()}.jpg`, { type: 'image/jpeg' });
        this.addPendingFiles(this.pendingImages, [file], 'live_camera');
        this.closeCameraCapture();
      },
      'image/jpeg',
      0.92
    );
  }

  closeCameraCapture(): void {
    if (this.cameraStream) {
      for (const track of this.cameraStream.getTracks()) {
        track.stop();
      }
      this.cameraStream = null;
    }
    this.cameraOpen = false;
  }

  onDocumentSelection(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.addPendingFiles(this.pendingDocuments, Array.from(input.files ?? []));
    input.value = '';
  }

  onImageDrop(event: DragEvent): void {
    event.preventDefault();
    this.draggingImages = false;
    if (!this.canUploadEvidence || this.uploading) {
      return;
    }
    const files = Array.from(event.dataTransfer?.files ?? []).filter((f) =>
      ['image/jpeg', 'image/png', 'image/webp'].includes(f.type)
    );
    if (files.length) {
      this.addPendingFiles(this.pendingImages, files);
    }
  }

  onDocumentDrop(event: DragEvent): void {
    event.preventDefault();
    this.draggingDocuments = false;
    if (!this.canUploadEvidence || this.uploading) {
      return;
    }
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length) {
      this.addPendingFiles(this.pendingDocuments, files);
    }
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
        await firstValueFrom(
          this.api.uploadImage(this.claimId, pending.file, pending.captureSource ?? 'gallery_upload')
        );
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
    this.startLiveProgressPolling();
    try {
      this.claim = await firstValueFrom(this.api.submitClaim(this.claimId));
      if (this.claim.status === 'processing') {
        await this.waitForBackgroundCompletion();
      }
      this.claim = await firstValueFrom(this.api.getClaim(this.claimId));
      await Promise.all([this.loadAssessment(), this.reloadEvidence(), this.loadProgressOnce()]);
      this.startJourneyPolling();
    } catch (error: unknown) {
      const message = apiErrorMessage(error);
      await this.loadPage();
      this.errorMessage = message;
    } finally {
      this.stopLiveProgressPolling();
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
    this.startLiveProgressPolling();
    try {
      this.claim = await firstValueFrom(this.api.resubmitClaim(this.claimId));
      if (this.claim.status === 'processing') {
        await this.waitForBackgroundCompletion();
      }
      this.claim = await firstValueFrom(this.api.getClaim(this.claimId));
      await Promise.all([this.loadAssessment(), this.reloadEvidence(), this.loadProgressOnce()]);
      this.startJourneyPolling();
      this.uploadMessage = 'Additional evidence submitted. Your claim has been reassessed.';
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
    } finally {
      this.stopLiveProgressPolling();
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
    this.startLiveProgressPolling();
    try {
      this.assessment = await firstValueFrom(
        this.api.retryClaimAssessment(this.claimId)
      );
      if (this.assessment.status === 'running') {
        await this.waitForBackgroundCompletion();
      }
      this.claim = await firstValueFrom(this.api.getClaim(this.claimId));
      await this.loadAssessment();
      await this.loadProgressOnce();
      this.reviewMessage = 'Assessment restarted. The new result will appear here.';
    } catch (error: unknown) {
      this.reviewError = apiErrorMessage(error);
    } finally {
      this.stopLiveProgressPolling();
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

  get isAssessingLive(): boolean {
    return this.submitting || this.resubmitting || this.retryingAssessment;
  }

  get canUseCopilot(): boolean {
    return !this.isCustomer && Boolean(this.assessment);
  }

  setCopilotInput(event: Event): void {
    this.copilotInput = (event.target as HTMLInputElement).value;
  }

  async askCopilot(prefill?: string): Promise<void> {
    const question = (prefill ?? this.copilotInput).trim();
    if (!this.canUseCopilot || this.copilotLoading || question.length < 3) {
      return;
    }
    if (!prefill) {
      this.copilotInput = '';
    }
    this.copilotError = '';
    const history: CopilotTurnItem[] = this.copilotMessages.slice(-6).map((msg) => ({
      role: msg.role,
      content: msg.content.slice(0, 5000)
    }));
    this.copilotMessages.push({ role: 'user', content: question });
    this.copilotLoading = true;
    try {
      const response = await firstValueFrom(
        this.api.askCaseCopilot(this.claimId, question, history)
      );
      this.copilotMessages.push({
        role: 'assistant',
        content: response.answer,
        cited_clauses: response.cited_clauses,
        suggested_override_amount: response.suggested_override_amount,
        tool_trace: response.tool_trace,
        mode: response.mode
      });
    } catch (error: unknown) {
      this.copilotMessages.pop();
      if (!prefill && !this.copilotInput) {
        this.copilotInput = question;
      }
      this.copilotError = apiErrorMessage(error);
    } finally {
      this.copilotLoading = false;
    }
  }

  applySuggestedOverride(amount: number): void {
    this.approvedAmountOverrideInput = String(amount);
  }

  async downloadSettlementAdvice(): Promise<void> {
    if (!this.claim || this.downloadingAdvice) {
      return;
    }
    this.downloadingAdvice = true;
    this.errorMessage = '';
    try {
      const blob = await firstValueFrom(this.api.downloadSettlementAdvicePdf(this.claimId));
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `${this.claim.claim_number}-settlement-advice.pdf`;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error: unknown) {
      this.errorMessage = apiErrorMessage(error);
    } finally {
      this.downloadingAdvice = false;
    }
  }

  get customerStepperIndex(): number {
    const status = this.claim?.status;
    if (status === 'approved' || status === 'rejected' || status === 'fraud_confirmed') {
      return 4;
    }
    if (status === 'under_review' || status === 'action_required') {
      return 3;
    }
    if (this.assessment) {
      return 2;
    }
    return 1;
  }

  get pipelineStages(): PipelineStageView[] {
    const nodes = new Map<string, AssessmentProgressNode>();
    for (const item of this.liveProgress?.nodes ?? []) {
      nodes.set(item.node_name, item);
    }
    const assessmentDone = Boolean(this.assessment) && !this.isAssessingLive;
    const isRunningNow = this.isAssessingLive;

    const specs: Array<{ id: string; title: string; subtitle: string; keys: string[]; parallelGroup?: number }> = [
      {
        id: 'intake',
        title: 'Incident & Intake Triage',
        subtitle: 'Normalizes accident type & dates',
        keys: ['claim_intake'],
        parallelGroup: 1
      },
      {
        id: 'policy',
        title: 'Insurer Policy Check',
        subtitle: 'Verifies live registry & exclusions',
        keys: ['policy_verification'],
        parallelGroup: 1
      },
      {
        id: 'damage',
        title: 'Vision Damage Analysis',
        subtitle: 'Detects vehicle class, plate & parts',
        keys: ['damage_assessment'],
        parallelGroup: 1
      },
      {
        id: 'estimate',
        title: 'Estimate OCR & Catalog',
        subtitle: 'Extracts lines & matches OEM benchmarks',
        keys: ['estimate_extraction', 'market_repair_estimation', 'estimate_validation'],
        parallelGroup: 1
      },
      {
        id: 'history_fraud',
        title: 'History, Hash & Risk',
        subtitle: 'dHash, repeat-parts & deterministic scoring',
        keys: ['claim_history', 'fraud_analysis', 'fraud_scoring'],
        parallelGroup: 2
      },
      {
        id: 'investigator',
        title: 'ReAct AI Investigator',
        subtitle: 'Tool-calling check on flagged anomalies',
        keys: ['claim_investigator'],
        parallelGroup: 3
      }
    ];

    const anyPhase1Done = ['claim_intake', 'policy_verification', 'estimate_extraction', 'claim_history'].some((k) =>
      nodes.has(k)
    );

    return specs.map((spec) => {
      const matched = spec.keys.map((k) => nodes.get(k)).filter((v): v is AssessmentProgressNode => Boolean(v));
      if (matched.length) {
        const failed = matched.some((m) => m.status === 'failed');
        const terminalKey = spec.keys[spec.keys.length - 1];
        const allFound = nodes.has(terminalKey) || spec.keys.every((k) => nodes.has(k));
        const totalMs = matched.reduce((acc, item) => acc + (item.latency_ms ?? 0), 0);
        return {
          id: spec.id,
          title: spec.title,
          subtitle: spec.subtitle,
          status: failed ? 'failed' : allFound ? 'done' : 'running',
          latencyMs: totalMs > 0 ? totalMs : null
        };
      }
      if (assessmentDone) {
        if (spec.id === 'investigator') {
          const invStatus = this.assessment?.assessment_summary?.investigation?.status;
          if (!invStatus || invStatus === 'not_run') {
            return { id: spec.id, title: spec.title, subtitle: 'Skipped on clean low-risk claim', status: 'skipped', latencyMs: null };
          }
        }
        return { id: spec.id, title: spec.title, subtitle: spec.subtitle, status: 'done', latencyMs: null };
      }
      if (isRunningNow) {
        const activeGroup1 = spec.parallelGroup === 1;
        const activeGroup2 = spec.parallelGroup === 2 && anyPhase1Done;
        return {
          id: spec.id,
          title: spec.title,
          subtitle: spec.subtitle,
          status: activeGroup1 || activeGroup2 ? 'running' : 'queued',
          latencyMs: null
        };
      }
      return { id: spec.id, title: spec.title, subtitle: spec.subtitle, status: 'queued', latencyMs: null };
    });
  }

  get pipelineCompletedCount(): number {
    return this.pipelineStages.filter((s) => s.status === 'done' || s.status === 'skipped').length;
  }

  get pipelineProgressPercent(): number {
    const total = this.pipelineStages.length;
    if (!total) {
      return 0;
    }
    return Math.round((this.pipelineCompletedCount / total) * 100);
  }

  riskGaugeDashOffset(score: number | null | undefined): number {
    const circumference = 2 * Math.PI * 36;
    const clamped = Math.max(0, Math.min(100, score ?? 0));
    return circumference * (1 - clamped / 100);
  }

  riskGaugeColor(score: number | null | undefined): string {
    if (score === null || score === undefined) {
      return '#64748b';
    }
    if (score > 70) {
      return '#dc2626';
    }
    if (score >= 30) {
      return '#d97706';
    }
    return '#15803d';
  }

  ctlRatioPercent(summary: ClaimAssessmentSummary): number | null {
    const reported = summary.estimate.reported_amount;
    const idv = summary.policy.insured_declared_value;
    if (reported === undefined || reported === null || !idv || idv <= 0) {
      return null;
    }
    return Math.min(100, Math.round((reported / idv) * 100));
  }

  confirmedDamageParts(summary: ClaimAssessmentSummary): string[] {
    const detected = summary.damage.damaged_parts ?? [];
    const notOnEstimate = new Set(summary.estimate.image_parts_not_on_estimate ?? []);
    return detected.filter((part) => !notOnEstimate.has(part));
  }

  setLineFilter(filter: 'all' | 'flagged' | 'within' | 'unpriced'): void {
    this.lineFilter = filter;
  }

  filteredLineComparisons(summary: ClaimAssessmentSummary) {
    const lines = summary.estimate.line_comparisons ?? [];
    if (this.lineFilter === 'flagged') {
      return lines.filter((l) => l.status === 'above' || l.status === 'below');
    }
    if (this.lineFilter === 'within') {
      return lines.filter((l) => l.status === 'within');
    }
    if (this.lineFilter === 'unpriced') {
      return lines.filter((l) => l.status === 'unpriced' || l.status === 'not_benchmarked');
    }
    return lines;
  }

  lineRangePercent(line: { line_total: number; expected_min: number | null; expected_max: number | null }): number | null {
    if (line.expected_max === null || line.expected_max <= 0) {
      return null;
    }
    const ceiling = Math.max(line.expected_max * 1.4, line.line_total);
    return Math.min(100, Math.max(4, Math.round((line.line_total / ceiling) * 100)));
  }

  liveSettlementPreview(summary: ClaimAssessmentSummary): {
    repairBasis: number;
    deductible: number;
    estimatedPayout: number;
    isOverride: boolean;
  } | null {
    const reported = summary.estimate.reported_amount;
    const limit = summary.policy.coverage_limit;
    const deductible = summary.policy.deductible ?? 0;
    if (reported === undefined || reported === null || limit === undefined) {
      return null;
    }
    const override = this.parsedApprovedAmountOverride();
    const useOverride = override !== null && !Number.isNaN(override) && override > 0;
    const repairBasis = useOverride ? override : reported;
    const estimatedPayout = Math.max(0, Math.min(repairBasis, limit) - deductible);
    return {
      repairBasis,
      deductible,
      estimatedPayout,
      isOverride: useOverride
    };
  }

  private startLiveProgressPolling(): void {
    this.stopLiveProgressPolling();
    this.liveElapsedSeconds = 0;
    this.liveProgress = { claim_id: this.claimId, run_id: null, workflow_status: 'running', nodes: [] };
    this.elapsedTimer = window.setInterval(() => {
      this.liveElapsedSeconds += 1;
    }, 1000);
    if (typeof this.api.getClaimAssessmentProgress !== 'function') {
      return;
    }
    void this.loadProgressOnce();
    this.progressPollTimer = window.setInterval(() => {
      void this.loadProgressOnce();
    }, 850);
  }

  private stopLiveProgressPolling(): void {
    if (this.progressPollTimer !== null) {
      window.clearInterval(this.progressPollTimer);
      this.progressPollTimer = null;
    }
    if (this.elapsedTimer !== null) {
      window.clearInterval(this.elapsedTimer);
      this.elapsedTimer = null;
    }
  }

  private async loadProgressOnce(): Promise<void> {
    if (typeof this.api.getClaimAssessmentProgress !== 'function') {
      return;
    }
    try {
      this.liveProgress = await firstValueFrom(this.api.getClaimAssessmentProgress(this.claimId));
    } catch {
      // Progress polling is strictly best-effort UI feedback.
    }
  }

  private async waitForBackgroundCompletion(): Promise<void> {
    if (typeof this.api.getClaimAssessmentProgress !== 'function') {
      return;
    }
    const deadline = Date.now() + 120_000;
    while (Date.now() < deadline) {
      await new Promise<void>((resolve) => window.setTimeout(resolve, 650));
      await this.loadProgressOnce();
      const status = this.liveProgress?.workflow_status;
      if (status && status !== 'running') {
        return;
      }
    }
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
        if (this.claim.status === 'processing') {
          this.submitting = true;
          this.startLiveProgressPolling();
          try {
            await this.waitForBackgroundCompletion();
            this.claim = await firstValueFrom(this.api.getClaim(this.claimId));
          } finally {
            this.stopLiveProgressPolling();
            this.submitting = false;
          }
        }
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
      await this.loadProgressOnce();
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

  private addPendingFiles(
    target: PendingUpload[],
    files: File[],
    captureSource: 'live_camera' | 'gallery_upload' = 'gallery_upload'
  ): void {
    for (const file of files) {
      target.push({
        file,
        previewUrl: file.type.startsWith('image/') ? URL.createObjectURL(file) : '',
        error: '',
        captureSource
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
