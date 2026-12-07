import type { ReviewLabelsRecord } from '../domain/review-labels';
import type {
  AnalysisResultV1,
  AppSettings,
  BlurBallAnalysisMode,
  Calibration,
  CalibrationChoice,
  TableAnalysis,
  ComponentStatus,
  ComponentSetupInfo,
  CutSelectionV1,
  ExportResult,
  ExportTimingInfo,
  ExportRequest,
  HistorySummaryV1,
  PlatformCompatibility,
  TaskProgress,
  VideoMetadata,
  UpdateState,
} from './contracts';

export type { ExportTimingInfo } from './contracts';

export type SelectedVideo = {
  path: string;
  name: string;
  size: number;
  mediaUrl: string;
};

export type BootstrapData = {
  version: string;
  settings: AppSettings;
  components: ComponentStatus;
  componentSetup: ComponentSetupInfo;
  platformCompatibility: PlatformCompatibility;
  logsPath: string;
};

export type PendingComponentImport = {
  variant: 'cpu' | 'cu126' | 'cu132';
  receivedParts: number;
  totalParts: number;
  missingAssets: string[];
};

export type AppEvent =
  | { type: 'progress'; data: TaskProgress }
  | { type: 'analysis-result'; taskId: string; analysisId: string; calibration: Calibration | null; data: AnalysisResultV1 }
  | { type: 'calibration-result'; taskId: string; calibration: Calibration; tableAnalysis: TableAnalysis }
  | { type: 'export-result'; taskId: string; data: ExportResult }
  | {
    type: 'component-result';
    taskId: string;
    data: ComponentStatus;
    imported: Array<'analysis' | 'media'>;
    pendingImports: PendingComponentImport[];
  }
  | {
    type: 'error';
    taskId: string;
    code: string;
    message: string;
    logPath?: string;
    recoveredOutputPath?: string;
    timing?: ExportTimingInfo;
  };

export type HistoryOpenResultV1 = {
  analysisId: string;
  video: SelectedVideo;
  analysis: AnalysisResultV1;
  calibration: Calibration | null;
};

export interface TTcutApi {
  bootstrap(): Promise<BootstrapData>;
  saveSettings(settings: AppSettings): Promise<AppSettings>;
  refreshComponents(): Promise<ComponentStatus>;
  importComponents(): Promise<string | null>;
  openComponentDownloads(): Promise<void>;
  openX264Download(): Promise<void>;
  installAnalysisComponent(consent: true): Promise<string>;
  installMediaComponent(consent: true): Promise<string>;
  selectVideo(): Promise<SelectedVideo | null>;
  selectVideos(): Promise<SelectedVideo[]>;
  pathForDroppedFile(file: File): string;
  acceptDroppedVideo(path: string): Promise<SelectedVideo>;
  probeVideo(path: string): Promise<VideoMetadata>;
  /** Joins recordings end to end into one video next to the first one. */
  joinVideos(paths: string[]): Promise<{ video: SelectedVideo; firstPartSeconds: number; partCount: number }>;
  startAutoCalibration(input: {
    videoPath: string;
    device: 'auto' | 'cuda' | 'mps' | 'cpu';
    /** Look for the table only in the first this-many seconds (the first of several joined videos). */
    tableWindowSeconds?: number;
  }): Promise<string>;
  startAnalysis(input: {
    videoPath: string;
    /** null for a manual cut: no table or rally detection */
    calibrationChoice: CalibrationChoice | null;
    device: 'auto' | 'cuda' | 'mps' | 'cpu';
    historyVisibility: 'visible' | 'deferred';
    analysisMode: BlurBallAnalysisMode;
    blurballConfidenceThreshold: number;
    blurballStage1ConfidenceThreshold: number;
    blurballStage2ConfidenceThreshold: number;
  }): Promise<string>;
  startExport(input: ExportRequest): Promise<string>;
  listHistory(): Promise<HistorySummaryV1[]>;
  openHistory(id: string): Promise<HistoryOpenResultV1>;
  deleteHistory(id: string): Promise<void>;
  deleteAnalysis(id: string): Promise<void>;
  clearHistory(): Promise<void>;
  cancelTask(taskId: string): Promise<void>;
  onTaskEvent(listener: (event: AppEvent) => void): () => void;
  revealOutput(path: string): Promise<void>;
  burnScoreOverlay(request: ScoreOverlayRequest): Promise<ScoreOverlayResult>;
  saveReviewLabels(record: ReviewLabelsRecord): Promise<void>;
  openReviewLabels(): Promise<void>;
  saveReviewDraft(draft: ReviewDraft): Promise<void>;
  loadReviewDraft(analysisId: string): Promise<ReviewDraft | null>;
  openOutputDirectory(path: string): Promise<void>;
  revealLogs(): Promise<void>;
  openLicenses(): Promise<void>;
  openExternalUrl(url: string): Promise<void>;
  getUpdateState(): Promise<UpdateState>;
  checkForUpdates(): Promise<UpdateState>;
  restartToUpdate(): Promise<void>;
  onUpdateState(listener: (state: UpdateState) => void): () => void;
  minimize(): Promise<void>;
  toggleMaximize(): Promise<void>;
  close(): Promise<void>;
  confirmClose(action: 'exit' | 'minimize' | 'cancel'): Promise<void>;
  shutdownSystem(): Promise<void>;
  onCloseRequested(listener: () => void): () => void;
}

/** Burn the score tally into an exported video: one transparent full-frame PNG per state. */
export type ScoreOverlayRequest = {
  sourcePath: string;
  blank: string;                                          // base64 PNG, fully transparent
  frames: { start: number; end: number; png: string }[];  // output-video seconds, base64 PNG
};
export type ScoreOverlayResult = { outputPath: string; outputName: string; mediaUrl: string };

/** The review screen's working state for one analysis, restored when it is reopened. */
export type ReviewDraft = {
  schema_version: 1;
  analysis_id: string;
  saved_at: string;
  clips: import('../domain/custom-clips').CustomRallyClip[];
  reasons: [string, import('../domain/review-labels').RemovalReason][];
  match_score: { names: [string, string]; text: string; firstServer?: 'a' | 'b' | 'near' | 'far' | undefined; outcomes?: Record<string, import('../domain/match-score').RallyOutcome> };
};
