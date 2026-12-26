import { CommonModule } from '@angular/common';
import {
  AfterViewInit,
  Component,
  ElementRef,
  Input,
  NgZone,
  OnChanges,
  OnDestroy,
  SimpleChanges,
  ViewChild,
  inject,
} from '@angular/core';
import { gsap } from 'gsap';
import { PetState } from '../models/pet-catalog';

export type BuddyRigClip = PetState | 'walk' | 'hop' | 'turn';

@Component({
  selector: 'app-buddy-rig',
  standalone: true,
  imports: [CommonModule],
  template: `
    <svg
      #svgRoot
      class="buddy-rig-svg"
      viewBox="0 0 140 130"
      width="112"
      height="104"
      role="img"
      aria-label="Buddy the Loyal Pup"
    >
      <defs>
        <radialGradient id="buddyFurGrad" cx="45%" cy="35%" r="65%">
          <stop offset="0%" stop-color="#fbbf24" />
          <stop offset="55%" stop-color="#f59e0b" />
          <stop offset="100%" stop-color="#d97706" />
        </radialGradient>
        <linearGradient id="buddyEarGrad" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stop-color="#d97706" />
          <stop offset="100%" stop-color="#b45309" />
        </linearGradient>
        <radialGradient id="buddyCreamGrad" cx="50%" cy="40%" r="60%">
          <stop offset="0%" stop-color="#fffbeb" />
          <stop offset="100%" stop-color="#fde68a" />
        </radialGradient>
        <linearGradient id="buddyCollarGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stop-color="#2563eb" />
          <stop offset="100%" stop-color="#1d4ed8" />
        </linearGradient>
      </defs>

      <!-- Natural ground shadow (no card or box) -->
      <ellipse
        #groundShadow
        cx="70"
        cy="120"
        rx="34"
        ry="7"
        fill="rgba(28, 25, 23, 0.18)"
      />

      <!-- Flip group for left/right facing -->
      <g #flipGroup>
        <!-- Whole character root for hops / sleep settle -->
        <g #charRoot>
          <!-- Tail bone -->
          <g #tailGroup id="tailGroup">
            <path
              d="M 40 84 Q 18 72 22 55 Q 28 48 34 57 Q 36 68 46 77 Z"
              fill="url(#buddyFurGrad)"
              stroke="#b45309"
              stroke-width="1.2"
            />
          </g>

          <!-- Back legs (far side & near side) -->
          <g #backLegLeft id="backLegLeft">
            <rect x="44" y="92" width="12" height="22" rx="6" fill="#d97706" />
            <ellipse cx="51" cy="114" rx="8" ry="5" fill="url(#buddyCreamGrad)" />
          </g>
          <g #backLegRight id="backLegRight">
            <rect x="56" y="93" width="12" height="22" rx="6" fill="url(#buddyFurGrad)" />
            <ellipse cx="63" cy="115" rx="8" ry="5" fill="url(#buddyCreamGrad)" />
          </g>

          <!-- Torso + Cream chest + Blue collar + Red heart pendant -->
          <g #torsoGroup id="torsoGroup">
            <!-- Body -->
            <ellipse
              cx="66"
              cy="84"
              rx="28"
              ry="20"
              fill="url(#buddyFurGrad)"
              stroke="#b45309"
              stroke-width="1.2"
            />
            <!-- Fluffy cream chest -->
            <ellipse cx="82" cy="85" rx="13" ry="14" fill="url(#buddyCreamGrad)" />
          </g>

          <!-- Front legs (far side & near side) -->
          <g #frontLegLeft id="frontLegLeft">
            <rect x="74" y="92" width="12" height="23" rx="6" fill="#d97706" />
            <ellipse cx="81" cy="115" rx="8" ry="5" fill="url(#buddyCreamGrad)" />
          </g>
          <g #frontLegRight id="frontLegRight">
            <rect x="84" y="93" width="12" height="23" rx="6" fill="url(#buddyFurGrad)" />
            <ellipse cx="91" cy="116" rx="8" ry="5" fill="url(#buddyCreamGrad)" />
          </g>

          <!-- Blue collar & Red heart pendant -->
          <g #collarGroup id="collarGroup">
            <path
              d="M 65 67 Q 82 75 96 66 Q 97 72 82 79 Q 66 74 65 67 Z"
              fill="url(#buddyCollarGrad)"
            />
            <g #heartPendant id="heartPendant">
              <path
                d="M 88 77 C 88 74, 83 74, 83 78 C 83 82, 88 85, 88 85 C 88 85, 93 82, 93 78 C 93 74, 88 74, 88 77 Z"
                fill="#dc2626"
                stroke="#991b1b"
                stroke-width="0.8"
              />
            </g>
          </g>

          <!-- Head + Ears + Eyes + Muzzle -->
          <g #headGroup id="headGroup">
            <!-- Far (left) floppy ear -->
            <g #earLeft id="earLeft">
              <path
                d="M 64 28 Q 48 34 46 58 Q 47 68 56 66 Q 63 58 66 42 Z"
                fill="url(#buddyEarGrad)"
                stroke="#92400e"
                stroke-width="1"
              />
            </g>

            <!-- Head sphere -->
            <ellipse
              cx="84"
              cy="44"
              rx="25"
              ry="23"
              fill="url(#buddyFurGrad)"
              stroke="#b45309"
              stroke-width="1.2"
            />
            <!-- Cream forehead blaze -->
            <ellipse cx="87" cy="34" rx="7" ry="11" fill="url(#buddyCreamGrad)" opacity="0.9" />

            <!-- Cream muzzle -->
            <ellipse cx="94" cy="52" rx="15" ry="11" fill="url(#buddyCreamGrad)" />
            <!-- Nose -->
            <ellipse cx="100" cy="48" rx="4.5" ry="3.2" fill="#1c1917" />
            <ellipse cx="99" cy="47" rx="1.4" ry="0.9" fill="#ffffff" opacity="0.65" />

            <!-- Mouth / happy smile -->
            <path
              #mouthPath
              d="M 90 55 Q 95 60 100 55"
              fill="none"
              stroke="#78350f"
              stroke-width="1.8"
              stroke-linecap="round"
            />

            <!-- Glossy blue eyes -->
            <g #eyesGroup id="eyesGroup">
              <g #eyeLeft>
                <ellipse cx="77" cy="41" rx="5.2" ry="6" fill="#ffffff" />
                <ellipse cx="78" cy="41" rx="3.9" ry="4.7" fill="#2563eb" />
                <circle cx="78.5" cy="41.5" r="2.1" fill="#0f172a" />
                <circle cx="79.5" cy="39.5" r="1.4" fill="#ffffff" />
              </g>
              <g #eyeRight>
                <ellipse cx="95" cy="41" rx="5.2" ry="6" fill="#ffffff" />
                <ellipse cx="96" cy="41" rx="3.9" ry="4.7" fill="#2563eb" />
                <circle cx="96.5" cy="41.5" r="2.1" fill="#0f172a" />
                <circle cx="97.5" cy="39.5" r="1.4" fill="#ffffff" />
              </g>
              <!-- Eyelids for natural blinking & sleeping -->
              <ellipse
                #eyelidLeft
                id="eyelidLeft"
                cx="77"
                cy="41"
                rx="5.6"
                ry="6.4"
                fill="#f59e0b"
              />
              <ellipse
                #eyelidRight
                id="eyelidRight"
                cx="95"
                cy="41"
                rx="5.6"
                ry="6.4"
                fill="#f59e0b"
              />
            </g>

            <!-- Near (right) floppy ear -->
            <g #earRight id="earRight">
              <path
                d="M 69 32 Q 56 42 58 65 Q 62 72 70 65 Q 74 52 74 37 Z"
                fill="url(#buddyEarGrad)"
                stroke="#92400e"
                stroke-width="1"
              />
            </g>
          </g>
        </g>
      </g>
    </svg>
  `,
  styles: [
    `
      :host {
        display: inline-block;
        line-height: 0;
        background: transparent;
      }
      .buddy-rig-svg {
        display: block;
        overflow: visible;
        background: transparent;
        filter: drop-shadow(0 2px 6px rgba(28, 25, 23, 0.14));
      }
    `,
  ],
})
export class BuddyRigComponent implements AfterViewInit, OnChanges, OnDestroy {
  private readonly ngZone = inject(NgZone);

