import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { Message, Suggestion, TraceNode, ConversationListItem, StreamEvent, LoopStep, TurnSummary } from '../types';

interface ChatState {
  // Current conversation
  conversationId: string | null;
  messages: Message[];
  suggestions: Suggestion[];
  
  // Trace/workflow state
  traceNodes: TraceNode[];
  isStreaming: boolean;
  // Loop engine: the turn's steps in order, and the finished turn's totals
  loopSteps: LoopStep[];
  turnSummary: TurnSummary | null;
  
  // Conversations list
  conversations: ConversationListItem[];
  
  // UI state
  isSidebarOpen: boolean;
  isTracePanelOpen: boolean;
  
  // Actions
  setConversationId: (id: string | null) => void;
  addMessage: (message: Message) => void;
  updateLastMessage: (content: string) => void;
  setSuggestions: (suggestions: Suggestion[]) => void;
  clearMessages: () => void;
  
  // Trace actions
  setStreaming: (isStreaming: boolean) => void;
  addTraceNode: (node: TraceNode) => void;
  updateTraceNode: (name: string, updates: Partial<TraceNode>) => void;
  clearTraceNodes: () => void;
  setLoopTrace: (steps: LoopStep[], summary: TurnSummary | null) => void;
  handleStreamEvent: (event: StreamEvent) => void;
  
  // Conversation list actions
  setConversations: (conversations: ConversationListItem[]) => void;
  addConversation: (conversation: ConversationListItem) => void;
  removeConversation: (id: string) => void;
  updateConversation: (id: string, patch: Partial<ConversationListItem>) => void;
  
  // UI actions
  toggleSidebar: () => void;
  toggleTracePanel: () => void;
}

// FSM workflow nodes in order
const WORKFLOW_NODES = [
  'ReceiveInput',
  'AnalyzeIntent',
  'UpdateKnowledge',
  'CheckPlan',
  'CreatePlan',
  'ExecutePlan',
  'SelectTool',
  'ExecuteTool',
  'EvaluateResult',
  'GenerateResponse',
  'FinalizeKnowledge',
];

// The loop engine's turn: one model loop that calls tools itself, then the same post-reply step
const LOOP_NODES = ['ChatLoop', 'FinalizeKnowledge'];

/** Add a step, or merge it into the one with the same id (a running step that has finished). */
function upsertStep(steps: LoopStep[], step: LoopStep): LoopStep[] {
  const at = steps.findIndex((s) => s.id === step.id);
  if (at === -1) return [...steps, step];
  return steps.map((s, i) => (i === at ? { ...s, ...step } : s));
}

/** The turn is over: a step the server never closed (a dropped stream, a cut-off turn) is not running. */
function closeRunning(steps: LoopStep[]): LoopStep[] {
  return steps.map((s) => (s.status === 'running' ? { ...s, status: 'interrupted' } : s));
}

