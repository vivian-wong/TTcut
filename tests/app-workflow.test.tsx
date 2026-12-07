import { SETTINGS_VERSION } from '../src/shared/contracts';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../src/renderer/App';
import type { AppEvent, BootstrapData, SelectedVideo, TTcutApi } from '../src/shared/api';
import type { TableAnalysis, VideoMetadata } from '../src/shared/contracts';

const bootstrap: BootstrapData = {
  version: '1.2.9',
  settings: {
    language: 'zh-CN',
    calibration_method: 'automatic',
    pre_roll_seconds: 2.5,
    post_roll_seconds: 1,
    settings_version: SETTINGS_VERSION,
    analysis_mode: 'full',
  },
  components: {
    analysis: {
      available: true,
      version: 'Python 3.12.13',
      path: 'C:\\runtime\\python.exe',
      acceleration: 'cuda',
      detail: null,
    },
    media: {
      available: true,
      version: 'ffmpeg 8.1',
      path: 'C:\\ffmpeg\\ffmpeg.exe',
      active_encoder: 'libopenh264',
      x264_available: false,
      detail: null,
    },
  },
  componentSetup: {
    analysis_offer: null,
    media_offer: null,
    x264_manual_offer: {
      id: 'media-x264',
      version: 'N-125716-g1b1f602699',
      filename: 'ffmpeg-x264.zip',
      download_size_bytes: 1,
      license_url: 'https://example.com/license',
    },
  },
  platformCompatibility: {
    status: 'supported',
    reason: 'supported',
    platform: 'win32',
    architecture: 'x64',
    build_number: 26100,
    installation_type: 'Client',
  },
  logsPath: 'C:\\logs',
};

function metadata(path: string): VideoMetadata {
  return {
    path,
    duration_seconds: 10,
    width: 1280,
    height: 720,
    fps: 30,
    variable_frame_rate: false,
    video_codec: 'h264',
    audio_codec: 'aac',
    container: 'mp4',
  };
}

const calibration = {
  video_width: 1280,
  video_height: 720,
  points: {
    top_left: [300, 200] as [number, number],
    top_right: [900, 200] as [number, number],
    bottom_right: [1000, 600] as [number, number],
    bottom_left: [200, 600] as [number, number],
  },
};

const tableAnalysis = {} as TableAnalysis;