  @Input() clip: BuddyRigClip = 'idle';
  @Input() facing: 'right' | 'left' = 'right';
  @Input() reducedMotion = false;
  @Input() paused = false;

  @ViewChild('groundShadow') groundShadow?: ElementRef<SVGEllipseElement>;
  @ViewChild('flipGroup') flipGroup?: ElementRef<SVGGElement>;
  @ViewChild('charRoot') charRoot?: ElementRef<SVGGElement>;
  @ViewChild('tailGroup') tailGroup?: ElementRef<SVGGElement>;
  @ViewChild('backLegLeft') backLegLeft?: ElementRef<SVGGElement>;
  @ViewChild('backLegRight') backLegRight?: ElementRef<SVGGElement>;
  @ViewChild('frontLegLeft') frontLegLeft?: ElementRef<SVGGElement>;
  @ViewChild('frontLegRight') frontLegRight?: ElementRef<SVGGElement>;
  @ViewChild('torsoGroup') torsoGroup?: ElementRef<SVGGElement>;
  @ViewChild('collarGroup') collarGroup?: ElementRef<SVGGElement>;
  @ViewChild('heartPendant') heartPendant?: ElementRef<SVGGElement>;
  @ViewChild('headGroup') headGroup?: ElementRef<SVGGElement>;
  @ViewChild('earLeft') earLeft?: ElementRef<SVGGElement>;
  @ViewChild('earRight') earRight?: ElementRef<SVGGElement>;
  @ViewChild('eyelidLeft') eyelidLeft?: ElementRef<SVGEllipseElement>;
  @ViewChild('eyelidRight') eyelidRight?: ElementRef<SVGEllipseElement>;

