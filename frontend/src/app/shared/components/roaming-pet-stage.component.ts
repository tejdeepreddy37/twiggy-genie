import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  Component,
  ElementRef,
  EventEmitter,
  Input,
  NgZone,
  OnDestroy,
  Output,
  ViewChild,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { gsap } from 'gsap';
import { PET_STATE_LABELS } from '../models/pet-catalog';
import { AppStateService } from '../state/app-state.service';
import { BuddyRigClip, BuddyRigComponent } from './buddy-rig.component';

@Component({
  selector: 'app-roaming-pet-stage',
  standalone: true,
  imports: [CommonModule, BuddyRigComponent],
  template: `
    @if (!modalOpen) {
      <div
        class="roaming-lane"
        [attr.data-state]="state.buddyState()"
        [attr.data-clip]="activeClip()"
        [attr.data-roaming]="roamingActive()"
        aria-live="polite"
      >
        <button
          #actorBtn
          type="button"
          class="roaming-pet-actor"
          [attr.data-state]="state.buddyState()"
          [attr.data-clip]="activeClip()"
          [attr.data-facing]="facing()"
          [attr.aria-label]="
            'Buddy (' + stateLabel() + '). Click to chat with Buddy'
          "
          (mouseenter)="onActorHover(true)"
          (mouseleave)="onActorHover(false)"
          (click)="onActorClick()"
        >
          @if (speechBubble()) {
            <span class="temp-speech-bubble" role="status">
              {{ speechBubble() }}
            </span>
          }

          <app-buddy-rig
            [clip]="activeClip()"
            [facing]="facing()"
            [reducedMotion]="reducedMotion"
            [paused]="tabHidden"
          />

          @switch (state.buddyState()) {
            @case ('thinking') {
              <span class="lane-fx lane-fx-thought" aria-hidden="true">💭</span>
            }
            @case ('searching') {
              <span class="lane-fx lane-fx-search" aria-hidden="true">🔍</span>
            }
            @case ('success') {
              <span class="lane-fx lane-fx-sparkle" aria-hidden="true">✨</span>
            }
            @case ('order-placed') {
              <span class="lane-fx lane-fx-celebrate" aria-hidden="true">🎉</span>
            }
            @case ('sleeping') {
              <span class="lane-fx lane-fx-zzz" aria-hidden="true">Zzz</span>
            }
          }
        </button>
      </div>
    }
  `,
  styles: [
    `
      .roaming-lane {
        position: fixed;
        left: 0;
        right: 0;
        bottom: 6px;
        height: 112px;
        pointer-events: none;
        z-index: 40;
        background: transparent;
      }
      .roaming-pet-actor {
        position: absolute;
        left: 0;
        bottom: 0;
        width: 112px;
        height: 104px;
        padding: 0;
        margin: 0;
        border: none;
        border-radius: 0;
        background: transparent;
        box-shadow: none;
        pointer-events: auto;
        cursor: pointer;
        display: grid;
        place-items: center;
        will-change: transform;
      }
      .roaming-pet-actor:focus-visible {
        outline: 2px dashed var(--accent);
        outline-offset: 2px;
        border-radius: 16px;
      }
      .temp-speech-bubble {
        position: absolute;
        top: -22px;
        left: 50%;
        transform: translateX(-50%);
        white-space: nowrap;
        font-size: 0.72rem;
        font-weight: 600;
        padding: 3px 9px;
        border-radius: 999px;
        background: rgba(255, 255, 255, 0.96);
        color: var(--ink);
        border: 1px solid var(--border);
        box-shadow: 0 3px 10px rgba(28, 25, 23, 0.12);
        pointer-events: none;
      }
      .lane-fx {
        position: absolute;
        pointer-events: none;
        font-size: 1rem;
        font-weight: 800;
      }
      .lane-fx-thought,
      .lane-fx-search,
      .lane-fx-sparkle,
      .lane-fx-celebrate {
        top: -2px;
        right: 4px;
      }
      .lane-fx-zzz {
        top: 6px;
        right: 8px;
        color: #2563eb;
        font-size: 0.85rem;
      }
      @media (max-width: 640px) {
        .roaming-lane {
          height: 68px;
          bottom: 2px;
        }
        .roaming-pet-actor {
          width: 72px;
          height: 67px;
        }
        .roaming-pet-actor ::ng-deep .buddy-rig-svg {
          width: 72px;
          height: 67px;
        }
        .temp-speech-bubble {
          font-size: 0.65rem;
          top: -18px;
        }
      }
    `,
  ],
})
export class RoamingPetStageComponent implements AfterViewInit, OnDestroy {
  readonly state = inject(AppStateService);
  private readonly ngZone = inject(NgZone);

