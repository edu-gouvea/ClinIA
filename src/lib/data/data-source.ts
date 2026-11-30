import type { AssistantEntry, Command, DemoState } from '../types';

/** A change the assistant suggests; nothing happens until the person confirms it on screen. */
export type AssistantProposal =
  | { type: 'reschedule'; appointmentId: string; patientId: string; professionalId: string; specialty: string; date: string; start: string; duration: number; status: string }
  | { type: 'draft'; conversationId: string; text: string };
export type AssistantQuestion = { question: string; context?: string; period?: string; conversationId?: string };
export type AssistantAnswer = { state: DemoState; entry: AssistantEntry; proposals: AssistantProposal[] };

/** The one boundary between the screens and wherever the data lives. The provider only
 * talks to a `DataSource`; today that is `localDemoSource` (browser storage + simulated
 * actors), later an HTTP source that calls the ClinIA API. Swapping it changes no screen.
 *
 * Contract every implementation keeps:
 * - `execute` resolves with the new snapshot (the server's truth, never an optimistic
 *   guess) or rejects with a `CommandError` (`lib/errors`), never another error type;
 * - commands run one at a time per client (the provider queues them);
 * - a storage/transport failure that affects every screen uses `field: 'storage'`. */
export interface DataSource {
  /** First snapshot. `warning` explains a fallback (e.g. unreadable saved data). */
  load(): Promise<{ state: DemoState; warning?: string }>;
  execute(state: DemoState, command: Command): Promise<DemoState>;
  /** Latest snapshot, without running a command (after a change notice or on a timer). */
  refresh?(): Promise<DemoState>;
  /** Calls `onChange` when someone else changed the clinic's data. Returns the unsubscribe. */
  subscribe?(onChange: () => void): () => void;
  /** Real assistant (LLM on the server). Without it the screens use the local keyword rules. */
  askAssistant?(state: DemoState, input: AssistantQuestion): Promise<AssistantAnswer>;
  /** Demo only: start over from the fictitious base. */
  reset?(): Promise<DemoState>;
  /** Demo only: act as another fictitious user (stands in for signing in). */
  switchUser?(state: DemoState, userId: string): Promise<DemoState>;
}
