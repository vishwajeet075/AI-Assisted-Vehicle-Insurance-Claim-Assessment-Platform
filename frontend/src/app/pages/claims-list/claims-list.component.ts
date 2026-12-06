import { Component, OnInit, inject } from '@angular/core';
import { DatePipe } from '@angular/common';
import { RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { forkJoin } from 'rxjs';
import { ClaimApiService } from '../../core/claim-api.service';
import { apiErrorMessage } from '../../core/api-error';
import { Claim, ClaimStatus } from '../../core/models';

type ClaimFilter = 'all' | ClaimStatus;

@Component({
  selector: 'app-claims-list',
  imports: [DatePipe, MatButtonModule, MatProgressSpinnerModule, RouterLink],
  templateUrl: './claims-list.component.html',
  styleUrl: './claims-list.component.scss'
})
export class ClaimsListComponent implements OnInit {
  private readonly api = inject(ClaimApiService);

  readonly pageSize = 10;
  claims: Claim[] = [];
  total = 0;
  draftCount = 0;
  submittedCount = 0;
  offset = 0;
  filter: ClaimFilter = 'all';
  loading = true;
  errorMessage = '';

  ngOnInit(): void {
    this.refresh();
  }

  refresh(): void {
    this.loading = true;
    this.errorMessage = '';
    forkJoin({
      page: this.api.listClaims(this.offset, this.pageSize, this.statusFilter),
      drafts: this.api.listClaims(0, 1, 'draft'),
      submitted: this.api.listClaims(0, 1, 'submitted')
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
