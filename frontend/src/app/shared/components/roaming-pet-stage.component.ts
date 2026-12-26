import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  Component,
  ElementRef,
  EventEmitter,
  Input,
  OnDestroy,
  Output,
  ViewChild,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { gsap } from 'gsap';
import { PET_STATE_LABELS, resolvePetStateImage } from '../models/pet-catalog';
import { AppStateService } from '../state/app-state.service';

@Component({
  selector: 'app-roaming-pet-stage',
  standalone: true,
  imports: [CommonModule],
  template: `
    @if (!modalOpen) {
      <div
        class="roaming-lane"
        [attr.data-state]="state.buddyState()"
        [attr.data-roaming]="roamingActive()"
        aria-live="polite"
      >
        <button
          #actorBtn
          type="button"
          class="roaming-pet-actor"
          [attr.data-state]="state.buddyState()"
          [attr.data-facing]="facing()"
          [attr.aria-label]="
            pet().name + ' (' + stateLabel() + '). Click to chat with ' + pet().name
          "
          (mouseenter)="onActorHover(true)"
          (mouseleave)="onActorHover(false)"
          (click)="onActorClick()"
        >
          <span class="roaming-tooltip" aria-hidden="true">
            {{ pet().name }} · {{ stateLabel() }}
          </span>

          <span #motionBody class="roaming-body">
            <span #flipWrap class="roaming-flip">
              @if (imageSrc() && !imageFailed()) {
                <img
                  class="roaming-img"
                  [src]="imageSrc()!"
                  [alt]="pet().name + ' ' + pet().title + ' — ' + stateLabel()"
                  width="76"
                  height="76"
                  (error)="imageFailed.set(true)"
                />
              } @else {
                <span class="roaming-emblem">{{ pet().monogram }}</span>
              }
            </span>
          </span>

          @switch (state.buddyState()) {
            @case ('listening') {
              <span class="lane-fx lane-fx-ring" aria-hidden="true"></span>
            }
            @case ('typing') {
              <span class="lane-fx lane-fx-typing" aria-hidden="true">•••</span>
            }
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
        bottom: 10px;
        height: 104px;
        pointer-events: none;
        z-index: 40;
      }
      .roaming-pet-actor {
        position: absolute;
        left: 0;
        bottom: 4px;
        width: 82px;
        height: 82px;
        padding: 4px;
        border-radius: 22px;
        border: 2px solid var(--accent);
        background: rgba(255, 255, 255, 0.96);
        box-shadow: 0 8px 22px rgba(28, 25, 23, 0.16);
        pointer-events: auto;
        cursor: pointer;
        display: grid;
        place-items: center;
        will-change: transform;
      }
      .roaming-pet-actor:focus-visible {
        outline: 3px solid var(--accent);
        outline-offset: 3px;
      }
      .roaming-body,
      .roaming-flip {
        width: 100%;
        height: 100%;
        display: grid;
        place-items: center;
        will-change: transform;
      }
      .roaming-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
        border-radius: 16px;
        user-select: none;
        pointer-events: none;
      }
      .roaming-emblem {
        font-size: 2.2rem;
        line-height: 1;
      }
      .roaming-tooltip {
        position: absolute;
        top: -24px;
        left: 50%;
        transform: translateX(-50%);
        white-space: nowrap;
        font-size: 0.7rem;
        font-weight: 700;
        padding: 2px 7px;
        border-radius: 999px;
        background: var(--ink);
        color: #fff;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
        pointer-events: none;
      }
      .lane-fx {
        position: absolute;
        pointer-events: none;
        font-size: 0.95rem;
        font-weight: 800;
      }
      .lane-fx-ring {
        inset: -5px;
        border-radius: 26px;
        border: 2px solid var(--accent);
        opacity: 0.7;
      }
      .lane-fx-typing {
        bottom: -4px;
        right: -4px;
        background: var(--accent);
        color: #fff;
        font-size: 0.65rem;
        padding: 1px 6px;
        border-radius: 999px;
      }
      .lane-fx-thought,
      .lane-fx-search,
      .lane-fx-sparkle,
      .lane-fx-celebrate,
      .lane-fx-zzz {
        top: -10px;
        right: -8px;
      }
      .lane-fx-zzz {
        color: #2563eb;
        font-size: 0.8rem;
        background: #eff6ff;
        padding: 1px 5px;
        border-radius: 8px;
      }
      @media (max-width: 640px) {
        .roaming-lane {
          height: 74px;
          bottom: 4px;
        }
        .roaming-pet-actor {
          width: 58px;
          height: 58px;
          border-radius: 16px;
        }
        .roaming-tooltip {
          font-size: 0.62rem;
          top: -20px;
        }
      }
      @media (prefers-reduced-motion: reduce) {
        .roaming-pet-actor,
        .roaming-body,
        .roaming-flip {
          transition: none !important;
        }
      }
    `,
  ],
})
export class RoamingPetStageComponent implements AfterViewInit, OnDestroy {
  readonly state = inject(AppStateService);

