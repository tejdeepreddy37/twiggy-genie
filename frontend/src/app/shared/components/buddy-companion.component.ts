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
        <div class="buddy-avatar-wrap" [attr.data-state]="state.buddyState()">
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
        width: 84px;
        height: 84px;
        flex-shrink: 0;
        border-radius: 16px;
        overflow: hidden;
        background: var(--pet-soft, #ffffff);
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
      .pet-emblem {
        width: 100%;
        height: 100%;
        display: grid;
        place-items: center;
        background: var(--pet-soft, var(--surface-muted));
      }
      .pet-monogram {
        font-size: 2.35rem;
        line-height: 1;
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
  readonly pets = PET_CATALOG;
  readonly selectorOpen = signal(false);
  readonly imageFailed = signal(false);

  readonly pet = this.state.selectedPet;
  readonly imageSrc = computed(() => resolvePetStateImage(this.pet(), this.state.buddyState()));
  readonly stateLabel = computed(() => PET_STATE_LABELS[this.state.buddyState()]);

  constructor() {
    effect(() => {
      // Reset imageFailed whenever pet or state changes so fallback doesn't stick
      this.imageSrc();
      this.imageFailed.set(false);
    });
  }

  choosePet(petId: PetId): void {
    this.state.selectPet(petId);
  }
}
