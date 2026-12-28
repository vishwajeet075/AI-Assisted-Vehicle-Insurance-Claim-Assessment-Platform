import { DatePipe, DecimalPipe } from '@angular/common';
import { Component, OnInit, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { ClaimApiService } from '../../core/claim-api.service';
import { apiErrorMessage } from '../../core/api-error';
import { AuthService } from '../../core/auth.service';
import { ReviewQueueBucket, ReviewQueueItem } from '../../core/models';

@Component({
  selector: 'app-review-queue',
  imports: [DatePipe, DecimalPipe, MatButtonModule, MatProgressSpinnerModule, RouterLink],
  templateUrl: './review-queue.component.html',
  styleUrl: './review-queue.component.scss'
})
export class ReviewQueueComponent implements OnInit {
  private readonly api = inject(ClaimApiService);
  private readonly auth = inject(AuthService);

  readonly pageSize = 20;
  items: ReviewQueueItem[] = [];
  total = 0;
  offset = 0;
  loading = true;
  errorMessage = '';
  actionableTotal = 0;
  handledTotal = 0;
  autoApprovedTotal = 0;
  selectedBucket: ReviewQueueBucket = 'actionable';
  allTotal = 0;
  searchQuery = '';
  riskFilter: 'all' | 'high' | 'medium_plus' = 'all';

  ngOnInit(): void {
    this.refresh();
  }

  get canSeeAutoApproved(): boolean {
    const role = this.auth.currentUser()?.role;
    return role === 'claims_officer' || role === 'admin';
  }

  shortClaimNumber(claimNumber: string): string {
    if (claimNumber.length <= 14) {
      return claimNumber;
    }
    return claimNumber.slice(0, 12) + '…';
  }

  get filteredItems(): ReviewQueueItem[] {
    const query = this.searchQuery.trim().toLowerCase();
    return this.items.filter((item) => {
      if (this.riskFilter === 'high' && (item.fraud_score ?? 0) <= 70) {
        return false;
      }
      if (this.riskFilter === 'medium_plus' && (item.fraud_score ?? 0) < 30) {
        return false;
      }
      if (!query) {
        return true;
      }
      const haystack = [
        item.claim_number,
        item.policy_number,
        item.route ?? '',
        ...(item.route_reasons ?? [])
      ]
        .join(' ')
        .toLowerCase();
      return haystack.includes(query);
    });
  }

  setSearchQuery(event: Event): void {
    this.searchQuery = (event.target as HTMLInputElement).value;
  }

  setRiskFilter(filter: 'all' | 'high' | 'medium_plus'): void {
    this.riskFilter = filter;
  }

  primaryReason(item: ReviewQueueItem): string {
    return item.route_reasons?.[0] ?? '';
  }

  get highRiskLoadedCount(): number {
    return this.items.filter((item) => (item.fraud_score ?? 0) > 70).length;
  }

  get mediumRiskLoadedCount(): number {
    return this.items.filter((item) => {
      const score = item.fraud_score ?? -1;
      return score >= 30 && score <= 70;
    }).length;
  }

  get lowRiskLoadedCount(): number {
    return this.items.filter((item) => {
      const score = item.fraud_score;
      return score !== null && score < 30;
    }).length;
  }

  riskToneClass(score: number | null): string {
    if (score === null) {
      return 'risk-unknown';
    }
    if (score > 70) {
      return 'risk-high';
    }
    if (score >= 30) {
      return 'risk-medium';
    }
    return 'risk-low';
  }

  routeToneClass(route: string | null): string {
    if (route === 'auto_approve' || route === 'reviewer_approved') {
      return 'route-green';
    }
    if (route === 'fraud_investigation') {
      return 'route-red';
    }
    if (route === 'fraud_cleared_review') {
      return 'route-indigo';
    }
    return 'route-amber';
  }

  get isAdmin(): boolean {
    return this.auth.currentUser()?.role === 'admin';
  }

  get title(): string {
    return this.isAdmin ? 'Claims workspace' : 'Review queue';
  }

  get description(): string {
    if (this.isAdmin) {
      return 'Track open work, your review decisions, and the full claim workspace.';
    }
    return this.auth.currentUser()?.role === 'fraud_investigator'
      ? 'Review fraud referrals and revisit claims you have investigated.'
      : 'Review AI-prepared claim files, refer suspected fraud, and revisit your decisions.';
  }

  refresh(): void {
    this.loading = true;
    this.errorMessage = '';
    this.api.getReviewQueue(this.offset, this.pageSize, this.selectedBucket).subscribe({
      next: (page) => {
        this.items = page.items;
        this.total = page.total;
        this.actionableTotal = page.actionable_total;
        this.handledTotal = page.handled_total;
        this.autoApprovedTotal = page.auto_approved_total ?? 0;
        this.allTotal = page.all_total;
        this.loading = false;
      },
      error: (error: unknown) => {
        this.errorMessage = apiErrorMessage(error);
        this.loading = false;
      }
    });
  }

  selectBucket(bucket: ReviewQueueBucket): void {
    if (this.selectedBucket === bucket) {
      return;
    }
    this.selectedBucket = bucket;
    this.offset = 0;
    this.refresh();
  }

  previousPage(): void {
    this.offset = Math.max(0, this.offset - this.pageSize);
    this.refresh();
  }

  nextPage(): void {
    if (this.offset + this.pageSize < this.total) {
      this.offset += this.pageSize;
      this.refresh();
    }
  }

  claimStatusLabel(status: string): string {
    return status.replaceAll('_', ' ');
  }

  routeLabel(route: string | null): string {
    if (route === 'fraud_cleared_review') {
      return 'Fraud cleared · claims officer review';
    }
    return route ? route.replaceAll('_', ' ') : 'Not assessed';
  }

  decisionLabel(decision: string | null): string {
    if (!decision) {
      return 'Previously reviewed';
    }
    const labels: Record<string, string> = {
      approve: 'Approved',
      close: 'Rejected',
      request_more_evidence: 'Requested evidence',
      refer_fraud: 'Referred to fraud',
      fraud_confirmed: 'Fraud confirmed',
      not_fraud: 'Fraud not confirmed'
    };
    return labels[decision] ?? decision.replaceAll('_', ' ');
  }

  get pageNumber(): number {
    return Math.floor(this.offset / this.pageSize) + 1;
  }

  get pageCount(): number {
    return Math.max(1, Math.ceil(this.total / this.pageSize));
  }
}
