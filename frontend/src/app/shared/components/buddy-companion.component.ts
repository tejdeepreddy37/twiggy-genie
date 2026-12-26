import { CommonModule } from '@angular/common';
import { Component, computed, effect, inject, signal } from '@angular/core';
import {
  PET_CATALOG,
  PET_STATE_LABELS,
  PetId,
  resolvePetStateImage,
} from '../models/pet-catalog';
import { AppStateService } from '../state/app-state.service';

@Component({
  selector: 'app-buddy-companion',
  standalone: true,
  imports: [CommonModule],
  template: `
    <section
      class="card buddy-card"
      [style.--pet-accent]="pet().accentHex"
      [style.--pet-soft]="pet().softBgHex"
      [attr.aria-label]="pet().name + ' Companion'"
    >
      <div class="buddy-main">
        <div
          class="buddy-avatar-wrap"
          [attr.data-state]="state.buddyState()"
          (click)="onStageInteract()"
          [title]="state.buddyState() === 'sleeping' ? 'Click to wake ' + pet().name : pet().name"
        >
          <div class="pet-motion-body">
            @if (imageSrc() && !imageFailed()) {
              <img
                class="buddy-avatar"
                [src]="imageSrc()!"
                [alt]="pet().name + ' ' + pet().title + ' — ' + stateLabel()"
                width="96"
                height="96"
                loading="lazy"
                (error)="imageFailed.set(true)"
              />
            } @else {
              <div class="pet-emblem" [attr.aria-label]="pet().name + ' — ' + stateLabel()">
                <span class="pet-monogram" aria-hidden="true">{{ pet().monogram }}</span>
              </div>
            }
          </div>

          <!-- State-driven motion overlays (pure CSS, zero external network deps) -->
          @switch (state.buddyState()) {
            @case ('listening') {
              <span class="fx-ring fx-ring-1" aria-hidden="true"></span>
              <span class="fx-ring fx-ring-2" aria-hidden="true"></span>
            }
            @case ('typing') {
              <span class="fx-typing-pill" aria-hidden="true">
                <i></i><i></i><i></i>
              </span>
            }
            @case ('thinking') {
              <span class="fx-thought" aria-hidden="true">💭</span>
            }
            @case ('searching') {
              <span class="fx-scan-beam" aria-hidden="true"></span>
            }
            @case ('success') {
              <span class="fx-sparkle fx-s1" aria-hidden="true">✨</span>
              <span class="fx-sparkle fx-s2" aria-hidden="true">✨</span>
            }
            @case ('order-placed') {
              <span class="fx-confetti fx-c1" aria-hidden="true"></span>
              <span class="fx-confetti fx-c2" aria-hidden="true"></span>
              <span class="fx-confetti fx-c3" aria-hidden="true"></span>
              <span class="fx-confetti fx-c4" aria-hidden="true"></span>
            }
            @case ('sleeping') {
              <span class="fx-zzz fx-z1" aria-hidden="true">Z</span>
              <span class="fx-zzz fx-z2" aria-hidden="true">z</span>
            }
          }
        </div>

        <div class="buddy-copy">
          <div class="buddy-head">
            <div>
              <strong>{{ pet().name }}</strong>
              <span class="muted" style="font-size:0.76rem;margin-left:0.35rem;">{{ pet().title }}</span>
            </div>
            <span class="badge badge-neutral">{{ stateLabel() }}</span>
          </div>
          <p class="muted buddy-personality">{{ pet().personality }}</p>
          <p class="buddy-caption">{{ state.buddyCaption() }}</p>
          <div class="buddy-actions">
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              [attr.aria-expanded]="selectorOpen()"
              aria-controls="pet-selector-group"
              (click)="selectorOpen.set(!selectorOpen())"
            >
              {{ selectorOpen() ? 'Hide Pets' : 'Switch Pet (' + pets.length + ')' }}
            </button>
          </div>
        </div>
      </div>

      @if (selectorOpen()) {
        <div
          id="pet-selector-group"
          class="pet-selector-grid"
          role="radiogroup"
          aria-label="Choose your AI food companion"
        >
          @for (item of pets; track item.id) {
            <button
              type="button"
              role="radio"
              class="pet-option"
              [class.active]="item.id === pet().id"
              [attr.aria-checked]="item.id === pet().id"
              [style.--opt-accent]="item.accentHex"
              [style.--opt-soft]="item.softBgHex"
              (click)="choosePet(item.id)"
            >
              <span class="pet-opt-emoji" aria-hidden="true">{{ item.monogram }}</span>
              <span class="pet-opt-name">{{ item.name }}</span>
            </button>
          }
        </div>
      }
    </section>
  `,
  styles: [
    `
      .buddy-card {
        display: flex;
        flex-direction: column;
        gap: 0.75rem;
        padding: 0.8rem 0.9rem;
        margin-bottom: 0.9rem;
        border-top: 3px solid var(--pet-accent, var(--accent));
      }
      .buddy-main {
        display: flex;
        align-items: center;
        gap: 0.85rem;
      }
      .buddy-avatar-wrap {
        position: relative;
        width: 88px;
        height: 88px;
        flex-shrink: 0;
        border-radius: 18px;
        overflow: hidden;
        background: var(--pet-soft, #ffffff);
        border: 1px solid var(--border);
        display: grid;
        place-items: center;
        cursor: pointer;
      }
      .pet-motion-body {
        width: 100%;
        height: 100%;
        display: grid;
        place-items: center;
        will-change: transform;
      }
      .buddy-avatar {
        width: 100%;
        height: 100%;
        object-fit: contain;
      }
      .pet-emblem {
        width: 100%;
        height: 100%;
        display: grid;
        place-items: center;
        background: var(--pet-soft, var(--surface-muted));
      }
      .pet-monogram {
        font-size: 2.4rem;
        line-height: 1;
      }

      /* 1. Idle: gentle floating & subtle bounce */
      .buddy-avatar-wrap[data-state='idle'] .pet-motion-body {
        animation: petIdleFloat 2.8s ease-in-out infinite;
      }
      /* 2. Listening: attentive head-tilt & acoustic pulse */
      .buddy-avatar-wrap[data-state='listening'] .pet-motion-body {
        animation: petListenTilt 1.3s ease-in-out infinite;
      }
      /* 3. Typing: rhythmic 3-beat bob */
      .buddy-avatar-wrap[data-state='typing'] .pet-motion-body {
        animation: petTypingBob 0.75s ease-in-out infinite;
      }
      /* 4. Thinking: thoughtful float & slight sway */
      .buddy-avatar-wrap[data-state='thinking'] .pet-motion-body {
        animation: petThinkHover 2s ease-in-out infinite;
      }
      /* 5. Searching: brisk side-to-side scan */
      .buddy-avatar-wrap[data-state='searching'] .pet-motion-body {
        animation: petSearchScan 1.1s ease-in-out infinite;
      }
      /* 6. Success: excited jump & squash-stretch */
      .buddy-avatar-wrap[data-state='success'] .pet-motion-body {
        animation: petSuccessJump 0.75s cubic-bezier(0.28, 0.84, 0.42, 1) 3;
      }
      /* 7. Order Placed: energetic celebration hop & wiggle */
      .buddy-avatar-wrap[data-state='order-placed'] .pet-motion-body {
        animation: petCelebrateHop 0.65s ease-in-out infinite;
      }
      /* 8. Sleeping: slow calm breathing */
      .buddy-avatar-wrap[data-state='sleeping'] .pet-motion-body {
        animation: petSleepBreathe 3.8s ease-in-out infinite;
        opacity: 0.92;
      }

      /* State-driven overlays */
      .fx-ring {
        position: absolute;
        inset: 6px;
        border-radius: 14px;
        border: 2px solid var(--pet-accent, var(--accent));
        opacity: 0;
        pointer-events: none;
      }
      .fx-ring-1 {
        animation: fxPulseRing 1.5s ease-out infinite;
      }
      .fx-ring-2 {
        animation: fxPulseRing 1.5s ease-out 0.75s infinite;
      }
      .fx-typing-pill {
        position: absolute;
        bottom: 5px;
        right: 5px;
        background: rgba(255, 255, 255, 0.92);
        border: 1px solid var(--border);
        border-radius: 999px;
        padding: 3px 6px;
        display: inline-flex;
        gap: 3px;
        pointer-events: none;
      }
      .fx-typing-pill i {
        width: 4px;
        height: 4px;
        border-radius: 50%;
        background: var(--pet-accent, var(--accent));
        display: block;
        animation: fxDotBounce 0.9s infinite ease-in-out;
      }
      .fx-typing-pill i:nth-child(2) {
        animation-delay: 0.15s;
      }
      .fx-typing-pill i:nth-child(3) {
        animation-delay: 0.3s;
      }
      .fx-thought {
        position: absolute;
        top: 3px;
        right: 4px;
        font-size: 0.95rem;
        pointer-events: none;
        animation: fxFloatUp 1.8s ease-in-out infinite;
      }
      .fx-scan-beam {
        position: absolute;
        inset: 0;
        background: linear-gradient(
          90deg,
          transparent 0%,
          rgba(234, 88, 12, 0.22) 50%,
          transparent 100%
        );
        pointer-events: none;
        animation: fxSweep 1.2s linear infinite;
      }
      .fx-sparkle {
        position: absolute;
        font-size: 0.95rem;
        pointer-events: none;
        animation: fxPop 0.9s ease-in-out infinite;
      }
      .fx-s1 {
        top: 4px;
        left: 5px;
      }
      .fx-s2 {
        top: 6px;
        right: 5px;
        animation-delay: 0.35s;
      }
      .fx-confetti {
        position: absolute;
        width: 7px;
        height: 7px;
        border-radius: 2px;
        pointer-events: none;
        animation: fxConfettiFall 1.1s ease-out infinite;
      }
      .fx-c1 {
        top: 4px;
        left: 14px;
        background: #ea580c;
      }
      .fx-c2 {
        top: 4px;
        right: 14px;
        background: #16a34a;
        animation-delay: 0.2s;
      }
      .fx-c3 {
        top: 10px;
        left: 40px;
        background: #2563eb;
        animation-delay: 0.4s;
      }
      .fx-c4 {
        top: 8px;
        right: 32px;
        background: #db2777;
        animation-delay: 0.6s;
      }
      .fx-zzz {
        position: absolute;
        font-weight: 800;
        color: #2563eb;
        pointer-events: none;
        animation: fxZzzRise 2.4s ease-in-out infinite;
      }
      .fx-z1 {
        top: 6px;
        right: 10px;
        font-size: 0.85rem;
      }
      .fx-z2 {
        top: 14px;
        right: 20px;
        font-size: 0.68rem;
        animation-delay: 0.9s;
      }

      .buddy-copy {
        flex: 1;
        min-width: 0;
      }
      .buddy-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.4rem;
        flex-wrap: wrap;
      }
      .buddy-personality {
        margin: 0.15rem 0 0;
        font-size: 0.75rem;
      }
      .buddy-caption {
        margin: 0.25rem 0 0;
        font-size: 0.83rem;
        line-height: 1.35;
      }
      .buddy-actions {
        margin-top: 0.45rem;
      }
      .pet-selector-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 0.4rem;
        padding-top: 0.65rem;
        border-top: 1px solid var(--border);
      }
      .pet-option {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 0.2rem;
        padding: 0.4rem 0.25rem;
        border-radius: 10px;
        border: 1px solid var(--border);
        background: var(--surface);
        cursor: pointer;
        font-size: 0.75rem;
        font-weight: 600;
        color: var(--ink);
      }
      .pet-option.active {
        border-color: var(--opt-accent, var(--accent));
        background: var(--opt-soft, var(--accent-soft));
        box-shadow: 0 0 0 1px var(--opt-accent, var(--accent));
      }
      .pet-opt-emoji {
        font-size: 1.25rem;
        line-height: 1;
      }

      @keyframes petIdleFloat {
        0%,
        100% {
          transform: translateY(0) scale(1);
        }
        50% {
          transform: translateY(-5px) scale(1.02);
        }
      }
      @keyframes petListenTilt {
        0%,
        100% {
          transform: rotate(-5deg) scale(1.02);
        }
        50% {
          transform: rotate(4deg) scale(1.04);
        }
      }
      @keyframes petTypingBob {
        0%,
        100% {
          transform: translateY(0) scaleY(1);
        }
        50% {
          transform: translateY(-4px) scaleY(0.97);
        }
      }
      @keyframes petThinkHover {
        0%,
        100% {
          transform: translateY(0) rotate(0deg);
        }
        50% {
          transform: translateY(-6px) rotate(2deg);
        }
      }
      @keyframes petSearchScan {
        0%,
        100% {
          transform: translateX(-5px) rotate(-3deg);
        }
        50% {
          transform: translateX(5px) rotate(3deg);
        }
      }
      @keyframes petSuccessJump {
        0%,
        100% {
          transform: translateY(0) scale(1);
        }
        45% {
          transform: translateY(-10px) scale(1.06);
        }
      }
      @keyframes petCelebrateHop {
        0%,
        100% {
          transform: translateY(0) rotate(0deg) scale(1);
        }
        25% {
          transform: translateY(-9px) rotate(-5deg) scale(1.06);
        }
        75% {
          transform: translateY(-7px) rotate(5deg) scale(1.06);
        }
      }
      @keyframes petSleepBreathe {
        0%,
        100% {
          transform: scale(0.98) translateY(1px);
        }
        50% {
          transform: scale(1.03) translateY(-2px);
        }
      }

      @keyframes fxPulseRing {
        0% {
          transform: scale(0.85);
          opacity: 0.7;
        }
        100% {
          transform: scale(1.12);
          opacity: 0;
        }
      }
      @keyframes fxDotBounce {
        0%,
        80%,
        100% {
          transform: translateY(0);
        }
        40% {
          transform: translateY(-4px);
        }
      }
      @keyframes fxFloatUp {
        0%,
        100% {
          transform: translateY(0);
          opacity: 0.85;
        }
        50% {
          transform: translateY(-5px);
          opacity: 1;
        }
      }
      @keyframes fxSweep {
        0% {
          transform: translateX(-100%);
        }
        100% {
          transform: translateX(100%);
        }
      }
      @keyframes fxPop {
        0%,
        100% {
          transform: scale(0.8);
          opacity: 0.6;
        }
        50% {
          transform: scale(1.2);
          opacity: 1;
        }
      }
      @keyframes fxConfettiFall {
        0% {
          transform: translateY(0) rotate(0deg);
          opacity: 1;
        }
        100% {
          transform: translateY(52px) rotate(180deg);
          opacity: 0;
        }
      }
      @keyframes fxZzzRise {
        0%,
        100% {
          transform: translateY(0);
          opacity: 0.4;
        }
        50% {
          transform: translateY(-8px);
          opacity: 1;
        }
      }

      @media (prefers-reduced-motion: reduce) {
        .buddy-avatar-wrap,
        .buddy-avatar-wrap[data-state] .pet-motion-body,
        .fx-ring,
        .fx-typing-pill i,
        .fx-thought,
        .fx-scan-beam,
        .fx-sparkle,
        .fx-confetti,
        .fx-zzz {
          animation: none !important;
          transition: none !important;
        }
      }
    `,
  ],
})
export class BuddyCompanionComponent {
  readonly state = inject(AppStateService);
  readonly pets = PET_CATALOG;
  readonly selectorOpen = signal(false);
  readonly imageFailed = signal(false);

  readonly pet = this.state.selectedPet;
  readonly imageSrc = computed(() => resolvePetStateImage(this.pet(), this.state.buddyState()));
  readonly stateLabel = computed(() => PET_STATE_LABELS[this.state.buddyState()]);

  constructor() {
    effect(() => {
      this.imageSrc();
      this.imageFailed.set(false);
    });
  }

  onStageInteract(): void {
    if (this.state.buddyState() === 'sleeping') {
      this.state.setBuddyState('idle', `${this.pet().name} is awake and ready!`);
    }
  }

  choosePet(petId: PetId): void {
    this.state.selectPet(petId);
  }
}
