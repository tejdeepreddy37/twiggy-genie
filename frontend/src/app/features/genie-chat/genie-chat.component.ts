import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnDestroy, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import {
  ChatResponse,
  ChatToolActionOut,
  ConversationMessageOut,
  OrderPreviewResponse,
} from '../../core/models/api.models';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { resolvePetStateImage } from '../../shared/models/pet-catalog';
import { AppStateService } from '../../shared/state/app-state.service';
import { ActiveTab } from '../workspace/workspace.component';

interface DisplayTurnTrace {
  userMessageId: string;
  toolActions: ChatToolActionOut[];
  usage: { input_tokens: number; output_tokens: number };
  deduplicated: boolean;
}

@Component({
  selector: 'app-genie-chat',
  standalone: true,
  imports: [CommonModule, FormsModule, PaiseToRupeesPipe],
  template: `
    <div class="chat-shell card">
      <div class="chat-header">
        <div class="chat-title-wrap">
          <div class="pet-avatar-pill">
            @if (petAvatarSrc(); as src) {
              <img [src]="src" [alt]="state.selectedPet().name" width="32" height="32" />
            }
            <div>
              <h2 style="margin:0;font-size:1.12rem;">Twiggy Genie Assistant</h2>
              <p class="muted" style="margin:0.1rem 0 0;font-size:0.8rem;">
                With {{ state.selectedPet().name }} · MCP tool execution &amp; server-enforced safety rules
              </p>
            </div>
          </div>
        </div>
        <div class="session-controls">
          <select
            class="select"
            style="max-width:210px;"
            [ngModel]="state.activeSessionId() || ''"
            (ngModelChange)="selectSession($event)"
            aria-label="Conversation Sessions"
          >
            <option value="">Start / Auto-create session</option>
            @for (s of state.conversations(); track s.id) {
              <option [value]="s.id">
                Session {{ s.id.slice(0, 8) }} ({{ s.message_count }} msgs)
              </option>
            }
          </select>
          <button type="button" class="btn btn-secondary btn-sm" (click)="startNewSession()">
            New Chat
          </button>
        </div>
      </div>

      <div class="quick-prompts">
        @for (prompt of quickPrompts; track prompt) {
          <button
            type="button"
            class="chip-btn"
            (click)="draft = prompt; state.setBuddyState('listening', 'Ready when you hit Send!')"
          >
            {{ prompt }}
          </button>
        }
      </div>

      <div class="messages-pane" aria-live="polite">
        @if (loadingHistory()) {
          <p class="muted">Loading conversation history...</p>
        } @else if (!messages().length) {
          <div class="welcome-panel">
            <div class="welcome-hero">
              @if (petAvatarSrc(); as src) {
                <img [src]="src" [alt]="state.selectedPet().name" class="welcome-pet" />
              }
              <div>
                <span class="badge badge-lavender">{{ state.selectedPet().name }} · Ready</span>
                <h3 style="margin:0.35rem 0 0.2rem;font-size:1.05rem;">
                  What are you craving today?
                </h3>
                <p class="muted" style="margin:0;font-size:0.85rem;">
                  Ask Genie to search open restaurants, filter by your
                  <strong>{{ state.profile()?.diet || 'veg' }}</strong> diet, build a cart, or preview your order.
                </p>
              </div>
            </div>
            <div class="starter-grid">
              @for (card of starterCards; track card.title) {
                <button
                  type="button"
                  class="starter-card"
                  (click)="draft = card.prompt; state.setBuddyState('listening', 'Ready when you hit Send!')"
                >
                  <strong>{{ card.title }}</strong>
                  <span class="muted">{{ card.subtitle }}</span>
                </button>
              }
            </div>
          </div>
        } @else {
          @for (msg of messages(); track msg.id) {
            <div class="msg-bubble" [class.msg-user]="msg.role === 'user'" [class.msg-assistant]="msg.role === 'assistant'">
              <div class="msg-meta">
                <strong>{{ msg.role === 'user' ? 'You' : 'Twiggy Genie' }}</strong>
                <span>#{{ msg.sequence_no }}</span>
              </div>
              @if (msg.role === 'assistant') {
                <div class="md-body" [innerHTML]="renderMarkdown(msg.content)"></div>
              } @else {
                <div style="white-space:pre-wrap;">{{ msg.content }}</div>
              }
            </div>
          }
        }

        @if (sending()) {
          <div class="msg-bubble msg-assistant">
            <div class="msg-meta">
              <strong>Twiggy Genie</strong>
              <span>Thinking...</span>
            </div>
            @if (streamingTools().length) {
              <div class="trace-list" style="margin-bottom:0.4rem;">
                @for (t of streamingTools(); track $index) {
                  <div class="trace-item">
                    <span class="badge" [class.badge-veg]="t.status === 'ok'" [class.badge-nonveg]="t.status === 'error'" [class.badge-neutral]="t.status === 'running'">
                      {{ t.tool_name }} ({{ t.status }})
                    </span>
                    @if (t.summary) {
                      <span class="muted" style="font-size:0.8rem;">{{ t.summary }}</span>
                    }
                  </div>
                }
              </div>
            }
            @if (streamingReply()) {
              <div class="md-body" [innerHTML]="renderMarkdown(streamingReply())"></div>
            } @else {
              <div class="typing-row">
                <span class="dot"></span><span class="dot"></span><span class="dot"></span>
                <span class="muted" style="font-size:0.82rem;">Genie is verifying constraints &amp; running tools...</span>
              </div>
            }
          </div>
        }
      </div>

      <div class="assistant-shortcuts" aria-label="Quick app navigation">
        <button type="button" class="chip-btn" (click)="navigateTab.emit('catalog')">🔍 Discover Menus</button>
        <button type="button" class="chip-btn" (click)="navigateTab.emit('cart')">🛒 Open My Cart</button>
        <button type="button" class="chip-btn" (click)="navigateTab.emit('planner')">🗓️ Meal Planner</button>
        <button type="button" class="chip-btn" (click)="navigateTab.emit('profile')">⚙️ Diet &amp; Address</button>
      </div>

      @if (latestTrace(); as trace) {
        <details class="trace-box" open>
          <summary>
            Visible Tool-Call Trace ({{ trace.toolActions.length }} call(s)) · tokens
            {{ trace.usage.input_tokens }}/{{ trace.usage.output_tokens }}
            @if (trace.deduplicated) {
              · <span class="badge badge-neutral">Deduplicated Retry</span>
            }
          </summary>
          @if (!trace.toolActions.length) {
            <div class="muted" style="font-size:0.83rem;margin-top:0.4rem;">
              No backend tools invoked on this turn.
            </div>
          } @else {
            <div class="trace-list">
              @for (action of trace.toolActions; track $index) {
                <div class="trace-item">
                  <span class="badge" [class.badge-veg]="action.status === 'ok'" [class.badge-nonveg]="action.status === 'error'">
                    {{ action.tool_name }} ({{ action.status }})
                  </span>
                  <span class="muted" style="font-size:0.83rem;">{{ action.summary }}</span>
                </div>
              }
            </div>
          }
        </details>
      }

      @if (state.pendingPreview(); as preview) {
        <div class="preview-card">
          <div>
            <strong>Order Preview Ready: {{ preview.total_paise | paiseToRupees }}</strong>
            <div class="muted" style="font-size:0.82rem;">
              {{ preview.restaurant.name }} · {{ preview.items.length }} item(s) · ETA
              {{ preview.eta.eta_minutes }} min
              @if (preview.requires_high_value_ack) {
                · Requires High-Value Re-Confirmation
              }
            </div>
          </div>
          <button
            type="button"
            class="btn btn-primary btn-sm"
            (click)="openPreviewModal.emit(preview)"
          >
            Review & Confirm
          </button>
        </div>
      }

      @if (errorMsg()) {
        <div class="banner-error retry-bar">
          <span>{{ errorMsg() }}</span>
          @if (failedDraft()) {
            <button type="button" class="btn btn-secondary btn-sm" (click)="retryLastFailed()">
              Retry Safely (Same Message ID)
            </button>
          }
        </div>
      }

      <form (ngSubmit)="send()" class="composer">
        <input
          class="input"
          type="text"
          name="draft"
          [(ngModel)]="draft"
          (focus)="state.setBuddyState('listening')"
          (input)="state.setBuddyState('listening')"
          placeholder="Ask Twiggy Genie (e.g. Find South Indian restaurants, swap dishes, preview order)..."
          [disabled]="sending()"
        />
        @if (sending()) {
          <button type="button" class="btn btn-secondary" (click)="cancelStream()">
            Stop
          </button>
        } @else {
          <button type="submit" class="btn btn-primary" [disabled]="!draft.trim()">
            Send
          </button>
        }
      </form>
    </div>
  `,
  styles: [
    `
      .chat-shell {
        display: flex;
        flex-direction: column;
        gap: 0.75rem;
      }
      .chat-header {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.75rem;
        flex-wrap: wrap;
      }
      .pet-avatar-pill {
        display: flex;
        align-items: center;
        gap: 0.6rem;
      }
      .pet-avatar-pill img {
        border-radius: 10px;
        background: var(--accent-soft);
        object-fit: contain;
      }
      .session-controls {
        display: flex;
        gap: 0.45rem;
        align-items: center;
        flex-wrap: wrap;
      }
      .quick-prompts {
        display: flex;
        flex-wrap: wrap;
        gap: 0.4rem;
      }
      .chip-btn {
        border: 1px solid var(--border);
        background: var(--surface-soft);
        color: var(--ink);
        border-radius: 999px;
        padding: 0.28rem 0.7rem;
        font-size: 0.78rem;
        font-weight: 600;
        cursor: pointer;
      }
      .chip-btn:hover {
        border-color: var(--accent);
        background: var(--accent-soft);
      }
      .messages-pane {
        min-height: 320px;
        max-height: 440px;
        overflow-y: auto;
        display: flex;
        flex-direction: column;
        gap: 0.75rem;
        padding: 0.9rem;
        background: var(--bg);
        border-radius: 14px;
        border: 1px solid var(--border);
      }
      .welcome-panel {
        margin: auto 0;
        display: flex;
        flex-direction: column;
        gap: 0.9rem;
      }
      .welcome-hero {
        display: flex;
        align-items: center;
        gap: 0.85rem;
        padding: 0.85rem;
        background: #ffffff;
        border: 1px solid var(--border);
        border-radius: 14px;
      }
      .welcome-pet {
        width: 58px;
        height: 58px;
        object-fit: contain;
        border-radius: 12px;
        background: var(--accent-soft);
        padding: 0.2rem;
        flex-shrink: 0;
      }
      .starter-grid {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 0.55rem;
      }
      .starter-card {
        text-align: left;
        padding: 0.65rem 0.75rem;
        border-radius: 12px;
        border: 1px solid var(--border);
        background: #ffffff;
        cursor: pointer;
        display: flex;
        flex-direction: column;
        gap: 0.2rem;
        font-size: 0.82rem;
      }
      .starter-card:hover {
        border-color: var(--accent);
        background: var(--surface-soft);
      }
      .msg-bubble {
        padding: 0.7rem 0.9rem;
        border-radius: 14px;
        max-width: 85%;
        line-height: 1.45;
      }
      .msg-user {
        align-self: flex-end;
        background: linear-gradient(135deg, #ede9fe, #f3e8ff);
        border: 1px solid #c4b5fd;
      }
      .msg-assistant {
        align-self: flex-start;
        background: var(--surface);
        border: 1px solid var(--border);
      }
      .msg-meta {
        display: flex;
        justify-content: space-between;
        gap: 0.75rem;
        font-size: 0.74rem;
        color: var(--ink-muted);
        margin-bottom: 0.2rem;
      }
      .trace-box {
        background: var(--surface-muted);
        border-radius: 10px;
        padding: 0.55rem 0.75rem;
        font-size: 0.85rem;
      }
      .trace-list {
        display: flex;
        flex-direction: column;
        gap: 0.35rem;
        margin-top: 0.5rem;
      }
      .trace-item {
        display: flex;
        align-items: center;
        gap: 0.5rem;
        flex-wrap: wrap;
      }
      .preview-card {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.75rem;
        padding: 0.7rem 0.85rem;
        border-radius: 10px;
        background: var(--veg-soft);
        border: 1px solid #bbf7d0;
      }
      .retry-bar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.5rem;
        flex-wrap: wrap;
      }
      .composer {
        display: flex;
        gap: 0.5rem;
      }
      .assistant-shortcuts {
        display: flex;
        flex-wrap: wrap;
        gap: 0.4rem;
      }
      .typing-row {
        display: flex;
        align-items: center;
        gap: 0.35rem;
      }
      .dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: var(--accent);
        display: inline-block;
        animation: genieBounce 1.1s infinite ease-in-out;
      }
      .dot:nth-child(2) { animation-delay: 0.15s; }
      .dot:nth-child(3) { animation-delay: 0.3s; }
      @keyframes genieBounce {
        0%, 80%, 100% { transform: scale(0.65); opacity: 0.45; }
        40% { transform: scale(1); opacity: 1; }
      }
      .md-body {
        line-height: 1.55;
        font-size: 0.92rem;
      }
      .md-body :global(p) {
        margin: 0.3rem 0;
      }
      .md-body :global(ul) {
        margin: 0.35rem 0;
        padding-left: 1.25rem;
      }
      .md-body :global(li) {
        margin: 0.2rem 0;
      }
      .md-body :global(strong) {
        color: var(--ink);
      }
      .md-body :global(h4) {
        margin: 0.45rem 0 0.2rem;
        font-size: 0.94rem;
        color: var(--accent-dark);
      }
      @media (max-width: 640px) {
        .starter-grid {
          grid-template-columns: 1fr;
        }
        .messages-pane {
          min-height: 220px;
          max-height: 320px;
        }
        .msg-bubble {
          max-width: 95%;
        }
      }
    `,
  ],
})
export class GenieChatComponent implements OnInit, OnDestroy {
  private readonly api = inject(ApiClientService);
  private readonly sanitizer = inject(DomSanitizer);
  readonly state = inject(AppStateService);

