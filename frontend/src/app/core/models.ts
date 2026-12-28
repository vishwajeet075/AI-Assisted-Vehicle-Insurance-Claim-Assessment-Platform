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
  insurer_name?: string | null;
  verification_status?: string | null;
  open_claim_count?: number;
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
  insurer_name?: string | null;
  verification_status?: string | null;
  open_claim_count?: number;
}

export interface DemoVehicleProfile {
  profile_id: string;
  vehicle_registration: string;
  vehicle_make: string;
  vehicle_model: string;
  vehicle_year: number;
}

export type DocumentType = 'garage_estimate' | 'other';

export interface EvidenceForensicsMetadata {
  kind?: string;
  capture_source?: 'live_camera' | 'gallery_upload' | string;
  camera_make?: string | null;
  camera_model?: string | null;
  software?: string | null;
  captured_at?: string | null;
  captured_date?: string | null;
  has_exif?: boolean;
  has_hardware_provenance?: boolean;
  c2pa_present?: boolean;
  ai_provenance_marker?: string | null;
  has_gps?: boolean;
  gps_coordinates?: { lat: number; lon: number } | null;
  creator?: string | null;
  producer?: string | null;
  creation_date?: string | null;
  mod_date?: string | null;
  page_count?: number | null;
  flags?: string[];
}

export interface ClaimEvidenceForensics {
  status: string;
  images: Array<EvidenceForensicsMetadata & { evidence_id: number }>;
  documents: Array<EvidenceForensicsMetadata & { evidence_id: number; document_type?: string }>;
  forensics_flags: string[];
  tamper_signals: string[];
  has_live_or_hardware_provenance?: boolean;
  unverified_gallery_upload?: boolean;
  warnings: string[];
}

export interface ImageEvidence {
  id: number;
  mime_type: string;
  sha256: string;
  size_bytes: number;
  quality_status: string;
  forensics_metadata?: EvidenceForensicsMetadata | null;
  created_at: string;
}

