export interface AccessTokenResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface UserProfile {
  id: number;
  email: string;
  role: 'customer' | 'claims_officer' | 'fraud_investigator' | 'admin';
  created_at: string;
}

export interface ExtractedPolicyFacts {
  policy_number: string | null;
  insurer_name: string | null;
  insured_name: string | null;
  vehicle_registration: string | null;
  vehicle_make: string | null;
  vehicle_model: string | null;
  vehicle_variant: string | null;
  vehicle_year: number | null;
  fuel_type: string | null;
  policy_issue_date: string | null;
  start_date: string | null;
  end_date: string | null;
  status: string | null;
  coverage_type: string | null;
  coverage_limit: number | null;
  deductible: number | null;
  zero_depreciation: boolean | null;
  insured_declared_value: number | null;
  ncb_percentage: number | null;
  add_ons: string[];
}

export interface PolicyExtractionResponse {
  document_id: number;
  parse_status: string;
  extraction_status: string;
  extraction_method: 'text' | 'vision_ocr';
  confidence: number | null;
  supported_vehicle: boolean;
  extracted_policy: ExtractedPolicyFacts;
  missing_fields: string[];
  warnings: string[];
}

export type ClaimStatus =
  | 'draft'
  | 'processing'
  | 'under_review'
  | 'action_required'
  | 'approved'
  | 'rejected'
  | 'fraud_confirmed'
  | 'submitted';

export interface Claim {
  id: number;
  claim_number: string;
  customer_id: number;
  policy_id: number;
  policy_number: string;
  policy: ClaimPolicySummary;
  status: ClaimStatus;
  incident_at: string | null;
  description: string;
  reported_repair_amount: number | null;
  created_at: string;
  updated_at: string;
}

export interface ClaimPolicySummary {
  vehicle_registration: string;
  vehicle_make: string;
  vehicle_model: string;
  vehicle_year: number;
  status: string;
  coverage_type: string;
  start_date: string;
  end_date: string;
  coverage_limit: number;
  deductible: number;
  zero_dep: boolean;
}

export interface ClaimPage {
  items: Claim[];
  total: number;
  limit: number;
  offset: number;
}

