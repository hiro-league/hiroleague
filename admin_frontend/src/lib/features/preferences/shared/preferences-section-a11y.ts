/** Stable `bodyId` values for collapsible `<Section>` regions in preferences. */
export const PREFERENCES_SECTION_BODY_IDS = {
  hiroProfile: 'preferences-section-hiro-profile',
  hiroModels: 'preferences-section-hiro-models',
  hiroInstructions: 'preferences-section-hiro-instructions',
  hiroBackstory: 'preferences-section-hiro-backstory',
  hiroReachingOut: 'preferences-section-hiro-reaching-out',
  modelsChat: 'preferences-section-models-chat',
  modelsStt: 'preferences-section-models-stt',
  modelsTts: 'preferences-section-models-tts',
  mediaInput: 'preferences-section-media-input',
  mediaOutput: 'preferences-section-media-output',
  agentChatSettings: 'preferences-section-agent-chat-settings',
  agentChatInstructions: 'preferences-section-agent-chat-instructions',
  agentTools: 'preferences-section-agent-tools',
  agentSkills: 'preferences-section-agent-skills',
  features: 'preferences-section-features',
  face: 'preferences-section-face',
  agentReminders: 'preferences-section-agent-reminders',
  // The Reminders and limits tab (Hiro Row 1 - Mind A): the gate's limits, the parts of the day, the wording
  remindersLimits: 'preferences-section-reminders-limits',
  remindersPartsOfDay: 'preferences-section-reminders-parts-of-day',
  remindersWording: 'preferences-section-reminders-wording',
  // Hiro Row 1 - Mind B: initiation
  remindersInitiation: 'preferences-section-reminders-initiation',
  agentInitiation: 'preferences-section-agent-initiation',
  // "Agent memory" card, now on the Agent tab (was the removed Agent Memory tab).
  memoryRetrieval: 'preferences-section-memory-retrieval',
  knowledgeEmbedding: 'preferences-section-knowledge-embedding',
  knowledgeRetrieval: 'preferences-section-knowledge-retrieval',
  knowledgeReranker: 'preferences-section-knowledge-reranker',
  knowledgeAnsweringModel: 'preferences-section-knowledge-answering-model',
  knowledgeRewrite: 'preferences-section-knowledge-rewrite',
  knowledgeGraphBackend: 'preferences-section-knowledge-graph-backend',
  // Graph-engine tab: each card lives in its own collapsible section (so they need their own
  // stable body ids).
  graphExtraction: 'preferences-section-graph-extraction',
  graphEngine: 'preferences-section-graph-engine',
  graphEngineReranker: 'preferences-section-graph-engine-reranker',
  graphView: 'preferences-section-graph-view',
  // Chat memory retrieval-agent cards (memory.retrieval.*) on the Memory (graph-engine) tab.
  memoryRetrievalModels: 'preferences-section-memory-retrieval-models',
  memoryRetrievalCaps: 'preferences-section-memory-retrieval-caps'
} as const;