  private clipTl: gsap.core.Timeline | null = null;
  private blinkTl: gsap.core.Timeline | null = null;
  private viewReady = false;

  ngAfterViewInit(): void {
    this.viewReady = true;
    this.initPivots();
    this.applyFacing();
    this.startBlinkLoop();
    this.playClip();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (!this.viewReady) return;
    if (changes['facing']) {
      this.applyFacing();
    }
    if (changes['clip'] || changes['reducedMotion'] || changes['paused']) {
      this.playClip();
    }
  }

  ngOnDestroy(): void {
    this.killTimelines();
  }

  private initPivots(): void {
    const setOrigin = (el: ElementRef<SVGElement> | undefined, origin: string) => {
      if (el?.nativeElement) gsap.set(el.nativeElement, { svgOrigin: origin });
    };
    setOrigin(this.flipGroup, '70 85');
    setOrigin(this.charRoot, '70 115');
    setOrigin(this.tailGroup, '42 80');
    setOrigin(this.backLegLeft, '50 94');
    setOrigin(this.backLegRight, '62 94');
    setOrigin(this.frontLegLeft, '80 94');
    setOrigin(this.frontLegRight, '90 94');
    setOrigin(this.torsoGroup, '68 84');
    setOrigin(this.heartPendant, '88 76');
    setOrigin(this.headGroup, '82 62');
    setOrigin(this.earLeft, '64 32');
    setOrigin(this.earRight, '70 34');
    setOrigin(this.eyelidLeft, '77 35');
    setOrigin(this.eyelidRight, '95 35');
    setOrigin(this.groundShadow, '70 120');
  }

  private applyFacing(): void {
    const el = this.flipGroup?.nativeElement;
    if (!el) return;
    const targetScaleX = this.facing === 'left' ? -1 : 1;
    if (this.reducedMotion) {
      gsap.set(el, { scaleX: targetScaleX });
    } else {
      gsap.to(el, { scaleX: targetScaleX, duration: 0.18, ease: 'power2.out' });
    }
  }

  private killTimelines(): void {
    this.clipTl?.kill();
    this.clipTl = null;
    this.blinkTl?.kill();
    this.blinkTl = null;
  }

  private startBlinkLoop(): void {
    const l = this.eyelidLeft?.nativeElement;
    const r = this.eyelidRight?.nativeElement;
    if (!l || !r || this.reducedMotion) return;

    this.ngZone.runOutsideAngular(() => {
      gsap.set([l, r], { scaleY: 0 });
      const tl = gsap.timeline({ repeat: -1, repeatDelay: 2.8 });
      tl.to([l, r], { scaleY: 1, duration: 0.08, ease: 'power1.in' }).to([l, r], {
        scaleY: 0,
        duration: 0.1,
        ease: 'power1.out',
      });
      this.blinkTl = tl;
    });
  }

