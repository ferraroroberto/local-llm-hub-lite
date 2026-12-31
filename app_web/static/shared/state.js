/* Shared singletons: state, DOM-element references, polling intervals.
 *
 * Auth: a bearer token is stored in localStorage. The page extracts it
 * from the URL fragment (#token=…) on first load and strips it. On 401, the
 * sign-in sheet opens; password → /admin/api/login → bearer token.
 */

export const TOKEN_KEY = 'llmhub.token';
/* Theme override — same key the pre-paint boot script in index.html reads;
 * absent = follow the OS prefers-color-scheme. */
export const THEME_KEY = 'llmhub.theme';
/* Active tab — persisted by the vendored nav so the installed PWA reopens
 * where you left it (fleet nav contract). */
export const TAB_KEY = 'llmhub.tab';
/* Models tab Active · All scope (true = Active) — persisted in localStorage so
 * the choice survives a reload. */
export const MODELS_ACTIVE_ONLY_KEY = 'llmhub.models.activeOnly';
/* Play tab mode (chat | transcribe), remembered on this device. */
export const PLAYGROUND_MODE_KEY = 'llmhub.playground.mode';

export const STATUS_POLL_MS = 4000;
export const MODELS_POLL_MS = 5000;
// Slower than the hub's 2 s sampling: the history carries every sample, and reading each one
// as it lands would spend half the page's request budget on the sparkline alone.
export const STATS_POLL_MS = 4000;

export const state = {
  tab: 'hub',
  status: null,           // /admin/api/hub/status payload (counters and summary included)
  models: [],             // /admin/api/models payload
  counters: [],           // counters rows of the /admin/api/hub/status payload
  activityScope: 'requests', // Hub Activity feed: 'requests' | 'errors'
  hubSeries: 'cpu',       // the glance sparkline's series: cpu | gpu | ram | vram
  liveRequests: [],       // ring synced from SSE stream
  recentErrors: [],
  logLines: [],
  logPaused: false,
  installChecks: [],      // rows of /admin/api/install/status; empty until read
  hubStatusOk: null,      // null = not read yet, else whether the last status read answered
  workerPools: null,      // /admin/api/worker-pools payload
  startup: null,          // /admin/api/startup rows: which models come up with the hub
  health: null,           // /admin/api/machines/health/detail payload
  healthOk: null,         // null = not read yet, else whether the last health read answered
  version: null,
  hubStreamCtl: null,     // EventSource abort handles
  hubLogStreamCtl: null,

  // Models tab — the Active · All scope, Active by default.
  modelsActiveOnly: true,
  modelsSelected: null,   // { kind: 'model' | 'host', id } open in the sheet / detail pane
  roles: null,            // /admin/api/roles payload, read on tab open
  memory: null,           // /admin/api/hub/stats payload behind the memory glance
  memoryState: 'loading', // loading | ready | stale | error
  memoryUpdated: 0,       // ms timestamp of the last good memory read
};

