import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { signal } from '@angular/core';
import { of } from 'rxjs';
import { AuthService } from '../../core/auth.service';
import { ClaimApiService } from '../../core/claim-api.service';
import { UserProfile } from '../../core/models';
import { ReviewQueueComponent } from './review-queue.component';

describe('ReviewQueueComponent', () => {
  let fixture: ComponentFixture<ReviewQueueComponent>;
  const currentUser = signal<UserProfile>({
    id: 1,
    email: 'officer@example.com',
    role: 'claims_officer',
    created_at: '2026-01-01T00:00:00'
  });
  const getReviewQueue = jasmine
    .createSpy('getReviewQueue')
    .and.returnValue(
      of({
        items: [],
        total: 0,
        actionable_total: 0,
        handled_total: 0,
        all_total: 0,
        limit: 20,
        offset: 0
      })
    );

  beforeEach(async () => {
    currentUser.set({
      id: 1,
      email: 'officer@example.com',
      role: 'claims_officer',
      created_at: '2026-01-01T00:00:00'
    });
    await TestBed.configureTestingModule({
      imports: [ReviewQueueComponent],
      providers: [
        { provide: AuthService, useValue: { currentUser: currentUser.asReadonly() } },
        { provide: ClaimApiService, useValue: { getReviewQueue } },
        provideRouter([])
      ]
    }).compileComponents();
    fixture = TestBed.createComponent(ReviewQueueComponent);
    fixture.detectChanges();
  });

  it('shows the claims-officer queue when signed in as an officer', () => {
    expect(fixture.nativeElement.textContent).toContain('Review queue');
    expect(fixture.nativeElement.textContent).toContain('refer suspected fraud');
    expect(getReviewQueue).toHaveBeenCalledWith(0, 20, 'actionable');
    expect(fixture.nativeElement.textContent).toContain('NEEDS MY REVIEW');
    expect(fixture.nativeElement.textContent).toContain('MY DECISIONS');
    expect(fixture.nativeElement.textContent).toContain('AUTO-APPROVED');
  });

  it('loads the auto-approved bucket when selected', () => {
    fixture.componentInstance.selectBucket('auto_approved');

    expect(getReviewQueue).toHaveBeenCalledWith(0, 20, 'auto_approved');
  });

  it('truncates long UUID claim numbers cleanly for table display', () => {
    expect(
      fixture.componentInstance.shortClaimNumber('CLM-70CCC04D76BF4665AD951873FAD16F1E')
    ).toBe('CLM-70CCC04D…');
  });

  it('loads the handled queue separately from actionable cases', () => {
    fixture.componentInstance.selectBucket('handled');

    expect(getReviewQueue).toHaveBeenCalledWith(0, 20, 'handled');
  });

  it('identifies claims handed off after a fraud investigation', () => {
    expect(fixture.componentInstance.routeLabel('fraud_cleared_review')).toBe(
      'Fraud cleared · claims officer review'
    );
  });

  it('shows all claims for an administrator', () => {
    currentUser.set({
      id: 2,
      email: 'admin@example.com',
      role: 'admin',
      created_at: '2026-01-01T00:00:00'
    });
    fixture.detectChanges();

    expect(fixture.nativeElement.textContent).toContain('Claims workspace');
    expect(fixture.nativeElement.textContent).toContain('ADMIN WORKSPACE');
  });

  it('filters loaded items by search query and risk threshold', () => {
    fixture.componentInstance.items = [
      {
        claim_id: 1,
        claim_number: 'CLM-100',
        policy_number: 'POL-1',
        claim_status: 'under_review',
        workflow_status: 'review_required',
        route: 'manual_review',
        fraud_score: 12,
        recommended_payout: null,
        route_reasons: ['Missing reference price'],
        is_actionable: true,
        last_decision: null,
        last_reviewed_at: null,
        created_at: '2026-01-01T00:00:00',
        updated_at: '2026-01-01T00:00:00'
      },
      {
        claim_id: 2,
        claim_number: 'CLM-200',
        policy_number: 'POL-2',
        claim_status: 'under_review',
        workflow_status: 'review_required',
        route: 'manual_review',
        fraud_score: 78,
        recommended_payout: null,
        route_reasons: ['Uploaded evidence matches another claim'],
        is_actionable: true,
        last_decision: null,
        last_reviewed_at: null,
        created_at: '2026-01-01T00:00:00',
        updated_at: '2026-01-01T00:00:00'
      }
    ];
    fixture.componentInstance.riskFilter = 'high';
    expect(fixture.componentInstance.filteredItems.map((i) => i.claim_number)).toEqual(['CLM-200']);

    fixture.componentInstance.riskFilter = 'all';
    fixture.componentInstance.searchQuery = 'POL-1';
    expect(fixture.componentInstance.filteredItems.map((i) => i.claim_number)).toEqual(['CLM-100']);
  });
});