  @Output() openPreviewModal = new EventEmitter<OrderPreviewResponse>();
  @Output() navigateTab = new EventEmitter<ActiveTab>();

  readonly messages = signal<ConversationMessageOut[]>([]);
  readonly latestTrace = signal<DisplayTurnTrace | null>(null);
  readonly loadingHistory = signal(false);
  readonly sending = signal(false);
  readonly streamingReply = signal('');
  readonly streamingTools = signal<
    Array<{ tool_name: string; status: 'running' | 'ok' | 'error'; summary?: string }>
  >([]);
  readonly errorMsg = signal<string | null>(null);
  readonly failedDraft = signal<{ text: string; clientMessageId: string } | null>(null);
  private streamAbort: AbortController | null = null;

  readonly quickPrompts = [
    'Search vegetarian South Indian restaurants',
    'Order something spicy under 300',
    'Check my current cart',
  ];

  readonly starterCards = [
    {
      title: 'Find open restaurants',
      subtitle: 'Search your city with diet & allergen filters active',
      prompt: 'Search open restaurants near me that match my dietary profile',
    },
    {
      title: 'Budget-friendly meal',
      subtitle: 'Discover dishes under ₹300 and add to cart',
      prompt: 'Find a tasty meal under ₹300 and show options',
    },
    {
      title: 'High-protein options',
      subtitle: 'Explore protein-rich meals within your diet',
      prompt: 'Suggest high-protein meals from open restaurants',
    },
    {
      title: 'Review cart & checkout',
      subtitle: 'Check items, preview ETA, or confirm order',
      prompt: 'Check my current cart and preview the order',
    },
  ];