  @Input() modalOpen = false;
  @Output() interact = new EventEmitter<void>();

  @ViewChild('actorBtn') actorBtn?: ElementRef<HTMLButtonElement>;

  readonly stateLabel = computed(() => PET_STATE_LABELS[this.state.buddyState()]);
  readonly facing = signal<'right' | 'left'>('right');
  readonly activeClip = signal<BuddyRigClip>('idle');
  readonly roamingActive = signal(false);
  readonly speechBubble = signal<string | null>(null);

  reducedMotion = false;
  tabHidden = false;

  private roamTl: gsap.core.Timeline | null = null;
  private bubbleTimer: ReturnType<typeof setTimeout> | null = null;
  private viewReady = false;
  private visibilityHandler: (() => void) | null = null;
  private resizeHandler: (() => void) | null = null;

  constructor() {
    effect(() => {
      const currentState = this.state.buddyState();
      if (this.viewReady) {
        this.handleAppStateChange(currentState);
      }
    });
  }

  ngAfterViewInit(): void {
    this.viewReady = true;
    this.reducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    if (typeof document !== 'undefined') {
      this.tabHidden = document.hidden;
      this.visibilityHandler = () => {
        this.tabHidden = document.hidden;
        if (document.hidden) {
          this.stopRoaming();
        } else {
          this.handleAppStateChange(this.state.buddyState());
        }
      };
      document.addEventListener('visibilitychange', this.visibilityHandler);
    }

    if (typeof window !== 'undefined') {
      this.resizeHandler = () => {
        if (this.state.buddyState() === 'idle') {
          this.handleAppStateChange('idle');
        }
      };
      window.addEventListener('resize', this.resizeHandler);
    }

    this.handleAppStateChange(this.state.buddyState());
  }

