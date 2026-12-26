import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnDestroy, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import {
  ChatResponse,
  ChatToolActionOut,
  ConversationMessageOut,
  OrderPreviewResponse,
} from '../../core/models/api.models';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';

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
        <div>
          <h2 style="margin:0;font-size:1.15rem;">Twiggy Genie Assistant</h2>
          <p class="muted" style="margin:0.15rem 0 0;font-size:0.83rem;">
            Every recommendation, cart update, and preview is backed by MCP tool execution & server guardrails.
          </p>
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
          <div class="empty-chat">
            <strong>Ask Genie what you're craving.</strong>
            <p class="muted" style="margin:0.35rem 0 0;font-size:0.88rem;">
              Try: "Search vegetarian restaurants in Bengaluru" or ask Genie to swap dishes or check your cart.
            </p>
          </div>
        } @else {
          @for (msg of messages(); track msg.id) {
            <div class="msg-bubble" [class.msg-user]="msg.role === 'user'" [class.msg-assistant]="msg.role === 'assistant'">
              <div class="msg-meta">
                <strong>{{ msg.role === 'user' ? 'You' : 'Twiggy Genie' }}</strong>
                <span>#{{ msg.sequence_no }}</span>
              </div>
              <div style="white-space:pre-wrap;">{{ msg.content }}</div>
            </div>
          }
        }

        @if (sending()) {
          <div class="msg-bubble msg-assistant">
            <div class="msg-meta">
              <strong>Twiggy Genie</strong>
              <span>Streaming...</span>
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
              <div style="white-space:pre-wrap;">{{ streamingReply() }}</div>
            } @else {
              <span class="muted">Genie is verifying constraints & running tools...</span>
            }
          </div>
        }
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
      .session-controls {
        display: flex;
        gap: 0.45rem;
        align-items: center;
      }
      .quick-prompts {
        display: flex;
        flex-wrap: wrap;
        gap: 0.4rem;
      }
      .chip-btn {
        border: 1px solid var(--border);
        background: var(--surface-muted);
        border-radius: 999px;
        padding: 0.25rem 0.65rem;
        font-size: 0.78rem;
        cursor: pointer;
      }
      .messages-pane {
        min-height: 280px;
        max-height: 420px;
        overflow-y: auto;
        display: flex;
        flex-direction: column;
        gap: 0.65rem;
        padding: 0.75rem;
        background: var(--bg);
        border-radius: 12px;
        border: 1px solid var(--border);
      }
      .empty-chat {
        margin: auto;
        text-align: center;
        max-width: 420px;
      }
      .msg-bubble {
        padding: 0.6rem 0.8rem;
        border-radius: 12px;
        max-width: 85%;
      }
      .msg-user {
        align-self: flex-end;
        background: var(--accent-soft);
        border: 1px solid #fed7aa;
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
      @media (max-width: 640px) {
        .messages-pane {
          min-height: 150px;
          max-height: 210px;
        }
      }
    `,
  ],
})
export class GenieChatComponent implements OnInit, OnDestroy {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Output() openPreviewModal = new EventEmitter<OrderPreviewResponse>();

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

  draft = '';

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
