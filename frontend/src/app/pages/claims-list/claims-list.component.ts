import { Component, OnInit, inject } from '@angular/core';
import { DatePipe } from '@angular/common';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { catchError, forkJoin, of } from 'rxjs';
import { ClaimApiService } from '../../core/claim-api.service';
import { apiErrorMessage } from '../../core/api-error';
import { Claim, ClaimStatus, Policy } from '../../core/models';

type ClaimFilter = 'all' | ClaimStatus;

@Component({
  selector: 'app-claims-list',
  imports: [DatePipe, MatButtonModule, MatProgressSpinnerModule, RouterLink],
  templateUrl: './claims-list.component.html',
  styleUrl: './claims-list.component.scss'
})
export class ClaimsListComponent implements OnInit {
  private readonly api = inject(ClaimApiService);
  private readonly route = inject(ActivatedRoute);

  readonly pageSize = 10;
  claims: Claim[] = [];
  policies: Policy[] = [];
  selectedPolicyNumber = '';
  total = 0;
  draftCount = 0;
  submittedCount = 0;
  offset = 0;
  filter: ClaimFilter = 'all';
  loading = true;
  errorMessage = '';

  ngOnInit(): void {
    const requestedPolicy = this.route.snapshot.queryParamMap.get('policy')?.trim().toUpperCase();
    if (requestedPolicy) {
      this.selectedPolicyNumber = requestedPolicy;
    }
    if (typeof this.api.listPolicies === 'function') {
      this.api
        .listPolicies()
        .pipe(catchError(() => of([] as Policy[])))
        .subscribe((policies) => {
          this.policies = policies;
        });
    }
    this.refresh();
  }

  refresh(): void {
    this.loading = true;
    this.errorMessage = '';
    const policyFilter = this.selectedPolicyNumber || undefined;
    forkJoin({
      page: this.api.listClaims(this.offset, this.pageSize, this.statusFilter, policyFilter),
      drafts: this.api.listClaims(0, 1, 'draft', policyFilter),
      submitted: this.api.listClaims(0, 1, 'submitted', policyFilter)
    }).subscribe({
      next: ({ page, drafts, submitted }) => {
        this.claims = page.items;
        this.total = page.total;
        this.draftCount = drafts.total;
        this.submittedCount = submitted.total;
        this.loading = false;
      },
      error: (error: unknown) => {
        this.errorMessage = apiErrorMessage(error);
        this.loading = false;
      }
    });
  }

  setFilter(filter: ClaimFilter): void {
    this.filter = filter;
    this.offset = 0;
    this.refresh();
  }

  setPolicyFilter(event: Event): void {
    this.selectedPolicyNumber = (event.target as HTMLSelectElement).value;
    this.offset = 0;
    this.refresh();
  }

  shortClaimNumber(claimNumber: string): string {
    return claimNumber.length <= 14 ? claimNumber : claimNumber.slice(0, 12) + '…';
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

  get pageNumber(): number {
    return Math.floor(this.offset / this.pageSize) + 1;
  }

  get pageCount(): number {
    return Math.max(1, Math.ceil(this.total / this.pageSize));
  }

  claimStatusLabel(status: ClaimStatus): string {
    if (status === 'fraud_confirmed') {
      return 'Closed after review';
    }
    const labels: Record<ClaimStatus, string> = {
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

  private get statusFilter(): ClaimStatus | undefined {
    return this.filter === 'all' ? undefined : this.filter;
  }
}
