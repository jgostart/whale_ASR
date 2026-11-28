export const state = {
  env: null,
  settings: null,
  storage: null,

  // upload / batch queue
  selectedFiles: [],
  fileDurations: {},
  batchIds: [],
  batchItems: [],
  batchTasks: {},
  batchTimer: null,

  // current single task
  taskId: null,
  pollTimer: null,
  clientDuration: null,

  // auth
  auth: null,
  authMode: "login",

  // history
  history: [],
  historyOpen: new Set(),    // task_id set
  historySelected: new Set(), // task_id set for multi-select delete
  historySearchTimer: null,

  // storage
  storageSelected: new Set(), // "date\0name" set for multi-select delete

  // misc
  tokens: [],
  tokenSecrets: {},  // id -> raw token, kept only for tokens created this session
  skillTokenId: "",
  statsTimer: null,

  // version / updater
  systemInfo: null,
  updateInfo: null,
};