  draft = '';

  petAvatarSrc(): string | null {
    return resolvePetStateImage(this.state.selectedPet(), this.state.buddyState());
  }

  renderMarkdown(raw: string): SafeHtml {
    const escaped = (raw || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
    const lines = escaped.split(/\r?\n/);
    const out: string[] = [];
    let inList = false;

    const inline = (s: string) =>
      s
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/\*([^*]+)\*/g, '<em>$1</em>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        if (inList) {
          out.push('</ul>');
          inList = false;
        }
        continue;
      }
      const bullet = trimmed.match(/^[-*•]\s+(.*)$/);
      if (bullet) {
        if (!inList) {
          out.push('<ul>');
          inList = true;
        }
        out.push(`<li>${inline(bullet[1])}</li>`);
        continue;
      }
      if (inList) {
        out.push('</ul>');
        inList = false;
      }
      const heading = trimmed.match(/^#{1,4}\s+(.*)$/);
      if (heading) {
        out.push(`<h4>${inline(heading[1])}</h4>`);
      } else {
        out.push(`<p>${inline(trimmed)}</p>`);
      }
    }
    if (inList) {
      out.push('</ul>');
    }
    return this.sanitizer.bypassSecurityTrustHtml(out.join(''));
  }

  async ngOnInit(): Promise<void> {
    const active = this.state.activeSessionId();
    if (active) {
      await this.loadSession(active);
    }
  }

  ngOnDestroy(): void {
    this.cancelStream();
  }

  async selectSession(sessionId: string): Promise<void> {
    this.state.pendingPreview.set(null);
    if (!sessionId) {
      this.state.activeSessionId.set(null);
      this.messages.set([]);
      this.latestTrace.set(null);
      return;
    }
    await this.loadSession(sessionId);
  }

  async startNewSession(): Promise<void> {
    this.errorMsg.set(null);
    this.state.pendingPreview.set(null);
    try {
      const created = await firstValueFrom(this.api.createConversation());
      await this.state.refreshConversations();
      this.state.activeSessionId.set(created.id);
      this.messages.set([]);
      this.latestTrace.set(null);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    }
  }

  async loadSession(sessionId: string): Promise<void> {
    this.loadingHistory.set(true);
    this.errorMsg.set(null);
    try {
      const detail = await firstValueFrom(this.api.getConversation(sessionId, 50, 0));
      this.state.activeSessionId.set(detail.session.id);
      this.messages.set(detail.messages);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.loadingHistory.set(false);
    }
  }

  private generateClientMsgId(): string {
    return typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? `chat-${crypto.randomUUID()}`
      : `chat-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  async send(): Promise<void> {
    const text = this.draft.trim();
    if (!text || this.sending()) return;
    const clientMsgId = this.generateClientMsgId();
    await this.dispatchMessage(text, clientMsgId);
  }

  async retryLastFailed(): Promise<void> {
    const failed = this.failedDraft();
    if (!failed || this.sending()) return;
    await this.dispatchMessage(failed.text, failed.clientMessageId);
  }

  cancelStream(): void {
    this.streamAbort?.abort();
    this.streamAbort = null;
  }

  private async dispatchMessage(text: string, clientMsgId: string): Promise<void> {
    this.sending.set(true);
    this.errorMsg.set(null);
    this.streamingReply.set('');
    this.streamingTools.set([]);
    this.state.setBuddyState('thinking', 'Checking your dietary rules...');
    const abortCtrl = new AbortController();
    this.streamAbort = abortCtrl;
    try {
      let res: ChatResponse;
      if (typeof fetch === 'function' && typeof ReadableStream !== 'undefined') {
        res = await this.api.streamChatMessage(
          {
            session_id: this.state.activeSessionId(),
            message: text,
            client_message_id: clientMsgId,
          },
          {
            signal: abortCtrl.signal,
            onToolStart: (ev) => {
              const isSearch =
                ev.tool_name === 'search_restaurants' ||
                ev.tool_name === 'get_menu' ||
                ev.tool_name === 'view_cart';
              this.state.setBuddyState(
                isSearch ? 'searching' : 'thinking',
                `Running ${ev.tool_name}...`,
              );
              this.streamingTools.update((cur) => [
                ...cur,
                { tool_name: ev.tool_name, status: 'running' },
              ]);
            },
            onToolResult: (ev) => {
              this.streamingTools.update((cur) => {
                const copy = [...cur];
                const idx = copy.findIndex(
                  (item) => item.tool_name === ev.tool_name && item.status === 'running',
                );
                if (idx >= 0) {
                  copy[idx] = { tool_name: ev.tool_name, status: ev.status, summary: ev.summary };
                } else {
                  copy.push({ tool_name: ev.tool_name, status: ev.status, summary: ev.summary });
                }
                return copy;
              });
            },
            onDelta: (chunk) => {
              this.state.setBuddyState('typing', 'Genie is replying...');
              this.streamingReply.update((cur) => cur + chunk);
            },
          },
        );
      } else {
        res = await firstValueFrom(
          this.api.sendChatMessage({
            session_id: this.state.activeSessionId(),
            message: text,
            client_message_id: clientMsgId,
          }),
        );
      }
      if (abortCtrl.signal.aborted) {
        return;
      }
      this.draft = '';
      this.failedDraft.set(null);
      const orderPlacedInTurn = res.tool_actions.some(
        (action) => action.tool_name === 'place_order' && action.status === 'ok',
      );
      const hasToolError = res.tool_actions.some((action) => action.status === 'error');
      const turnFailed =
        res.turn_status === 'failed' ||
        res.turn_status === 'timed_out' ||
        res.turn_status === 'partial';
      if (res.cart) {
        this.state.applyCartUpdate(res.cart, { preservePreview: Boolean(res.preview) });
      } else {
        await this.state.refreshCart({ preservePreview: Boolean(res.preview) });
      }
      if (res.preview) {
        this.state.pendingPreview.set(res.preview);
      } else if (orderPlacedInTurn) {
        this.state.pendingPreview.set(null);
      }
      const petName = this.state.selectedPet().name;
      if (orderPlacedInTurn) {
        this.state.setBuddyState('order-placed', `${petName}: Order placed! Check Orders for tracking.`, 5000);
      } else if (turnFailed) {
        this.state.setBuddyState(
          'idle',
          res.turn_status === 'partial'
            ? 'Some actions completed — please review your cart and orders.'
            : 'That request did not complete. Please retry safely.',
        );
      } else if (hasToolError) {
        this.state.setBuddyState('idle', 'A step hit a guardrail or error — check the trace.');
      } else {
        this.state.setBuddyState('success', `${petName} is ready! Review your options.`, 3500);
      }
      this.latestTrace.set({
        userMessageId: res.user_message_id,
        toolActions: res.tool_actions,
        usage: res.usage,
        deduplicated: res.deduplicated,
      });
      await this.state.refreshConversations();
      this.state.activeSessionId.set(res.session_id);
      await Promise.all([this.loadSession(res.session_id), this.state.refreshOrders()]);
    } catch (err) {
      if (abortCtrl.signal.aborted) {
        this.state.setBuddyState('idle');
        return;
      }
      this.state.setBuddyState('idle');
      this.failedDraft.set({ text, clientMessageId: clientMsgId });
      const msg = this.state.extractError(err);
      if (msg.toLowerCase().includes('timed out') || msg.includes('429')) {
        this.errorMsg.set(
          `${msg} Check your cart and orders before retrying to confirm whether any action completed.`,
        );
      } else {
        this.errorMsg.set(msg);
      }
    } finally {
      this.streamAbort = null;
      this.streamingReply.set('');
      this.streamingTools.set([]);
      this.sending.set(false);
    }
  }
}
