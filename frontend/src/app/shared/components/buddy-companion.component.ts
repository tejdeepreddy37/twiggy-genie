import { CommonModule } from '@angular/common';
import { Component, computed, inject } from '@angular/core';
import { AppStateService, BuddyState } from '../state/app-state.service';

const BUDDY_IMAGE_MAP: Record<BuddyState, string> = {
  idle: '/assets/buddy/buddy_idle.jpg',
  listening: '/assets/buddy/buddy_listening.jpg',
  typing: '/assets/buddy/buddy_typing.jpg',
  thinking: '/assets/buddy/buddy_thinking.jpg',
  searching: '/assets/buddy/buddy_searching.jpg',
  success: '/assets/buddy/buddy_success.jpg',
  'order-placed': '/assets/buddy/buddy_order_placed.jpg',
  sleeping: '/assets/buddy/buddy_sleeping.jpg',
};

const BUDDY_LABELS: Record<BuddyState, string> = {
  idle: 'Idle',
  listening: 'Listening',
  typing: 'Replying',
  thinking: 'Thinking',
  searching: 'Searching',
  success: 'Success',
  'order-placed': 'Order Placed',
  sleeping: 'Sleeping',
};

@Component({
  selector: 'app-buddy-companion',
  standalone: true,
  imports: [CommonModule],
  template: `
    <section class="card buddy-card" aria-label="Buddy Companion">
      <div class="buddy-avatar-wrap" [attr.data-state]="state.buddyState()">
        <img
          class="buddy-avatar"
          [src]="imageSrc()"
          [alt]="'Buddy the Loyal Pup — ' + stateLabel()"
          width="96"
          height="96"
          loading="lazy"
        />
      </div>
      <div class="buddy-copy">
        <div class="buddy-head">
          <strong>Buddy</strong>
          <span class="badge badge-neutral">{{ stateLabel() }}</span>
        </div>
        <p class="muted buddy-caption">{{ state.buddyCaption() }}</p>
      </div>
    </section>
  `,
  styles: [
    `
      .buddy-card {
        display: flex;
        align-items: center;
        gap: 0.85rem;
        padding: 0.75rem 0.9rem;
        margin-bottom: 0.9rem;
      }
      .buddy-avatar-wrap {
        width: 84px;
        height: 84px;
        flex-shrink: 0;
        border-radius: 16px;
        overflow: hidden;
        background: #ffffff;
        border: 1px solid var(--border);
        display: grid;
        place-items: center;
        transition: transform 0.25s ease;
      }
      .buddy-avatar {
        width: 100%;
        height: 100%;
        object-fit: contain;
      }
      .buddy-avatar-wrap[data-state='idle'] {
        animation: buddyBreathe 3.2s ease-in-out infinite;
      }
      .buddy-avatar-wrap[data-state='searching'] {
        animation: buddyScan 1.4s ease-in-out infinite;
      }
      .buddy-avatar-wrap[data-state='thinking'],
      .buddy-avatar-wrap[data-state='typing'] {
        animation: buddyPulse 1.2s ease-in-out infinite;
      }
      .buddy-avatar-wrap[data-state='order-placed'],
      .buddy-avatar-wrap[data-state='success'] {
        animation: buddyCelebrate 0.7s ease-out 2;
      }
      .buddy-copy {
        flex: 1;
        min-width: 0;
      }
      .buddy-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.5rem;
      }
      .buddy-caption {
        margin: 0.3rem 0 0;
        font-size: 0.83rem;
        line-height: 1.35;
      }
      @keyframes buddyBreathe {
        0%,
        100% {
          transform: translateY(0);
        }
        50% {
          transform: translateY(-2px);
        }
      }
      @keyframes buddyScan {
        0%,
        100% {
          transform: rotate(-2deg);
        }
        50% {
          transform: rotate(2deg);
        }
      }
      @keyframes buddyPulse {
        0%,
        100% {
          transform: scale(1);
        }
        50% {
          transform: scale(1.03);
        }
      }
      @keyframes buddyCelebrate {
        0%,
        100% {
          transform: translateY(0);
        }
        50% {
          transform: translateY(-6px);
        }
      }
      @media (prefers-reduced-motion: reduce) {
        .buddy-avatar-wrap,
        .buddy-avatar-wrap[data-state] {
          animation: none !important;
          transition: none !important;
        }
      }
    `,
  ],
})
export class BuddyCompanionComponent {
  readonly state = inject(AppStateService);
  readonly imageSrc = computed(() => BUDDY_IMAGE_MAP[this.state.buddyState()]);
  readonly stateLabel = computed(() => BUDDY_LABELS[this.state.buddyState()]);
}