// ES modules are deferred; document.getElementById is safe at top level.
export const els = {
  // Tab buttons + panes are owned by the vendored nav (_vendored/shell/nav) —
  // it discovers them from the markup; no element handles needed here.

  // Pane headers (vendored home-head): one per tab
  themeToggleBtns: document.querySelectorAll('.theme-toggle'),
  hubHeadLine: document.getElementById('hubHeadLine'),
  modelsHeadLine: document.getElementById('modelsHeadLine'),
  playHeadLine: document.getElementById('playHeadLine'),

  // Hub — glance card
  hubUptime: document.getElementById('hubUptime'),
  hubWindow: document.getElementById('hubWindow'),
  hubReqCount: document.getElementById('hubReqCount'),
  hubErrCount: document.getElementById('hubErrCount'),
  hubP50: document.getElementById('hubP50'),
  hubSparklines: document.getElementById('hubSparklines'),
  hubSeries: document.getElementById('hubSeries'),

  // Settings
  settingsDialog: document.getElementById('settingsDialog'),
  settingsCloseBtn: document.getElementById('settingsCloseBtn'),
  textSizeControl: document.getElementById('textSizeControl'),
  themeSeg: document.getElementById('themeSeg'),
  poolsSummary: document.getElementById('poolsSummary'),
  startupSummary: document.getElementById('startupSummary'),
  startupList: document.getElementById('startupList'),
  healthOpenBtn: document.getElementById('healthOpenBtn'),
  healthMeta: document.getElementById('healthMeta'),
  healthSheet: document.getElementById('healthSheet'),
  healthSheetBody: document.getElementById('healthSheetBody'),
  poolsList: document.getElementById('poolsList'),
  poolsPending: document.getElementById('poolsPending'),
  aboutBuild: document.getElementById('aboutBuild'),
  aboutPid: document.getElementById('aboutPid'),
  installSummary: document.getElementById('installSummary'),
  installRows: document.getElementById('installRows'),
  installFixAllBtn: document.getElementById('installFixAllBtn'),
  installRefreshBtn: document.getElementById('installRefreshBtn'),

  // Hub — Activity feed and its sheets (request, By model, server log, filters)
  liveRequestsList: document.getElementById('liveRequestsList'),
  liveRequestsEmpty: document.getElementById('liveRequestsEmpty'),
  liveRequestsFilter: document.getElementById('liveRequestsFilter'),
  recentErrorsList: document.getElementById('recentErrorsList'),
  recentErrorsEmpty: document.getElementById('recentErrorsEmpty'),
  activityFilterBtn: document.getElementById('activityFilterBtn'),
  activityFilterSheet: document.getElementById('activityFilterSheet'),
  activityFilterClear: document.getElementById('activityFilterClear'),
  activityScope: document.getElementById('activityScope'),
  requestSheet: document.getElementById('requestSheet'),
  requestSheetTitle: document.getElementById('requestSheetTitle'),
  requestSheetBody: document.getElementById('requestSheetBody'),
  byModelOpenBtn: document.getElementById('byModelOpenBtn'),
  byModelMeta: document.getElementById('byModelMeta'),
  byModelSheet: document.getElementById('byModelSheet'),
  hubByModelSummary: document.getElementById('hubByModelSummary'),
  countersTable: document.getElementById('countersTable'),
  logOpenBtn: document.getElementById('logOpenBtn'),
  logSheet: document.getElementById('logSheet'),
  hubLog: document.getElementById('hubLog'),
  hubLogPauseBtn: document.getElementById('hubLogPauseBtn'),

  // Models tab
  modelsList: document.getElementById('modelsList'),
  modelsEmpty: document.getElementById('modelsEmpty'),
  modelsScope: document.getElementById('modelsScope'),
  modelsMemoryList: document.getElementById('modelsMemoryList'),
  modelsMemoryNote: document.getElementById('modelsMemoryNote'),
  modelsDetail: document.getElementById('modelsDetail'),
  modelSheet: document.getElementById('modelSheet'),
  modelSheetTitle: document.getElementById('modelSheetTitle'),
  modelSheetBody: document.getElementById('modelSheetBody'),
  modelSheetCloseBtn: document.getElementById('modelSheetCloseBtn'),

  // Model decisions card — Models tab, role → model list
  rolesCard: document.getElementById('rolesCard'),
  rolesStatus: document.getElementById('rolesStatus'),
  rolesList: document.getElementById('rolesList'),

  // Playground
  playMode: document.getElementById('playMode'),
  playgroundModel: document.getElementById('playgroundModel'),
  playgroundSystem: document.getElementById('playgroundSystem'),
  playgroundPrompt: document.getElementById('playgroundPrompt'),
  playgroundMore: document.getElementById('playgroundMore'),
  playgroundMore: document.getElementById('playgroundMore'),
  playgroundMaxTokens: document.getElementById('playgroundMaxTokens'),
  playgroundMaxTokensSeg: document.getElementById('playgroundMaxTokensSeg'),
  playgroundSendBtn: document.getElementById('playgroundSendBtn'),
  playgroundClearBtn: document.getElementById('playgroundClearBtn'),
  playgroundLatency: document.getElementById('playgroundLatency'),
  playgroundReply: document.getElementById('playgroundReply'),
  playgroundUsage: document.getElementById('playgroundUsage'),
  // Playground — the Transcribe mode
  transcribeCard: document.getElementById('transcribeCard'),
  transcribeNone: document.getElementById('transcribeNone'),
  transcribeFile: document.getElementById('transcribeFile'),
  transcribeFileBtn: document.getElementById('transcribeFileBtn'),
  transcribeFileName: document.getElementById('transcribeFileName'),
  transcribeBtn: document.getElementById('transcribeBtn'),
  transcribeLatency: document.getElementById('transcribeLatency'),
  transcribeResult: document.getElementById('transcribeResult'),
  transcribeServedModel: document.getElementById('transcribeServedModel'),

  // Shared confirm dialog (confirm_dialog.js)
  confirmDialog: document.getElementById('confirmDialog'),
  confirmDialogTitle: document.getElementById('confirmDialogTitle'),
  confirmDialogBody: document.getElementById('confirmDialogBody'),
  confirmDialogBtn: document.getElementById('confirmDialogBtn'),
  confirmDialogCloseBtn: document.getElementById('confirmDialogCloseBtn'),

  // Misc
  buildReadout: document.getElementById('buildReadout'),
};