export interface ReviewQueueItem {
  claim_id: number;
  claim_number: string;
  policy_number: string;
  claim_status: ClaimStatus;
  workflow_status: AssessmentStatus | null;
  route: AssessmentRoute | null;
  fraud_score: number | null;
  recommended_payout: number | null;
  route_reasons: string[];
  is_actionable: boolean;
  last_decision: string | null;
  last_reviewed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ReviewQueuePage {
  items: ReviewQueueItem[];
  total: number;
  actionable_total: number;
  handled_total: number;
  all_total: number;
  auto_approved_total?: number;
  limit: number;
  offset: number;
}

export type ReviewQueueBucket = 'actionable' | 'handled' | 'auto_approved' | 'all';

export interface ClaimCreateRequest {
  policy_number: string;
  incident_at: string | null;
  description: string;
  reported_repair_amount: number | null;
}

export interface Policy {
  id: number;
  policy_number: string;
  vehicle_registration: string;
  vehicle_make: string;
  vehicle_model: string;
  vehicle_year: number;
  status: string;
  coverage_type: string;
  start_date: string;
  end_date: string;
  coverage_limit: number;
  deductible: number;
  zero_dep: boolean;
}

export interface DemoVehicleProfile {
  profile_id: string;
  vehicle_registration: string;
  vehicle_make: string;
  vehicle_model: string;
  vehicle_year: number;
}

export type DocumentType = 'garage_estimate' | 'other';

export interface ImageEvidence {
  id: number;
  mime_type: string;
  sha256: string;
  size_bytes: number;
  quality_status: string;
  created_at: string;
}

export interface DocumentEvidence {
  id: number;
  document_type: DocumentType;
  mime_type: string;
  sha256: string;
  size_bytes: number;
  parse_status: string;
  created_at: string;
}

export interface ClaimEvidence {
  images: ImageEvidence[];
  documents: DocumentEvidence[];
}

export type AssessmentStatus =
  | 'running'
  | 'review_required'
  | 'fraud_confirmed'
  | 'completed'
  | 'needs_input'
  | 'failed_validation'
  | 'failed'
  | 'closed';

export type AssessmentRoute =
  | 'auto_approve'
  | 'manual_review'
  | 'fraud_investigation'
  | 'fraud_cleared_review'
  | 'reviewer_approved';

export type AssessmentReviewDecision =
  | 'approve'
  | 'request_more_evidence'
  | 'close'
  | 'refer_fraud'
  | 'fraud_confirmed'
  | 'not_fraud';

export interface ClaimAssessmentSummary {
  ai_recommendation: string;
  current_route: AssessmentRoute | null;
  claim_intake: {
    status: string;
    accident_type?: string;
    normalized_description?: string;
  };
  policy: {
    status: string;
    eligible?: boolean;
    verification_status?: string | null;
    coverage_type?: string;
    coverage_limit?: number;
    deductible?: number;
    zero_depreciation?: boolean;
    behavior_flags?: string[];
    coverage_summary?: string;
    summary_status?: 'succeeded' | 'fallback';
    summary_warning?: string;
  };
  damage: {
    status: string;
    damaged_parts?: string[];
    severity?: string;
    confidence?: number;
    impact_zones?: string[];
    observed_vehicle_class?: string;
    image_quality?: string;
  };
  claim_history: {
    status: string;
    prior_claim_count?: number;
    prior_fraud_confirmed_count?: number;
    reused_evidence_matches?: Array<{
      claim_id: number;
      claim_number: string;
      kind: string;
    }>;
  };
  estimate: {
    status: string;
    comparison_status?: string;
    reported_amount?: number;
    variance_score?: number | null;
    comparison_note?: string;
    market_range_position?: string;
    evidence_coverage?: number;
    unbenchmarked_categories?: string[];
    unmatched_parts?: string[];
    unmatched_estimate_lines?: string[];
    estimate_parts_not_image_confirmed?: string[];
    image_parts_not_on_estimate?: string[];
    image_comparison_status?: 'available' | 'unavailable';
    uncovered_market_scopes?: string[];
    line_comparisons?: Array<{
      line_number: number;
      description: string;
      category: string;
      line_total: number;
      status: 'within' | 'below' | 'above' | 'unpriced' | 'not_benchmarked';
      expected_min: number | null;
      expected_max: number | null;
      source_ids: string[];
    }>;
    document_vehicle_conflict?: {
      document_vehicle: string;
      insured_vehicle: string;
      mismatched_fields: string[];
    } | null;
    vehicle_class_conflict?: {
      observed_vehicle_class: string;
      expected_vehicle_class: string;
    } | null;
    timeline_conflicts?: Array<{
      code: string;
      message: string;
    }>;
    estimate_date?: string | null;
    document_incident_date?: string | null;
    partial_reference_overrun?: number | null;
    summary?: string;
  };
  fraud: {
    status: string;
    score?: number;
    category?: string;
    components?: Record<string, number>;
    anomaly_indicators?: string[];
    evidence_risk_signals?: string[];
    analysis_summary?: string | null;
    score_note: string;
  };
  warnings: Array<{ node: string | null; code: string | null; message: string | null }>;
  errors: Array<{ node: string | null; code: string | null; message: string | null }>;
}

export interface ReviewHistoryItem {
  id: number;
  sequence: number;
  reviewer_role: string;
  decision: AssessmentReviewDecision;
  comment: string;
  created_at: string;
}

export interface ClaimTimelineEvent {
  id: number;
  event_type: string;
  title: string;
  message: string;
  created_at: string;
}

export interface SettlementSummary {
  status: string;
  currency: string;
  reported_amount: number | null;
  approved_amount: number | null;
  coverage_limit: number | null;
  deductible: number | null;
  recommended_payout: number | null;
  rule_version: string | null;
  parts_depreciation?: number | null;
  zero_depreciation_applied?: boolean | null;
  settlement_notes?: string | null;
}

export interface ClaimAssessment {
  run_id: string;
  claim_id: number;
  status: AssessmentStatus;
  route: AssessmentRoute | null;
  fraud_score: number | null;
  recommended_payout: number | null;
  route_reasons: string[];
  error_code: string | null;
  assessment_summary: ClaimAssessmentSummary | null;
  estimate_extraction: EstimateExtraction | null;
  market_estimate: MarketEstimate | null;
  settlement: SettlementSummary | null;
  timeline_events: ClaimTimelineEvent[];
  evidence_request_message: string | null;
  review_history: ReviewHistoryItem[];
  evidence_request_open: boolean;
  can_resubmit: boolean;
  created_at: string;
  updated_at: string;
}

export interface MarketEstimateSource {
  source_id: string;
  scope: string;
  title: string;
  url: string | null;
  query: string;
  excerpt: string;
  retrieved_at: string;
  published_date: string | null;
  price_basis: string | null;
  unit: string | null;
  reference_origin?: string;
}

export interface MarketEstimate {
  status: string;
  minimum_total: number | null;
  maximum_total: number | null;
  evidence_coverage: number | null;
  range_position: string | null;
  cost_breakdown: Record<string, { minimum: number; maximum: number }> | null;
  sources: MarketEstimateSource[];
  notes: string | null;
}

export interface EstimateLineItem {
  line_number: number;
  description: string;
  category: string;
  normalized_part_key: string | null;
  quantity: number | null;
  unit_amount: number | null;
  line_total: number;
  confidence: number | null;
  source_page: number | null;
}

export interface EstimateExtraction {
  status: string;
  extraction_method: string;
  currency: string | null;
  reported_total: number | null;
  extracted_total: number | null;
  confidence: number | null;
  error_code: string | null;
  line_items: EstimateLineItem[];
}