export interface DocumentEvidence {
  id: number;
  document_type: DocumentType;
  mime_type: string;
  sha256: string;
  size_bytes: number;
  parse_status: string;
  forensics_metadata?: EvidenceForensicsMetadata | null;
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
    insured_declared_value?: number | null;
    add_ons?: string[];
    insurer_clearance_flags?: string[];
    insurer_reference_id?: string | null;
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
    observed_registration?: string | null;
    photo_authenticity?: 'natural_photo' | 'suspected_synthetic_or_ai' | 'screen_recapture' | 'uncertain';
    authenticity_cues?: string[];
  };
  claim_history: {
    status: string;
    prior_claim_count?: number;
    prior_fraud_confirmed_count?: number;
    same_policy_prior_claim_count?: number;
    other_vehicles_prior_claim_count?: number;
    same_policy_open_claims?: Array<{
      claim_id: number;
      claim_number: string;
      status: string;
    }>;
    same_incident_date_claims?: Array<{
      claim_id: number;
      claim_number: string;
      status: string;
    }>;
    reused_evidence_matches?: Array<{
      claim_id: number;
      claim_number: string;
      kind: string;
    }>;
    perceptually_similar_evidence?: Array<{
      claim_id: number;
      claim_number: string;
      distance?: number;
      hamming_distance?: number;
    }>;
    cross_account_vehicle_claims?: Array<{
      claim_id: number;
      claim_number: string;
      status: string;
    }>;
    prior_claimed_parts?: Array<{
      part_key: string;
      claim_id: number;
      claim_number: string;
      days_ago: number;
    }>;
    evidence_forensics?: ClaimEvidenceForensics;
  };
  estimate: {
    status: string;
    comparison_status?: string;
    reported_amount?: number;
    variance_score?: number | null;
    midpoint_deviation_pct?: number | null;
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
    tax_validation?: {
      status?: string;
      tax_total?: number;
      subtotal?: number;
      tax_ratio?: number;
      note?: string;
    } | null;
    constructive_total_loss_risk?: boolean;
    policy_exclusion_warnings?: string[];
    cited_policy_clauses?: Array<{
      clause_id: string;
      title: string;
      category: string;
      excerpt: string;
      relevance_score: number;
      matched_terms: string[];
      applicability_note: string;
    }>;
    garage_verification?: {
      status: string;
      garage_name?: string | null;
      partner_id?: string | null;
      matched_partner?: string | null;
      city?: string | null;
      gstin_detected?: string | null;
      note?: string;
    };
    evidence_reconciliation?: {
      visual_appearance: string;
      metadata_provenance: string;
      duplicate_image_match: string;
      vehicle_identity_status: string;
      overall_authenticity: string;
      reconciled_summary: string;
    };
    document_vehicle_conflict?: {
      document_vehicle: string;
      insured_vehicle: string;
      mismatched_fields: string[];
    } | null;
    vehicle_class_conflict?: {
      observed_vehicle_class: string;
      expected_vehicle_class: string;
    } | null;
    vehicle_registration_conflict?: {
      observed_registration: string;
      insured_registration: string;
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
    base_score?: number;
    risk_floor?: number;
    category?: string;
    components?: Record<string, number>;
    anomaly_indicators?: string[];
    evidence_risk_signals?: string[];
    risk_floor_triggers?: string[];
    approval_eligibility?: {
      status: string;
      blocking_reasons: string[];
    };
    analysis_summary?: string | null;
    score_note: string;
  };
  investigation?: {
    status: string;
    triggered_by?: string[];
    executive_brief?: string;
    key_findings?: string[];
    recommended_actions?: string[];
    tool_trace?: Array<{
      step: number;
      tool: string;
      observation: string;
    }>;
  };
  settlement?: {
    status: string;
    parts_depreciation?: number;
    zero_depreciation_applied?: boolean;
    approved_amount_override?: number;
    settlement_notes?: string;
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
  excluded_consumables?: number | null;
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

export interface AssessmentProgressNode {
  node_name: string;
  status: string;
  latency_ms: number | null;
  completed_at: string | null;
}

export interface AssessmentProgress {
  claim_id: number;
  run_id: string | null;
  workflow_status: string;
  nodes: AssessmentProgressNode[];
}

export interface AnalyticsKPIs {
  total_claims: number;
  draft_claims: number;
  total_runs: number;
  auto_approved_count: number;
  stp_rate_pct: number;
  manual_review_count: number;
  fraud_investigation_count: number;
  reviewer_approved_count: number;
  approved_claims_count: number;
  rejected_claims_count: number;
  fraud_confirmed_count: number;
  under_review_count: number;
  avg_fraud_score: number | null;
  avg_turnaround_ms: number | null;
}

export interface FinancialTelemetry {
  total_claimed_estimate: number;
  total_approved_repair_amount: number;
  total_recommended_payout: number;
  total_savings_amount: number;
  settled_claims_count: number;
  ctl_flagged_count: number;
}

export interface AnalyticsCountMetric {
  key: string;
  label: string;
  count: number;
}

export interface AgentTelemetryItem {
  node_name: string;
  model_name: string;
  run_count: number;
  success_count: number;
  failed_count: number;
  success_rate_pct: number;
  avg_latency_ms: number | null;
  p95_latency_ms: number | null;
  max_latency_ms: number | null;
  last_error_code: string | null;
}

export interface AIHealthTelemetry {
  avg_evidence_coverage_pct: number | null;
  investigator_invoked_count: number;
  investigator_skipped_count: number;
  policy_fallback_count: number;
  reused_evidence_hits: number;
  perceptual_duplicate_hits: number;
  forensics_anomaly_hits?: number;
  synthetic_or_spoofed_media_hits?: number;
}

export interface VehicleFleetMetric {
  vehicle_label: string;
  claim_count: number;
  avg_reported_amount: number | null;
  avg_fraud_score: number | null;
}

export interface RecentPipelineRunItem {
  claim_id: number;
  claim_number: string;
  vehicle_label: string;
  route: string | null;
  workflow_status: string;
  fraud_score: number | null;
  reported_amount: number | null;
  recommended_payout: number | null;
  total_latency_ms: number | null;
  investigator_ran: boolean;
  created_at: string;
}

export interface CopilotTurnItem {
  role: 'user' | 'assistant';
  content: string;
}

export interface CopilotMessage extends CopilotTurnItem {
  cited_clauses?: string[];
  suggested_override_amount?: number | null;
  tool_trace?: Array<{ step: number; tool: string; observation: string }>;
  mode?: string;
}

export interface CaseCopilotResponse {
  claim_id: number;
  mode: 'react' | 'deterministic_fallback';
  answer: string;
  cited_clauses: string[];
  suggested_override_amount: number | null;
  tool_trace: Array<{ step: number; tool: string; observation: string }>;
}

export interface AnalyticsOverview {
  window_days: number | null;
  generated_at: string;
  kpis: AnalyticsKPIs;
  financials: FinancialTelemetry;
  route_breakdown: AnalyticsCountMetric[];
  risk_distribution: AnalyticsCountMetric[];
  agent_telemetry: AgentTelemetryItem[];
  signal_frequency: AnalyticsCountMetric[];
  ai_health: AIHealthTelemetry;
  vehicle_breakdown: VehicleFleetMetric[];
  recent_runs: RecentPipelineRunItem[];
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