describe('App workflow notices and multi-task entry', () => {
  let taskListener: ((event: AppEvent) => void) | null;
  let selectVideos: ReturnType<typeof vi.fn>;

  // "Analyze" finds the table first; analysis starts by itself once the corners
  // come back, so the flow is detect -> analyse with no confirm step.
  const confirmDetectedTable = () => act(() => taskListener?.({
    type: 'calibration-result',
    taskId: 'calibration-task-1',
    calibration,
    tableAnalysis,
  }));

  beforeEach(() => {
    bootstrap.settings.language = 'zh-CN';
    window.localStorage.clear();
    taskListener = null;
    selectVideos = vi.fn().mockResolvedValue([]);
    const api = {
      bootstrap: vi.fn().mockResolvedValue(bootstrap),
      onTaskEvent: vi.fn((listener: (event: AppEvent) => void) => {
        taskListener = listener;
        return () => { taskListener = null; };
      }),
      onCloseRequested: vi.fn(() => () => undefined),
      onUpdateState: vi.fn(() => () => undefined),
      getUpdateState: vi.fn().mockResolvedValue({
        status: 'idle',
        version: null,
        message: null,
      }),
      openExternalUrl: vi.fn().mockResolvedValue(undefined),
      revealLogs: vi.fn().mockResolvedValue(undefined),
      revealOutput: vi.fn().mockResolvedValue(undefined),
      saveReviewLabels: vi.fn().mockResolvedValue(undefined),
      saveReviewDraft: vi.fn().mockResolvedValue(undefined),
      loadReviewDraft: vi.fn().mockResolvedValue(null),
      openReviewLabels: vi.fn().mockResolvedValue(undefined),
      burnScoreOverlay: vi.fn(),
      selectVideos,
      joinVideos: vi.fn().mockResolvedValue({
        video: { path: 'C:\\video\\IMG_2 - joined.mp4', name: 'IMG_2 - joined.mp4', size: 300, mediaUrl: 'ttcut-media://joined' },
        firstPartSeconds: 600, partCount: 2,
      }),
      probeVideo: vi.fn((path: string) => Promise.resolve(metadata(path))),
      startAutoCalibration: vi.fn().mockResolvedValue('calibration-task-1'),
      startAnalysis: vi.fn().mockResolvedValue('analysis-task-1'),
      startExport: vi.fn().mockResolvedValue('export-task-1'),
      cancelTask: vi.fn().mockResolvedValue(undefined),
      listHistory: vi.fn().mockResolvedValue([]),
      saveSettings: vi.fn((settings) => Promise.resolve(settings)),
    } as unknown as TTcutApi;
    Object.defineProperty(window, 'ttcut', { configurable: true, value: api });
  });

  afterEach(() => {
    bootstrap.settings.language = 'zh-CN';
    bootstrap.components.analysis.acceleration = 'cuda';
    window.localStorage.clear();
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('shows a safe verification error with a manual-download action', async () => {
    bootstrap.settings.language = 'en';
    vi.mocked(window.ttcut.getUpdateState).mockResolvedValue({
      status: 'error',
      version: null,
      message: 'UPDATE_VERIFICATION_FAILED',
    });
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: 'Settings' }));

    expect(await screen.findByText('The downloaded update could not be verified. Download it manually from the official release page.')).toBeVisible();
    const manualDownload = screen.getByRole('button', { name: 'Download update manually' });
    fireEvent.click(manualDownload);
    expect(window.ttcut.openExternalUrl).toHaveBeenCalledWith('https://github.com/vivian-wong/TTcut/releases');
  });

  it('does not expose an export strategy setting', async () => {
    bootstrap.settings.language = 'en';
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: 'Settings' }));

    expect(screen.queryByRole('heading', { name: 'Export strategy' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Compatible mode|Fast segmented mode/ })).toBeNull();
  });

  it('keeps the video selection page copy to its two requested messages', async () => {
    render(<App />);

    await screen.findByRole('heading', { name: '选择比赛视频' });
    expect(screen.getByRole('button', { name: '选择或将文件拖到这里' })).toBeVisible();
    expect(document.querySelector('.drop-zone .drop-icon')).toBeVisible();
    expect(screen.queryByText('选择 MP4 或 MOV 比赛视频开始本地分析，支持多任务批量处理。')).toBeNull();
    expect(screen.queryByText('或将 MP4 / MOV 文件拖到这里')).toBeNull();
    expect(screen.queryByText(/单个|一次只能处理一个/)).toBeNull();
  });

  it('groups both timing controls into one card and applies the glass-radio style to settings choices', async () => {
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: '设置' }));

    const timingCard = document.querySelector('.timing-settings-card');
    expect(timingCard).not.toBeNull();
    expect(document.querySelectorAll('.timing-settings-card')).toHaveLength(1);
    expect(within(timingCard as HTMLElement).getByRole('heading', { name: '回合前时间' })).toBeVisible();
    expect(within(timingCard as HTMLElement).getByRole('heading', { name: '回合后时间' })).toBeVisible();
    expect(screen.getByRole('radio', { name: '简体中文' })).toBeChecked();
    expect(screen.getByRole('radio', { name: '自动' })).toBeChecked();
    expect(screen.getByRole('radiogroup', { name: '语言' })).toHaveClass('glass-radio-group');
    expect(within(screen.getByRole('radiogroup', { name: '回合前时间' })).getByRole('radio', { name: '中' })).toBeChecked();
    expect(within(screen.getByRole('radiogroup', { name: '回合后时间' })).getByRole('radio', { name: '短' })).toBeChecked();
  });

  it('hides the temporary BlurBall threshold controls and uses session defaults', async () => {
    const selected = {
      path: 'C:\\video\\threshold.mp4', name: 'threshold.mp4', size: 100, mediaUrl: 'ttcut-media://threshold',
    };
    selectVideos.mockResolvedValue([selected]);
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: '设置' }));
    expect(screen.queryByRole('heading', { name: '分析精度' })).toBeNull();
    expect(screen.queryByRole('slider')).toBeNull();
    expect(window.ttcut.saveSettings).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '自动剪辑' }));
    fireEvent.click(await screen.findByRole('button', { name: '选择或将文件拖到这里' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze' }));
    confirmDetectedTable();

    await waitFor(() => expect(window.ttcut.startAnalysis).toHaveBeenCalledWith(expect.objectContaining({
      videoPath: selected.path,
      analysisMode: 'full',
      blurballConfidenceThreshold: 0.5,
      blurballStage1ConfidenceThreshold: 0.3,
      blurballStage2ConfidenceThreshold: 0.5,
    })));
  });

  it('shows the new text identity without legacy branding or author links', async () => {
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: '设置' }));
    expect(screen.getByRole('heading', { name: "Vivian's TT Cutting Tool" })).toBeVisible();
    expect(screen.queryByText(/TTcut/i)).toBeNull();
    expect(screen.queryByText('1.2.9')).toBeNull();
    expect(screen.queryByRole('button', { name: '联系作者' })).toBeNull();
    expect(screen.queryByRole('button', { name: '打赏作者' })).toBeNull();
  });

  it('does not expose a ball model selector', async () => {
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: '设置' }));

    expect(screen.queryByRole('heading', { name: '球识别模型' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Ball recognition model' })).toBeNull();
    expect(screen.queryByRole('button', { name: /新模型|旧模型|New model|Old model/ })).toBeNull();
  });

  it('keeps the BlurBall flow ready when bootstrap resolves the CPU component', async () => {
    bootstrap.settings.language = 'en';
    bootstrap.components.analysis.acceleration = 'cpu';

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'Choose match videos' })).toBeVisible();
  });

  it('hides the automatic calibration failure notice after three seconds', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: '选择比赛视频' });
    vi.useFakeTimers();

    act(() => taskListener?.({
      type: 'error',
      taskId: 'analysis-task',
      code: 'AUTO_CALIBRATION_FAILED',
      message: 'AUTO_CALIBRATION_FAILED',
    }));

    expect(screen.getByRole('status')).toHaveTextContent('自动标定不可靠，请改用手动标定。');
    act(() => vi.advanceTimersByTime(2_999));
    expect(screen.getByRole('status')).toBeVisible();
    act(() => vi.advanceTimersByTime(1));
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('opens multi-task clipping directly without the test confirmation', async () => {
    const videos: SelectedVideo[] = [
      {
        path: 'C:\\video\\first.mp4',
        name: 'first.mp4',
        size: 100,
        mediaUrl: 'ttcut-media://first',
      },
      {
        path: 'C:\\video\\second.mp4',
        name: 'second.mp4',
        size: 200,
        mediaUrl: 'ttcut-media://second',
      },
    ];
    selectVideos.mockResolvedValue(videos);
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<App />);
    await screen.findByRole('heading', { name: '选择比赛视频' });

    fireEvent.click(screen.getByRole('button', { name: '选择或将文件拖到这里' }));

    await screen.findByRole('heading', { name: '多任务剪辑' });
    await waitFor(() => expect(screen.getByText('first.mp4')).toBeVisible());
    expect(confirm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '设置' }));
    expect(await screen.findByRole('heading', { name: '设置' })).toBeVisible();
    expect(screen.getByText('first.mp4')).not.toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: '自动剪辑' }));
    expect(await screen.findByText('first.mp4')).toBeVisible();
    expect(window.ttcut.cancelTask).not.toHaveBeenCalled();
  });

  it('returns to an active single-video process across history and settings', async () => {
    bootstrap.settings.language = 'en';
    selectVideos.mockResolvedValue([{
      path: 'C:\\video\\first.mp4', name: 'first.mp4', size: 100, mediaUrl: 'ttcut-media://first',
    }]);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Choose or drop a file here' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze' }));
    confirmDetectedTable();
    await waitFor(() => expect(window.ttcut.startAnalysis).toHaveBeenCalled());
    expect(await screen.findByRole('heading', { name: 'Analyzing video' })).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'History' }));
    expect(await screen.findByRole('heading', { name: 'History' })).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Auto Cut' }));
    expect(await screen.findByRole('heading', { name: 'Analyzing video' })).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    expect(await screen.findByRole('heading', { name: 'Settings' })).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Auto Cut' }));
    expect(await screen.findByRole('heading', { name: 'Analyzing video' })).toBeVisible();
    expect(window.ttcut.startAnalysis).toHaveBeenCalledTimes(1);
    expect(window.ttcut.cancelTask).not.toHaveBeenCalled();
  });

  it('returns home when analysis finishes while another page is open', async () => {
    bootstrap.settings.language = 'en';
    const selected = {
      path: 'C:\\video\\first.mp4', name: 'first.mp4', size: 100, mediaUrl: 'ttcut-media://first',
    };
    selectVideos.mockResolvedValue([selected]);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Choose or drop a file here' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze' }));
    confirmDetectedTable();
    await waitFor(() => expect(window.ttcut.startAnalysis).toHaveBeenCalled());
    await screen.findByRole('heading', { name: 'Analyzing video' });
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));

    act(() => taskListener?.({
      type: 'analysis-result',
      taskId: 'analysis-task-1',
      analysisId: '11111111-1111-4111-8111-111111111111',
      calibration,
      data: {
        schema_version: 1,
        video: metadata(selected.path),
        rallies: [{ id: 'rally_001', index: 1, bounce_count: 5, start_time_seconds: 1, end_time_seconds: 5 }],
        calibration,
      },
    }));
    fireEvent.click(screen.getByRole('button', { name: 'Auto Cut' }));

    expect(await screen.findByRole('heading', { name: 'Choose match videos' })).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Choose a cutting mode' })).toBeNull();
  });

  it('returns to active cutting but goes home after export completes', async () => {
    bootstrap.settings.language = 'en';
    const selected = {
      path: 'C:\\video\\first.mp4', name: 'first.mp4', size: 100, mediaUrl: 'ttcut-media://first',
    };
    selectVideos.mockResolvedValue([selected]);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Choose or drop a file here' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze' }));
    confirmDetectedTable();
    await waitFor(() => expect(window.ttcut.startAnalysis).toHaveBeenCalled());
    act(() => taskListener?.({
      type: 'analysis-result',
      taskId: 'analysis-task-1',
      analysisId: '11111111-1111-4111-8111-111111111111',
      calibration,
      data: {
        schema_version: 1,
        video: metadata(selected.path),
        rallies: [{ id: 'rally_001', index: 1, bounce_count: 5, start_time_seconds: 1, end_time_seconds: 5 }],
        calibration,
      },
    }));
    fireEvent.click(await screen.findByRole('button', { name: 'Start cutting' }));
    expect(await screen.findByRole('heading', { name: 'Preparing' })).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    fireEvent.click(screen.getByRole('button', { name: 'Auto Cut' }));
    expect(await screen.findByRole('heading', { name: 'Preparing' })).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    act(() => taskListener?.({
      type: 'export-result',
      taskId: 'export-task-1',
      data: {
        taskId: 'export-task-1',
        analysisId: '11111111-1111-4111-8111-111111111111',
        outputPath: 'C:\\video\\first_TTcut.mp4',
        outputName: 'first_TTcut.mp4',
        mediaUrl: 'ttcut-media://output',
        timing: {
          targetSeconds: 100,
          actualSeconds: 100.05,
          driftSeconds: 0.05,
          allowedDriftSeconds: 0.1,
          segmentCount: 1,
        },
      },
    }));
    fireEvent.click(screen.getByRole('button', { name: 'Auto Cut' }));
    expect(await screen.findByRole('heading', { name: 'Choose match videos' })).toBeVisible();
  });

  it('reopens a video from History with the saved review edits', async () => {
    bootstrap.settings.language = 'en';
    const id = '11111111-1111-4111-8111-111111111111';
    const video = { path: '/v/first.mp4', name: 'first.mp4', size: 100, mediaUrl: 'ttcut-media://first' };
    const rallies = [
      { id: 'rally_001', index: 1, bounce_count: 5, start_time_seconds: 1, end_time_seconds: 2 },
      { id: 'rally_002', index: 2, bounce_count: 6, start_time_seconds: 6, end_time_seconds: 7 },
    ];
    vi.mocked(window.ttcut.listHistory).mockResolvedValue([{
      schema_version: 1, id, analyzed_at: '2026-09-29T00:00:00Z', video_name: 'first.mp4', rally_count: 2,
      duration_seconds: 10, cover_url: null, source_status: 'available', completion_kind: 'analysis', output_path: null,
    }]);
    window.ttcut.openHistory = vi.fn().mockResolvedValue({
      analysisId: id, video, calibration,
      analysis: { schema_version: 1, video: metadata(video.path), calibration, rallies },
    });
    vi.mocked(window.ttcut.loadReviewDraft).mockResolvedValue({
      schema_version: 1, analysis_id: id, saved_at: '2026-09-29T00:00:00Z',
      clips: rallies.map((rally) => ({
        clipId: rally.id, source: 'detected' as const, sourceRallyId: rally.id, rallyIndex: rally.index, bounceCount: rally.bounce_count,
        defaultStart: rally.start_time_seconds, defaultEnd: rally.end_time_seconds,
        start: rally.start_time_seconds, end: rally.end_time_seconds, selected: rally.id === 'rally_001', favorite: rally.id === 'rally_001',
      })),
      reasons: [['rally_002', 'let']],
      match_score: { names: ['Viv', 'Yan'], text: '5, -4, 10' },
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      setTransform: vi.fn(), clearRect: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), fillText: vi.fn(),
    } as unknown as CanvasRenderingContext2D);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'History' }));
    await screen.findByRole('heading', { name: 'History' });
    await waitFor(() => expect(document.querySelector('.history-open')).not.toBeNull());
    fireEvent.click(document.querySelector('.history-open') as HTMLButtonElement);
    await waitFor(() => expect((screen.getByRole('checkbox', { name: 'Rally 2' }) as HTMLInputElement).checked).toBe(false));
    expect(screen.getByRole('combobox', { name: /Why removed\? Rally 2/ })).toHaveValue('let');
    expect(screen.getByDisplayValue('5, -4, 10')).toBeVisible();
    expect(window.ttcut.loadReviewDraft).toHaveBeenCalledWith(id);
    expect(screen.getByRole('button', { name: 'Remove favorite Rally 1' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'Remove favorite Rally 1' }));
    expect(screen.getByRole('button', { name: 'Favorite Rally 1' })).toHaveAttribute('aria-pressed', 'false');
    fireEvent.keyDown(window, { key: 'z', metaKey: true });
    expect(screen.getByRole('button', { name: 'Remove favorite Rally 1' })).toHaveAttribute('aria-pressed', 'true');
    await waitFor(() => expect(window.ttcut.saveReviewDraft).toHaveBeenCalledWith(expect.objectContaining({
      clips: expect.arrayContaining([expect.objectContaining({ clipId: 'rally_001', favorite: true })]),
    })));
  });

  it('joins several videos in file-name order and finds the table in the first', async () => {
    bootstrap.settings.language = 'en';
    selectVideos.mockResolvedValue([
      { path: 'C:\\video\\IMG_10.mp4', name: 'IMG_10.mp4', size: 100, mediaUrl: 'ttcut-media://10' },
      { path: 'C:\\video\\IMG_2.mp4', name: 'IMG_2.mp4', size: 100, mediaUrl: 'ttcut-media://2' },
    ]);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Join several videos into one match' }));
    const items = await screen.findAllByRole('listitem');
    expect(items.map((item) => item.querySelector('strong')?.textContent)).toEqual(['IMG_2.mp4', 'IMG_10.mp4']);
    fireEvent.click(screen.getByRole('button', { name: 'Join 2 videos' }));
    await waitFor(() => expect(window.ttcut.joinVideos).toHaveBeenCalledWith(['C:\\video\\IMG_2.mp4', 'C:\\video\\IMG_10.mp4']));
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze' }));
    await waitFor(() => expect(window.ttcut.startAutoCalibration).toHaveBeenCalledWith(expect.objectContaining({
      videoPath: 'C:\\video\\IMG_2 - joined.mp4', tableWindowSeconds: 600,
    })));
  });

  it('manual cut skips detection and opens an empty review', async () => {
    bootstrap.settings.language = 'en';
    const selected = { path: 'C:\\video\\manual.mp4', name: 'manual.mp4', size: 100, mediaUrl: 'ttcut-media://manual' };
    selectVideos.mockResolvedValue([selected]);
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      setTransform: vi.fn(), clearRect: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), fillText: vi.fn(),
    } as unknown as CanvasRenderingContext2D);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Choose or drop a file here' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Manual cut' }));
    await waitFor(() => expect(window.ttcut.startAnalysis).toHaveBeenCalledWith(expect.objectContaining({
      videoPath: selected.path, calibrationChoice: null,
    })));
    expect(window.ttcut.startAutoCalibration).not.toHaveBeenCalled();
    act(() => taskListener?.({
      type: 'analysis-result', taskId: 'analysis-task-1', analysisId: '11111111-1111-4111-8111-111111111111', calibration: null,
      data: { schema_version: 1, video: metadata(selected.path), rallies: [] },
    }));
    expect(await screen.findByRole('button', { name: 'Add rally' })).toBeVisible();
    expect(screen.queryByRole('checkbox', { name: 'Rally 1' })).toBeNull();
  });

  it('undoes and redoes review edits with Command-Z', async () => {
    bootstrap.settings.language = 'en';
    const selected = { path: 'C:\\video\\first.mp4', name: 'first.mp4', size: 100, mediaUrl: 'ttcut-media://first' };
    selectVideos.mockResolvedValue([selected]);
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      setTransform: vi.fn(), clearRect: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), fillText: vi.fn(),
    } as unknown as CanvasRenderingContext2D);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Choose or drop a file here' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze' }));
    confirmDetectedTable();
    await waitFor(() => expect(window.ttcut.startAnalysis).toHaveBeenCalled());
    act(() => taskListener?.({
      type: 'analysis-result', taskId: 'analysis-task-1', analysisId: '11111111-1111-4111-8111-111111111111', calibration,
      data: {
        schema_version: 1, video: metadata(selected.path), calibration,
        rallies: [
          { id: 'rally_001', index: 1, bounce_count: 5, start_time_seconds: 1, end_time_seconds: 2 },
          { id: 'rally_002', index: 2, bounce_count: 6, start_time_seconds: 6, end_time_seconds: 7 },
        ],
      },
    }));
    const box = () => screen.getByRole('checkbox', { name: 'Rally 2' }) as HTMLInputElement;
    expect(box().checked).toBe(true);
    fireEvent.click(box());
    expect(box().checked).toBe(false);
    fireEvent.keyDown(window, { key: 'z', metaKey: true });
    expect(box().checked).toBe(true);
    fireEvent.keyDown(window, { key: 'z', metaKey: true, shiftKey: true });
    expect(box().checked).toBe(false);
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true });
    expect(box().checked).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Join rallies 1 and 2' }));
    expect(screen.queryByRole('checkbox', { name: 'Rally 2' })).toBeNull();
    expect(document.querySelectorAll('.timeline-clip')).toHaveLength(1);
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true });
    expect(box().checked).toBe(true);
    expect(document.querySelectorAll('.timeline-clip')).toHaveLength(2);
    fireEvent.keyDown(window, { key: 'z', ctrlKey: true, shiftKey: true });
    expect(screen.queryByRole('checkbox', { name: 'Rally 2' })).toBeNull();
    expect(document.querySelectorAll('.timeline-clip')).toHaveLength(1);
  });

  it('edits explicit custom ranges, preserves them on export cancellation, and resets them on back', async () => {
    bootstrap.settings.language = 'en';
    const selected = {
      path: 'C:\\video\\first.mp4', name: 'first.mp4', size: 100, mediaUrl: 'ttcut-media://first',
    };
    selectVideos.mockResolvedValue([selected]);
    const play = vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
    const pause = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined);
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      setTransform: vi.fn(), clearRect: vi.fn(), beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), fillText: vi.fn(),
    } as unknown as CanvasRenderingContext2D);
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: 'Choose or drop a file here' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Analyze' }));
    confirmDetectedTable();
    await waitFor(() => expect(window.ttcut.startAnalysis).toHaveBeenCalled());
    act(() => taskListener?.({
      type: 'analysis-result',
      taskId: 'analysis-task-1',
      analysisId: '11111111-1111-4111-8111-111111111111',
      calibration,
      data: {
        schema_version: 1,
        video: metadata(selected.path),
        rallies: [
          { id: 'rally_001', index: 1, bounce_count: 5, start_time_seconds: 1, end_time_seconds: 2 },
          { id: 'rally_002', index: 2, bounce_count: 6, start_time_seconds: 6, end_time_seconds: 7 },
        ],
        calibration,
      },
    }));

    // analysis lands straight on the review step
    expect(await screen.findByRole('region', { name: 'Custom cut timeline' })).toBeVisible();
    expect(document.querySelector('.custom-workspace-shell')).not.toBeNull();
    expect(document.querySelector('.custom-workspace')).not.toBeNull();
    const monitor = document.querySelector('.custom-monitor video') as HTMLVideoElement;
    expect(monitor.controls).toBe(false);
    Object.defineProperty(monitor, 'paused', { configurable: true, value: true });
    fireEvent.click(monitor);
    expect(play).toHaveBeenCalledTimes(1);
    Object.defineProperty(monitor, 'paused', { configurable: true, value: false });
    fireEvent.click(monitor);
    expect(pause).toHaveBeenCalledTimes(1);
    play.mockClear();
    pause.mockClear();
    Object.defineProperty(monitor, 'paused', { configurable: true, value: true });
    fireEvent.keyDown(window, { key: ' ', code: 'Space' });
    expect(play).toHaveBeenCalledTimes(1);
    Object.defineProperty(monitor, 'paused', { configurable: true, value: false });
    fireEvent.keyDown(window, { key: ' ', code: 'Space' });
    expect(pause).toHaveBeenCalledTimes(1);

    const viewport = document.querySelector('.timeline-viewport') as HTMLDivElement;
    const track = document.querySelector('.timeline-track') as HTMLDivElement;
    expect(track).not.toBeNull();
    const trackWindow = document.querySelector('.timeline-track-window') as HTMLDivElement;
    expect(trackWindow).not.toBeNull();
    expect(document.querySelector('.custom-rally-table thead')).toBeNull();
    expect(document.querySelector('.timeline-toolbar')).toBeNull();
    expect(screen.getByRole('button', { name: 'Add rally' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: 'Delete rally' })).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(screen.getByRole('button', { name: 'Add rally' }));
    expect(screen.getByRole('button', { name: 'Add rally' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.contextMenu(document.querySelector('.custom-workspace')!);
    expect(screen.getByRole('button', { name: 'Add rally' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getAllByText(/^\d{2}:\d{2}\.\d$/)).toHaveLength(4);
    expect(screen.getAllByText(/^\d+\.\ds$/)).toHaveLength(2);
    const zoomBefore = Number(viewport.dataset.zoom);
    fireEvent.wheel(trackWindow, { ctrlKey: true, deltaY: -120, clientX: 0.5 });
    expect(Number(viewport.dataset.zoom)).toBeGreaterThan(zoomBefore);
    fireEvent.wheel(trackWindow, { ctrlKey: true, deltaY: 120, clientX: 0.5 });
    expect(Number(viewport.dataset.zoom)).toBeCloseTo(zoomBefore, 5);
    viewport.scrollLeft = 0.25;
    fireEvent.scroll(viewport);
    expect(track.style.transform).toBe('translateX(0px)');
    viewport.scrollLeft = 0;
    fireEvent.scroll(viewport);
    vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({
      x: 0, y: 0, left: 0, top: 0, right: 1, bottom: 78, width: 1, height: 78, toJSON: () => ({}),
    });
    const playhead = screen.getByRole('slider', { name: 'Custom cut timeline' });
    Object.defineProperty(playhead, 'setPointerCapture', { configurable: true, value: vi.fn() });
    fireEvent.pointerDown(playhead, { pointerId: 7, clientX: 0.2 });
    fireEvent.pointerMove(playhead, { pointerId: 7, clientX: 0.6 });
    expect(monitor.currentTime).toBeGreaterThan(0);
    expect(Number(playhead.getAttribute('aria-valuenow'))).toBeCloseTo(monitor.currentTime, 4);
    fireEvent.pointerUp(playhead, { pointerId: 7, clientX: 0.6 });
    Object.defineProperty(monitor, 'paused', { configurable: true, value: true });
    playhead.focus();
    fireEvent.keyDown(playhead, { key: ' ', code: 'Space' });
    expect(play).toHaveBeenCalledTimes(2);

    expect(screen.queryByRole('button', { name: 'Preview' })).toBeNull();
    expect(document.querySelectorAll('.timeline-clip')).toHaveLength(2);
    const shortClip = document.querySelector('.timeline-clip') as HTMLDivElement;
    expect(shortClip.style.width).toBe('1px');
    expect(shortClip.querySelectorAll('.clip-boundary-marker')).toHaveLength(0);
    const shortStartHandle = screen.getByRole('slider', { name: 'Resize clip start 1' });
    const shortEndHandle = screen.getByRole('slider', { name: 'Resize clip end 1' });
    const clipWidth = Number.parseFloat(shortClip.style.width);
    const startRight = Number.parseFloat(shortStartHandle.style.left) + Number.parseFloat(shortStartHandle.style.width);
    const endLeft = clipWidth - Number.parseFloat(shortEndHandle.style.right) - Number.parseFloat(shortEndHandle.style.width);
    expect(startRight).toBeCloseTo(endLeft, 5);
    Object.defineProperty(shortStartHandle, 'setPointerCapture', { configurable: true, value: vi.fn() });
    Object.defineProperty(shortEndHandle, 'setPointerCapture', { configurable: true, value: vi.fn() });
    fireEvent.pointerDown(shortStartHandle, { pointerId: 81, clientX: 0 });
    expect(document.querySelector('.resize-feedback')).toHaveAttribute('data-edge', 'start');
    fireEvent.pointerUp(shortStartHandle, { pointerId: 81, clientX: 0 });
    fireEvent.pointerDown(shortEndHandle, { pointerId: 82, clientX: 1 });
    expect(document.querySelector('.resize-feedback')).toHaveAttribute('data-edge', 'end');
    fireEvent.pointerUp(shortEndHandle, { pointerId: 82, clientX: 1 });
    const rallyCheckboxes = screen.getAllByRole('checkbox', { name: /Rally/ });
    expect(rallyCheckboxes).toHaveLength(2);
    expect(rallyCheckboxes.every((input) => (input as HTMLInputElement).checked)).toBe(true);
    expect(rallyCheckboxes.every((input) => input.closest('label')?.classList.contains('rally-checkbox'))).toBe(true);
    expect(rallyCheckboxes.every((input) => input.closest('label')?.querySelector('.export-checkbox-gloss') === null)).toBe(true);

    fireEvent.click(screen.getByRole('checkbox', { name: 'Rally 2' }));
    expect(document.querySelectorAll('.timeline-clip')).toHaveLength(1);
    const endHandle = screen.getByRole('slider', { name: 'Resize clip end 1' });
    const defaultEnd = Number(endHandle.getAttribute('aria-valuenow'));
    fireEvent.keyDown(endHandle, { key: 'ArrowLeft' });
    const editedEnd = Number(screen.getByRole('slider', { name: 'Resize clip end 1' }).getAttribute('aria-valuenow'));
    expect(editedEnd).toBeLessThan(defaultEnd);

    Object.defineProperty(endHandle, 'setPointerCapture', { configurable: true, value: vi.fn() });
    fireEvent.pointerDown(endHandle, { pointerId: 8, clientX: 10 });
    fireEvent.pointerMove(endHandle, { pointerId: 8, clientX: 9.9 });
    expect(screen.getByText('-1.00 s')).toBeVisible();
    fireEvent.pointerUp(endHandle, { pointerId: 8, clientX: 9.9 });
    expect(screen.queryByText('-1.00 s')).toBeNull();
    const draggedEnd = Number(screen.getByRole('slider', { name: 'Resize clip end 1' }).getAttribute('aria-valuenow'));
    expect(draggedEnd).toBeLessThan(editedEnd);

    const startCutting = screen.getByRole('button', { name: 'Start cutting' });
    fireEvent.pointerEnter(startCutting);
    const exportLauncher = startCutting.closest('.floating-launcher');
    if (!exportLauncher) throw new Error('Missing export launcher.');
    const rallyVideos = screen.getByRole('checkbox', { name: 'Export rally videos' });
    const premiereXml = screen.getByRole('checkbox', { name: 'Export XML' });
    fireEvent.click(rallyVideos);
    expect(exportLauncher).toHaveClass('is-open');
    fireEvent.click(rallyVideos);
    fireEvent.blur(rallyVideos, { relatedTarget: null });
    expect(exportLauncher).toHaveClass('is-open');
    fireEvent.click(rallyVideos);
    fireEvent.click(premiereXml);
    expect(rallyVideos.closest('label')).toHaveClass('export-checkbox');
    expect(premiereXml.closest('label')).toHaveClass('export-checkbox');
    expect(rallyVideos.closest('label')?.querySelector('svg')).toBeNull();
    expect(premiereXml.closest('label')?.querySelector('svg')).toBeNull();
    fireEvent.click(startCutting);
    await waitFor(() => expect(window.ttcut.startExport).toHaveBeenCalledWith(expect.objectContaining({
      selection: {
        mode: 'custom',
        segments: [{ clip_id: 'rally_001', source: 'detected', rally_id: 'rally_001', display_index: 1, start_time_seconds: 0, end_time_seconds: draggedEnd }],
      },
      outputs: { combined_video: true, rally_videos: true, premiere_xml: true },
    })));
    expect(window.ttcut.saveReviewLabels).toHaveBeenCalledWith(expect.objectContaining({
      schema_version: 1,
      analysis_id: '11111111-1111-4111-8111-111111111111',
      clips: expect.arrayContaining([expect.objectContaining({ clip_id: 'rally_002', label: 'junk', reason: 'handed_back' })]),
    }));
    act(() => taskListener?.({
      type: 'error', taskId: 'export-task-1', code: 'EXPORT_CANCELLED', message: 'EXPORT_CANCELLED',
    }));
    expect(await screen.findByRole('region', { name: 'Custom cut timeline' })).toBeVisible();
    expect(Number(screen.getByRole('slider', { name: 'Resize clip end 1' }).getAttribute('aria-valuenow'))).toBe(draggedEnd);
    expect(screen.getByRole('checkbox', { name: 'Export rally videos' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Export XML' })).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(await screen.findByRole('heading', { name: 'Choose a cutting mode' })).toBeVisible();
    expect(document.querySelector('.mode-card-navigate .mode-card-chevron')).not.toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Custom/ }));
    expect(Number(screen.getByRole('slider', { name: 'Resize clip end 1' }).getAttribute('aria-valuenow'))).toBe(defaultEnd);
    expect(screen.getAllByRole('checkbox', { name: /Rally/ }).every((input) => (input as HTMLInputElement).checked)).toBe(true);
  });

  it('never shows a support prompt after an export', async () => {
    render(<App />);
    await screen.findByRole('heading', { name: '选择比赛视频' });

    act(() => taskListener?.({
      type: 'export-result',
      taskId: 'export-task-1',
      data: {
        taskId: 'export-task-1',
        analysisId: '11111111-1111-4111-8111-111111111111',
        outputPath: 'C:\\video\\first_TTcut.mp4',
        outputName: 'first_TTcut.mp4',
        mediaUrl: 'ttcut-media://output',
        timing: {
          targetSeconds: 100,
          actualSeconds: 102.128,
          driftSeconds: 2.128,
          allowedDriftSeconds: 3.4,
          segmentCount: 73,
        },
      },
    }));

    expect(await screen.findByRole('status')).toHaveTextContent('+2.13');
    expect(screen.queryByRole('region', { name: '使用与赞助提示' })).toBeNull();
  });

  it('shows a successful export page with warning details and a logs action', async () => {
    bootstrap.settings.language = 'en';
    render(<App />);
    await screen.findByRole('heading', { name: 'Choose match videos' });

    act(() => taskListener?.({
      type: 'export-result',
      taskId: 'export-task-1',
      data: {
        taskId: 'export-task-1',
        analysisId: '11111111-1111-4111-8111-111111111111',
        outputPath: 'C:\\video\\first_TTcut.mp4',
        outputName: 'first_TTcut.mp4',
        mediaUrl: 'ttcut-media://output',
        timing: {
          targetSeconds: 100,
          actualSeconds: 102.128,
          driftSeconds: 2.128,
          allowedDriftSeconds: 0.1,
          segmentCount: 1,
        },
        warning: {
          code: 'EXPORT_DURATION_MISMATCH',
          message: 'EXPORT_DURATION_MISMATCH: target=100 actual=102.128',
        },
      },
    }));

    expect(await screen.findByRole('heading', { name: 'Export complete' })).toBeVisible();
    expect(screen.getByText('C:\\video\\first_TTcut.mp4')).toBeVisible();
    expect(screen.getByText('The video was exported with a processing warning')).toBeVisible();
    expect(screen.getByText('EXPORT_DURATION_MISMATCH')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Open logs folder' }));
    expect(window.ttcut.revealLogs).toHaveBeenCalledTimes(1);
  });
});