  @Input() modalOpen = false;
  @Output() interact = new EventEmitter<void>();

  @ViewChild('actorBtn') actorBtn?: ElementRef<HTMLButtonElement>;
  @ViewChild('motionBody') motionBody?: ElementRef<HTMLSpanElement>;
  @ViewChild('flipWrap') flipWrap?: ElementRef<HTMLSpanElement>;

  readonly pet = this.state.selectedPet;
  readonly imageSrc = computed(() => resolvePetStateImage(this.pet(), this.state.buddyState()));
  readonly stateLabel = computed(() => PET_STATE_LABELS[this.state.buddyState()]);
  readonly facing = signal<'right' | 'left'>('right');
  readonly roamingActive = signal(false);
  readonly imageFailed = signal(false);

  private roamTl: gsap.core.Timeline | null = null;
  private stateTl: gsap.core.Timeline | null = null;
  private viewReady = false;
  private reducedMotion = false;
  private visibilityHandler: (() => void) | null = null;
  private resizeHandler: (() => void) | null = null;

  constructor() {
    effect(() => {
      const currentState = this.state.buddyState();
      this.imageSrc();
      this.imageFailed.set(false);
      if (this.viewReady) {
        this.applyStateAnimation(currentState);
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
      this.visibilityHandler = () => {
        if (document.hidden) {
          this.killTimelines();
        } else {
          this.applyStateAnimation(this.state.buddyState());
        }
      };
      document.addEventListener('visibilitychange', this.visibilityHandler);
    }

    if (typeof window !== 'undefined') {
      this.resizeHandler = () => {
        if (this.state.buddyState() === 'idle') {
          this.applyStateAnimation('idle');
        }
      };
      window.addEventListener('resize', this.resizeHandler);
    }

    this.applyStateAnimation(this.state.buddyState());
  }

  ngOnDestroy(): void {
    this.killTimelines();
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
    } else {
      this.roamTl?.resume();
      this.roamingActive.set(true);
    }
  }

  onActorClick(): void {
    this.killTimelines();
    if (this.state.buddyState() === 'sleeping') {
      this.state.setBuddyState('idle', `${this.pet().name} woke up and is ready!`);
    } else {
      this.state.setBuddyState('success', `Woof! ${this.pet().name} is ready to help!`, 2200);
    }
    this.interact.emit();
  }

  private killTimelines(): void {
    this.roamingActive.set(false);
    this.roamTl?.kill();
    this.roamTl = null;
    this.stateTl?.kill();
    this.stateTl = null;
    if (this.actorBtn?.nativeElement) gsap.killTweensOf(this.actorBtn.nativeElement);
    if (this.motionBody?.nativeElement) gsap.killTweensOf(this.motionBody.nativeElement);
    if (this.flipWrap?.nativeElement) gsap.killTweensOf(this.flipWrap.nativeElement);
  }

  private getSafeBounds(): { minX: number; maxX: number } {
    const vw = typeof window !== 'undefined' ? window.innerWidth : 1024;
    const actorWidth = vw <= 640 ? 64 : 92;
    const minX = vw <= 640 ? 18 : 36;
    const maxX = Math.max(minX + 60, Math.min(vw - actorWidth - 20, 1060));
    return { minX, maxX };
  }

  private applyStateAnimation(currentState: string): void {
    this.killTimelines();
    const actor = this.actorBtn?.nativeElement;
    const body = this.motionBody?.nativeElement;
    const flip = this.flipWrap?.nativeElement;
    if (!actor || !body || !flip) return;

    const { minX } = this.getSafeBounds();
    if (this.reducedMotion || (typeof document !== 'undefined' && document.hidden)) {
      gsap.set(actor, { x: minX, y: 0 });
      gsap.set(body, { y: 0, rotation: 0, scale: 1 });
      return;
    }

    if (currentState === 'idle') {
      this.startRoamingLoop(actor, body, flip);
      return;
    }

    // Hold horizontal position while reacting to interaction/state
    this.stateTl = gsap.timeline();
    if (currentState === 'listening') {
      this.stateTl.to(body, {
        y: -4,
        rotation: -6,
        scale: 1.05,
        duration: 0.25,
        ease: 'power2.out',
      });
    } else if (currentState === 'typing') {
      this.stateTl.to(body, {
        y: -12,
        scaleY: 0.96,
        duration: 0.22,
        repeat: -1,
        yoyo: true,
        ease: 'power1.inOut',
      });
    } else if (currentState === 'thinking') {
      this.stateTl.to(body, {
        y: -8,
        rotation: 4,
        duration: 0.85,
        repeat: -1,
        yoyo: true,
        ease: 'sine.inOut',
      });
    } else if (currentState === 'searching') {
      this.stateTl
        .to(actor, { x: '+=24', duration: 0.45, ease: 'sine.inOut', yoyo: true, repeat: -1 })
        .to(body, { y: -8, rotation: -4, duration: 0.25, yoyo: true, repeat: -1 }, 0);
    } else if (currentState === 'success') {
      this.stateTl.to(body, {
        y: -20,
        scaleY: 1.08,
        duration: 0.24,
        repeat: 3,
        yoyo: true,
        ease: 'power1.out',
      });
    } else if (currentState === 'order-placed') {
      this.stateTl.to(body, {
        y: -22,
        rotation: 6,
        scale: 1.08,
        duration: 0.26,
        repeat: -1,
        yoyo: true,
        ease: 'power1.out',
      });
    } else if (currentState === 'sleeping') {
      this.stateTl.to(body, {
        y: 3,
        scale: 0.97,
        rotation: 0,
        duration: 1.8,
        repeat: -1,
        yoyo: true,
        ease: 'sine.inOut',
      });
    }
  }

  private startRoamingLoop(
    actor: HTMLElement,
    body: HTMLElement,
    flip: HTMLElement,
  ): void {
    const { minX, maxX } = this.getSafeBounds();
    const travelSec = Math.max(3.2, Math.min(7.5, (maxX - minX) / 120));
    const hopCount = Math.max(5, Math.round(travelSec / 0.36));
    const hopDur = travelSec / (hopCount * 2);

    this.roamingActive.set(true);
    gsap.set(actor, { x: minX, y: 0 });
    gsap.set(body, { y: 0, rotation: 0, scale: 1 });
    gsap.set(flip, { scaleX: 1 });
    this.facing.set('right');

    const tl = gsap.timeline({ repeat: -1 });

    // Leg 1: Hop from left -> right
    tl.add(() => {
      this.facing.set('right');
      gsap.set(flip, { scaleX: 1 });
    });
    tl.to(actor, { x: maxX, duration: travelSec, ease: 'sine.inOut' }, 'legRight');
    tl.to(
      body,
      {
        y: -16,
        scaleY: 1.05,
        duration: hopDur,
        repeat: hopCount * 2 - 1,
        yoyo: true,
        ease: 'power1.out',
      },
      'legRight',
    );
    // Natural pause + gentle idle breathing at right destination
    tl.to(body, { y: -3, duration: 0.55, repeat: 1, yoyo: true, ease: 'sine.inOut' });

    // Leg 2: Reverse direction & hop from right -> left
    tl.add(() => {
      this.facing.set('left');
      gsap.set(flip, { scaleX: -1 });
    });
    tl.to(actor, { x: minX, duration: travelSec, ease: 'sine.inOut' }, 'legLeft');
    tl.to(
      body,
      {
        y: -16,
        scaleY: 1.05,
        duration: hopDur,
        repeat: hopCount * 2 - 1,
        yoyo: true,
        ease: 'power1.out',
      },
      'legLeft',
    );
    // Natural pause at left destination before next cycle
    tl.to(body, { y: -3, duration: 0.55, repeat: 1, yoyo: true, ease: 'sine.inOut' });

    this.roamTl = tl;
  }
}