  ngOnDestroy(): void {
    this.stopRoaming();
    if (this.bubbleTimer) clearTimeout(this.bubbleTimer);
    if (this.visibilityHandler && typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.visibilityHandler);
    }
    if (this.resizeHandler && typeof window !== 'undefined') {
      window.removeEventListener('resize', this.resizeHandler);
    }
  }

  onActorHover(hovering: boolean): void {
    if (this.state.buddyState() !== 'idle' || this.reducedMotion) return;
    if (hovering) {
      this.roamTl?.pause();
      this.roamingActive.set(false);
      this.activeClip.set('idle');
    } else {
      this.roamTl?.resume();
      this.roamingActive.set(true);
      this.activeClip.set('walk');
    }
  }

  onActorClick(): void {
    this.stopRoaming();
    if (this.state.buddyState() === 'sleeping') {
      this.state.setBuddyState('idle', 'Buddy woke up and is ready!');
      this.showTemporaryBubble('Awake & ready!');
    } else {
      this.state.setBuddyState('success', 'Woof! Buddy is ready to help!', 2200);
      this.showTemporaryBubble('Woof! Ask me anything!');
    }
    this.interact.emit();
  }

  private showTemporaryBubble(text: string, durationMs = 2600): void {
    if (this.bubbleTimer) clearTimeout(this.bubbleTimer);
    this.speechBubble.set(text);
    this.bubbleTimer = setTimeout(() => {
      this.speechBubble.set(null);
      this.bubbleTimer = null;
    }, durationMs);
  }

  private stopRoaming(): void {
    this.roamingActive.set(false);
    this.roamTl?.kill();
    this.roamTl = null;
    if (this.actorBtn?.nativeElement) {
      gsap.killTweensOf(this.actorBtn.nativeElement);
    }
  }

  private getSafeBounds(): { minX: number; maxX: number } {
    const vw = typeof window !== 'undefined' ? window.innerWidth : 1024;
    const actorWidth = vw <= 640 ? 86 : 116;
    const minX = vw <= 640 ? 14 : 36;
    const maxX = Math.max(minX + 60, Math.min(vw - actorWidth - 20, 1060));
    return { minX, maxX };
  }

  private handleAppStateChange(currentState: string): void {
    this.stopRoaming();
    const actor = this.actorBtn?.nativeElement;
    if (!actor) return;

    const { minX } = this.getSafeBounds();
    if (this.reducedMotion || this.tabHidden) {
      gsap.set(actor, { x: minX });
      this.activeClip.set(currentState as BuddyRigClip);
      return;
    }

    if (currentState === 'idle') {
      this.startAutonomousRoaming(actor);
      return;
    }

    if (currentState === 'order-placed') {
      this.showTemporaryBubble('Order placed! 🎉', 4000);
    } else if (currentState === 'success') {
      this.showTemporaryBubble('Yay! Added!', 2200);
    }

    // Hold horizontal position while playing the reaction clip
    this.activeClip.set(currentState as BuddyRigClip);
  }

  private startAutonomousRoaming(actor: HTMLElement): void {
    const { minX, maxX } = this.getSafeBounds();
    const midRight = Math.round(minX + (maxX - minX) * 0.52);
    const midLeft = Math.round(minX + (maxX - minX) * 0.45);
    const leg1Sec = Math.max(2.2, (midRight - minX) / 110);
    const leg2Sec = Math.max(2.0, (maxX - midRight) / 110);
    const leg3Sec = Math.max(2.2, (maxX - midLeft) / 110);
    const leg4Sec = Math.max(2.0, (midLeft - minX) / 110);

    this.roamingActive.set(true);
    this.facing.set('right');
    this.activeClip.set('walk');
    gsap.set(actor, { x: minX });

    this.ngZone.runOutsideAngular(() => {
      const tl = gsap.timeline({ repeat: -1 });

      // 1. Walk right to midpoint
      tl.call(() => {
        this.ngZone.run(() => {
          this.facing.set('right');
          this.activeClip.set('walk');
        });
      });
      tl.to(actor, { x: midRight, duration: leg1Sec, ease: 'sine.inOut' });

      // 2. Natural hop mid-journey
      tl.call(() => {
        this.ngZone.run(() => this.activeClip.set('hop'));
      });
      tl.to(actor, { x: midRight + 32, duration: 0.72, ease: 'power1.inOut' });

      // 3. Continue walking right to destination
      tl.call(() => {
        this.ngZone.run(() => this.activeClip.set('walk'));
      });
      tl.to(actor, { x: maxX, duration: leg2Sec, ease: 'sine.inOut' });

      // 4. Pause & idle naturally at right destination
      tl.call(() => {
        this.ngZone.run(() => this.activeClip.set('idle'));
      });
      tl.to({}, { duration: 1.4 });

      // 5. Turn left & walk to mid-left
      tl.call(() => {
        this.ngZone.run(() => {
          this.facing.set('left');
          this.activeClip.set('walk');
        });
      });
      tl.to(actor, { x: midLeft, duration: leg3Sec, ease: 'sine.inOut' });

      // 6. Natural hop going left
      tl.call(() => {
        this.ngZone.run(() => this.activeClip.set('hop'));
      });
      tl.to(actor, { x: Math.max(minX, midLeft - 32), duration: 0.72, ease: 'power1.inOut' });

      // 7. Walk remaining distance left to minX
      tl.call(() => {
        this.ngZone.run(() => this.activeClip.set('walk'));
      });
      tl.to(actor, { x: minX, duration: leg4Sec, ease: 'sine.inOut' });

      // 8. Pause & idle naturally before next cycle
      tl.call(() => {
        this.ngZone.run(() => this.activeClip.set('idle'));
      });
      tl.to({}, { duration: 1.4 });

      this.roamTl = tl;
    });
  }
}