  private resetPose(): void {
    const targets = [
      this.charRoot?.nativeElement,
      this.tailGroup?.nativeElement,
      this.backLegLeft?.nativeElement,
      this.backLegRight?.nativeElement,
      this.frontLegLeft?.nativeElement,
      this.frontLegRight?.nativeElement,
      this.torsoGroup?.nativeElement,
      this.heartPendant?.nativeElement,
      this.headGroup?.nativeElement,
      this.earLeft?.nativeElement,
      this.earRight?.nativeElement,
      this.groundShadow?.nativeElement,
    ].filter(Boolean) as SVGElement[];
    gsap.killTweensOf(targets);
    gsap.set(targets, { x: 0, y: 0, rotation: 0, scaleX: 1, scaleY: 1 });
  }

  private playClip(): void {
    this.clipTl?.kill();
    this.clipTl = null;
    this.resetPose();

    const lLid = this.eyelidLeft?.nativeElement;
    const rLid = this.eyelidRight?.nativeElement;
    if (lLid && rLid) {
      gsap.set([lLid, rLid], { scaleY: this.clip === 'sleeping' ? 1 : 0 });
    }

    if (this.reducedMotion || this.paused) {
      return;
    }

    const tail = this.tailGroup?.nativeElement;
    const bl = this.backLegLeft?.nativeElement;
    const br = this.backLegRight?.nativeElement;
    const fl = this.frontLegLeft?.nativeElement;
    const fr = this.frontLegRight?.nativeElement;
    const torso = this.torsoGroup?.nativeElement;
    const heart = this.heartPendant?.nativeElement;
    const head = this.headGroup?.nativeElement;
    const earL = this.earLeft?.nativeElement;
    const earR = this.earRight?.nativeElement;
    const root = this.charRoot?.nativeElement;
    const shadow = this.groundShadow?.nativeElement;
    if (!tail || !bl || !br || !fl || !fr || !torso || !heart || !head || !earL || !earR || !root || !shadow) {
      return;
    }

    this.ngZone.runOutsideAngular(() => {
      const tl = gsap.timeline({ repeat: -1 });

      switch (this.clip) {
        case 'walk': {
          // 4-beat alternating quadruped walk gait + body bob + ear bounce + tail wag
          tl.to(fr, { rotation: 26, y: -4, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0)
            .to(bl, { rotation: 24, y: -3, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0)
            .to(fl, { rotation: -24, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0)
            .to(br, { rotation: -24, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0)
            .to(fl, { rotation: 26, y: -4, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0.36)
            .to(br, { rotation: 24, y: -3, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0.36)
            .to(fr, { rotation: -24, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0.36)
            .to(bl, { rotation: -24, duration: 0.18, yoyo: true, repeat: 1, ease: 'sine.inOut' }, 0.36)
            .to(torso, { y: -3, duration: 0.18, yoyo: true, repeat: 3, ease: 'sine.inOut' }, 0)
            .to(head, { y: -3, rotation: 3, duration: 0.18, yoyo: true, repeat: 3, ease: 'sine.inOut' }, 0)
            .to([earL, earR], { rotation: -10, duration: 0.18, yoyo: true, repeat: 3, ease: 'sine.inOut' }, 0)
            .to(heart, { rotation: 10, duration: 0.18, yoyo: true, repeat: 3, ease: 'sine.inOut' }, 0)
            .to(tail, { rotation: 22, duration: 0.18, yoyo: true, repeat: 3, ease: 'sine.inOut' }, 0);
          break;
        }
        case 'hop': {
          // Anticipation crouch -> airborne tuck -> squash landing
          tl.to(root, { y: 4, scaleY: 0.9, scaleX: 1.06, duration: 0.12, ease: 'power1.in' })
            .to([fl, fr, bl, br], { rotation: -18, duration: 0.12 }, 0)
            .to(root, { y: -22, scaleY: 1.08, scaleX: 0.95, duration: 0.24, ease: 'power2.out' })
            .to(shadow, { scaleX: 0.65, opacity: 0.45, duration: 0.24 }, 0.12)
            .to([earL, earR], { rotation: -18, duration: 0.22 }, 0.12)
            .to([fl, fr], { rotation: 22, duration: 0.22 }, 0.12)
            .to([bl, br], { rotation: -26, duration: 0.22 }, 0.12)
            .to(root, { y: 3, scaleY: 0.92, scaleX: 1.05, duration: 0.2, ease: 'power2.in' })
            .to(shadow, { scaleX: 1, opacity: 1, duration: 0.2 }, 0.36)
            .to([earL, earR, fl, fr, bl, br], { rotation: 0, duration: 0.2 }, 0.36)
            .to(root, { y: 0, scaleY: 1, scaleX: 1, duration: 0.14, ease: 'power1.out' });
          break;
        }
        case 'listening': {
          tl.to(head, { rotation: 11, y: -2, duration: 0.35, ease: 'power2.out' })
            .to(earL, { rotation: -14, duration: 0.35 }, 0)
            .to(earR, { rotation: 14, duration: 0.35 }, 0)
            .to(tail, { rotation: 18, duration: 0.35, yoyo: true, repeat: -1, ease: 'sine.inOut' }, 0);
          break;
        }
        case 'typing': {
          tl.to(head, { y: -4, rotation: -5, duration: 0.18, yoyo: true, repeat: -1, ease: 'power1.inOut' })
            .to([fl, fr], { y: -4, rotation: 12, duration: 0.18, yoyo: true, repeat: -1 }, 0)
            .to(tail, { rotation: 24, duration: 0.16, yoyo: true, repeat: -1 }, 0);
          break;
        }
        case 'thinking': {
          tl.to(head, { rotation: -10, y: -3, duration: 0.9, yoyo: true, repeat: -1, ease: 'sine.inOut' })
            .to(earL, { rotation: 8, duration: 0.9, yoyo: true, repeat: -1, ease: 'sine.inOut' }, 0)
            .to(torso, { scaleY: 1.03, duration: 1.2, yoyo: true, repeat: -1, ease: 'sine.inOut' }, 0);
          break;
        }
        case 'searching': {
          tl.to(head, { rotation: 14, x: 4, duration: 0.45, ease: 'sine.inOut' })
            .to(head, { rotation: -14, x: -3, duration: 0.7, ease: 'sine.inOut' })
            .to(head, { rotation: 0, x: 0, duration: 0.45, ease: 'sine.inOut' })
            .to([earL, earR], { rotation: -12, duration: 0.4, yoyo: true, repeat: 3 }, 0)
            .to(tail, { rotation: 20, duration: 0.25, yoyo: true, repeat: 5 }, 0);
          break;
        }
        case 'success': {
          tl.to(root, { y: -18, scaleY: 1.07, duration: 0.22, yoyo: true, repeat: 3, ease: 'power1.out' })
            .to(shadow, { scaleX: 0.7, duration: 0.22, yoyo: true, repeat: 3 }, 0)
            .to(tail, { rotation: 30, duration: 0.12, yoyo: true, repeat: 7 }, 0)
            .to([earL, earR], { rotation: -16, duration: 0.22, yoyo: true, repeat: 3 }, 0);
          break;
        }
        case 'order-placed': {
          tl.to(root, { y: -22, rotation: 5, duration: 0.24, yoyo: true, repeat: -1, ease: 'power1.out' })
            .to(shadow, { scaleX: 0.65, duration: 0.24, yoyo: true, repeat: -1 }, 0)
            .to(tail, { rotation: 32, duration: 0.1, yoyo: true, repeat: -1 }, 0)
            .to([fl, fr], { rotation: 28, duration: 0.24, yoyo: true, repeat: -1 }, 0)
            .to([earL, earR], { rotation: -20, duration: 0.24, yoyo: true, repeat: -1 }, 0);
          break;
        }
        case 'sleeping': {
          tl.to(root, { y: 8, duration: 0.4, ease: 'power2.out' })
            .to(head, { y: 7, rotation: 14, duration: 0.4 }, 0)
            .to(torso, { scaleY: 1.04, scaleX: 1.02, duration: 1.8, yoyo: true, repeat: -1, ease: 'sine.inOut' });
          break;
        }
        case 'idle':
        default: {
          tl.to(torso, { scaleY: 1.03, y: -1.5, duration: 1.3, yoyo: true, repeat: -1, ease: 'sine.inOut' }, 0)
            .to(head, { y: -2, rotation: 4, duration: 1.6, yoyo: true, repeat: -1, ease: 'sine.inOut' }, 0)
            .to(tail, { rotation: 20, duration: 0.35, yoyo: true, repeat: -1, ease: 'sine.inOut' }, 0)
            .to([earL, earR], { rotation: -5, duration: 1.6, yoyo: true, repeat: -1, ease: 'sine.inOut' }, 0);
          break;
        }
      }

      this.clipTl = tl;
    });
  }
}