export const useChatStore = create<ChatState>()(
  persist(
    (set, get) => ({
      // Initial state
      conversationId: null,
      messages: [],
      suggestions: [],
      traceNodes: [],
      isStreaming: false,
      loopSteps: [],
      turnSummary: null,
      conversations: [],
      isSidebarOpen: true,
      isTracePanelOpen: true,

      // Actions
      setConversationId: (id) => set({ conversationId: id }),
  
  addMessage: (message) => set((state) => ({
    messages: [...state.messages, message],
  })),
  
  updateLastMessage: (content) => set((state) => {
    const messages = [...state.messages];
    if (messages.length > 0 && messages[messages.length - 1].role === 'assistant') {
      messages[messages.length - 1] = {
        ...messages[messages.length - 1],
        content,
      };
    }
    return { messages };
  }),
  
  setSuggestions: (suggestions) => set({ suggestions }),
  
  clearMessages: () => set({ messages: [], suggestions: [] }),
  
  // Trace actions
  setStreaming: (isStreaming) => set({ isStreaming }),
  
  addTraceNode: (node) => set((state) => ({
    traceNodes: [...state.traceNodes, node],
  })),
  
  updateTraceNode: (name, updates) => set((state) => ({
    traceNodes: state.traceNodes.map((node) =>
      node.name === name ? { ...node, ...updates } : node
    ),
  })),
  
  clearTraceNodes: () => set({ traceNodes: [], loopSteps: [], turnSummary: null }),

  setLoopTrace: (steps, summary) => set({ loopSteps: steps, turnSummary: summary }),
  
  handleStreamEvent: (event) => {
    const state = get();
    
    switch (event.event_type) {
      case 'node_start':
        if (event.node_name) {
          // Initialize all nodes as pending on first event
          if (state.traceNodes.length === 0) {
            const names = event.node_name === 'ChatLoop' ? LOOP_NODES : WORKFLOW_NODES;
            const initialNodes: TraceNode[] = names.map((name) => ({
              name,
              status: 'pending',
              message: '',
            }));
            set({ traceNodes: initialNodes });
          }
          
          // Update the specific node to running
          set((s) => ({
            traceNodes: s.traceNodes.map((node) =>
              node.name === event.node_name
                ? {
                    ...node,
                    status: 'running',
                    message: event.message,
                    startTime: event.timestamp,
                  }
                : node
            ),
          }));
        }
        break;
        
      case 'loop_step':
        if (event.data && typeof event.data.id === 'string') {
          const step = event.data as unknown as LoopStep;
          set((s) => ({ loopSteps: upsertStep(s.loopSteps, step) }));
        }
        break;

      case 'node_complete':
      case 'tool_result':
        // In the loop engine a tool result is a step inside the still-running loop, not its end
        if (event.event_type === 'tool_result' && event.node_name === 'ChatLoop') {
          set((s) => ({
            traceNodes: s.traceNodes.map((node) =>
              node.name === 'ChatLoop' ? { ...node, message: event.message, data: event.data ?? undefined } : node
            ),
          }));
          break;
        }
        if (event.node_name) {
          set((s) => ({
            traceNodes: s.traceNodes.map((node) =>
              node.name === event.node_name
                ? {
                    ...node,
                    status: 'complete',
                    message: event.message,
                    data: event.data ?? undefined,
                    endTime: event.timestamp,
                  }
                : node
            ),
          }));
        }
        break;
        
      case 'node_skipped':
        if (event.node_name) {
          set((s) => ({
            traceNodes: s.traceNodes.map((node) =>
              node.name === event.node_name
                ? {
                    ...node,
                    status: 'skipped',
                    message: event.message,
                  }
                : node
            ),
          }));
        }
        break;
        
      case 'response_chunk':
        // Streaming chunk - append to last assistant message
        if (event.message) {
          const messages = get().messages;
          const lastMessage = messages[messages.length - 1];
          if (lastMessage && lastMessage.role === 'assistant') {
            // Append chunk to existing content
            set({
              messages: messages.map((msg, idx) =>
                idx === messages.length - 1
                  ? { ...msg, content: msg.content + event.message }
                  : msg
              ),
            });
          }
        }
        break;
        
      case 'response':
        // Final response - update suggestions
        if (event.data) {
          const suggestions = (event.data.suggestions as Suggestion[]) || [];
          set((s) => ({
            suggestions,
            isStreaming: false,
            loopSteps: closeRunning(s.loopSteps),
            turnSummary: (event.data?.turn as TurnSummary | null | undefined) ?? null,
            // The turn is over: any step still marked running (the post-reply step) has finished
            traceNodes: s.traceNodes.map((node) =>
              node.status === 'running' ? { ...node, status: 'complete', endTime: event.timestamp } : node
            ),
          }));
          
          // Update last assistant message with final response (in case we missed chunks)
          const response = event.data.response as string;
          if (response) {
            get().updateLastMessage(response);
          }
        }
        break;
        
      case 'error': {
        const errMsg = event.message || 'An error occurred. Please try again.';
        set((s) => ({ isStreaming: false, loopSteps: closeRunning(s.loopSteps) }));
        // Show error in chat bubble so user always sees it (even if no trace nodes yet)
        get().updateLastMessage(errMsg);
        // Mark current running node as error in trace, or add one error node if none yet
        set((s) => ({
          traceNodes: s.traceNodes.length > 0
            ? s.traceNodes.map((node) =>
                node.status === 'running'
                  ? { ...node, status: 'error', message: event.message }
                  : node
              )
            : [
                {
                  name: 'Error',
                  status: 'error' as const,
                  message: errMsg,
                },
              ],
        }));
        break;
      }
    }
  },
  
  // Conversation list actions
  setConversations: (conversations) => set({ conversations }),
  
  addConversation: (conversation) => set((state) => ({
    conversations: [conversation, ...state.conversations],
  })),
  
  updateConversation: (id, patch) => set((state) => ({
    conversations: state.conversations.map((c) => (c.id === id ? { ...c, ...patch } : c)),
  })),
  
  removeConversation: (id) => set((state) => ({
    conversations: state.conversations.filter((c) => c.id !== id),
  })),
  
  // UI actions
  toggleSidebar: () => set((state) => ({ isSidebarOpen: !state.isSidebarOpen })),
  toggleTracePanel: () => set((state) => ({ isTracePanelOpen: !state.isTracePanelOpen })),
    }),
    {
      name: 'chat-storage',
      // Only persist conversationId and UI preferences - not transient state
      partialize: (state) => ({
        conversationId: state.conversationId,
        isSidebarOpen: state.isSidebarOpen,
        isTracePanelOpen: state.isTracePanelOpen,
      }),
    }
  )
);
