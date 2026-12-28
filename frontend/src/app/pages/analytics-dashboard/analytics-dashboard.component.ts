import { DecimalPipe } from '@angular/common';
import { Component, OnInit, inject } from '@angular/core';
import { RouterLink } from '@angular/router';
import { MatButtonModule } from '@angular/material/button';
import { MatProgressSpinnerModule } from '@angular/material/progress-spinner';
import { ClaimApiService } from '../../core/claim-api.service';
import { apiErrorMessage } from '../../core/api-error';
import {
  AgentTelemetryItem,
  AnalyticsCountMetric,
  AnalyticsOverview
} from '../../core/models';

@Component({
  selector: 'app-analytics-dashboard',
  imports: [DecimalPipe, MatButtonModule, MatProgressSpinnerModule, RouterLink],
  templateUrl: './analytics-dashboard.component.html',
  styleUrl: './analytics-dashboard.component.scss'
})
export class AnalyticsDashboardComponent implements OnInit {
  private readonly api = inject(ClaimApiService);

  selectedDays: number | null = 30;
  loading = true;
  errorMessage = '';
  overview: AnalyticsOverview | null = null;
  agentSortMode: 'pipeline' | 'latency' = 'pipeline';

  ngOnInit(): void {
    this.refresh();
  }

  selectWindow(days: number | null): void {
    if (this.selectedDays === days && this.overview) {
      return;
    }
    this.selectedDays = days;
    this.refresh();
  }

  setAgentSort(mode: 'pipeline' | 'latency'): void {
    this.agentSortMode = mode;
  }

  refresh(): void {
    this.loading = true;
    this.errorMessage = '';
    this.api.getAnalyticsOverview(this.selectedDays).subscribe({
      next: (data) => {
        this.overview = data;
        this.loading = false;
      },
      error: (error: unknown) => {
        this.errorMessage = apiErrorMessage(error);
        this.loading = false;
      }
    });
  }

  get sortedAgents(): AgentTelemetryItem[] {
    const items = [...(this.overview?.agent_telemetry ?? [])];
    if (this.agentSortMode === 'latency') {
      items.sort((a, b) => (b.avg_latency_ms ?? 0) - (a.avg_latency_ms ?? 0));
    }
    return items;
  }

  get maxAgentLatencyMs(): number {
    const vals = (this.overview?.agent_telemetry ?? []).map((a) => a.p95_latency_ms ?? a.avg_latency_ms ?? 0);
    return Math.max(100, ...vals);
  }

  agentBarPercent(item: AgentTelemetryItem): number {
    const ms = item.avg_latency_ms ?? 0;
    return Math.min(100, Math.max(4, Math.round((ms / this.maxAgentLatencyMs) * 100)));
  }

  routePercent(item: AnalyticsCountMetric): number {
    const total = (this.overview?.route_breakdown ?? []).reduce((sum, r) => sum + r.count, 0);
    if (!total) {
      return 0;
    }
    return Math.round((item.count / total) * 100);
  }

  riskPercent(item: AnalyticsCountMetric): number {
    const total = (this.overview?.risk_distribution ?? []).reduce((sum, r) => sum + r.count, 0);
    if (!total) {
      return 0;
    }
    return Math.round((item.count / total) * 100);
  }

  signalBarPercent(item: AnalyticsCountMetric): number {
    const maxCount = Math.max(1, ...(this.overview?.signal_frequency ?? []).map((s) => s.count));
    return Math.round((item.count / maxCount) * 100);
  }

  routeColorClass(key: string): string {
    if (key === 'auto_approve' || key === 'reviewer_approved') {
      return 'bg-emerald-600';
    }
    if (key === 'fraud_investigation') {
      return 'bg-red-600';
    }
    if (key === 'fraud_cleared_review') {
      return 'bg-indigo-600';
    }
    return 'bg-amber-500';
  }

  routeBadgeClass(route: string | null): string {
    if (route === 'auto_approve' || route === 'reviewer_approved') {
      return 'bg-emerald-50 text-emerald-800 border-emerald-200';
    }
    if (route === 'fraud_investigation') {
      return 'bg-red-50 text-red-800 border-red-200';
    }
    if (route === 'fraud_cleared_review') {
      return 'bg-indigo-50 text-indigo-800 border-indigo-200';
    }
    return 'bg-amber-50 text-amber-800 border-amber-200';
  }

  shortClaimNumber(claimNumber: string): string {
    return claimNumber.length <= 14 ? claimNumber : claimNumber.slice(0, 12) + '…';
  }

  formatSeconds(ms: number | null | undefined): string {
    if (ms === null || ms === undefined) {
      return '—';
    }
    return `${(ms / 1000).toFixed(2)}s`;
  }
}
