import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { CustomCutPage } from '../src/renderer/CustomCutPage';
import type { AnalysisResultV1, ExportRequest } from '../src/shared/contracts';
import type { SelectedVideo } from '../src/shared/api';
import type { CustomRallyClip } from '../src/domain/custom-clips';
import { messages } from '../src/renderer/i18n';

const analysis: AnalysisResultV1 = {
  schema_version: 1,
  video: { path: 'D:/match.mp4', duration_seconds: 10, width: 1280, height: 720, fps: 30, variable_frame_rate: false, video_codec: 'h264', audio_codec: 'aac', container: 'mp4' },
  rallies: [{ id: 'rally_001', index: 1, bounce_count: 3, start_time_seconds: 3, end_time_seconds: 4 }],
  bounce_times_seconds: [3.2, 3.8, 7.2, 7.9],
};

const video: SelectedVideo = { path: analysis.video.path, name: 'match.mp4', size: 1, mediaUrl: 'ttcut-media://match' };
const initialClips: CustomRallyClip[] = [{
  clipId: 'rally_001', source: 'detected', sourceRallyId: 'rally_001', rallyIndex: 1, bounceCount: 3,
  defaultStart: 3, defaultEnd: 4, start: 3, end: 4, selected: true,
}];

function Harness() {
  const [clips, setClips] = useState(initialClips);
  const [outputs, setOutputs] = useState<NonNullable<ExportRequest['outputs']>>({ combined_video: true, rally_videos: false, premiere_xml: false });
  return <CustomCutPage video={video} analysis={analysis} clips={clips} translations={messages('en')} mediaAvailable onClipsChange={setClips} onToggleAll={vi.fn()} outputs={outputs} onOutputsChange={setOutputs} onExport={vi.fn()} />;
}

describe('manual timeline tools', () => {
  it('keeps export options open while the pointer moves from the trigger into the popover', () => {
    vi.useFakeTimers();
    try {
      render(<Harness />);
      const launcher = document.querySelector('.custom-export-launcher') as HTMLDivElement;
      const options = screen.getByRole('group', { name: 'Custom export options' });
      const startCutting = screen.getByRole('button', { name: 'Start cutting' });

      fireEvent.pointerEnter(startCutting);
      expect(launcher).toHaveClass('is-open');
      fireEvent.pointerLeave(launcher);
      fireEvent.pointerEnter(options);
      act(() => vi.advanceTimersByTime(200));
      expect(launcher).toHaveClass('is-open');

      fireEvent.pointerLeave(options);
      act(() => vi.advanceTimersByTime(200));
      expect(launcher).not.toHaveClass('is-open');
    } finally {
      cleanup();
      vi.useRealTimers();
    }
  });

  it('creates and deletes a one-second manual clip from the icon-only tools', () => {
    const width = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(100);
    render(<Harness />);
    const track = document.querySelector('.timeline-track-window') as HTMLDivElement;
    vi.spyOn(track, 'getBoundingClientRect').mockReturnValue({ x: 0, y: 0, left: 0, top: 0, right: 100, bottom: 42, width: 100, height: 42, toJSON: () => ({}) });

    fireEvent.click(screen.getByRole('button', { name: 'Add rally' }));
    fireEvent.pointerDown(track, { button: 2, clientX: 70, clientY: 20 });
    fireEvent.contextMenu(track);
    expect(document.querySelector('.timeline-clip[data-clip-id^="manual_"]')).toBeNull();
    expect(screen.getByRole('button', { name: 'Add rally' })).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(screen.getByRole('button', { name: 'Add rally' }));
    fireEvent.pointerDown(track, { clientX: 70, clientY: 20 });
    fireEvent.pointerUp(track, { clientX: 70, clientY: 20 });
    const manualClip = document.querySelector<HTMLElement>('.timeline-clip[data-clip-id^="manual_"]');
    expect(manualClip).not.toBeNull();
    expect(screen.getByText('Bounces 2')).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'Delete rally' }));
    fireEvent.pointerEnter(manualClip!);
    expect(manualClip).toHaveClass('delete-target');
    expect(manualClip!.querySelector('span')).toBeNull();
    fireEvent.pointerDown(manualClip!, { button: 2, clientX: 75, clientY: 20 });
    fireEvent.contextMenu(manualClip!);
    expect(document.querySelector('.timeline-clip[data-clip-id^="manual_"]')).not.toBeNull();
    expect(screen.getByRole('button', { name: 'Delete rally' })).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(screen.getByRole('button', { name: 'Delete rally' }));
    fireEvent.pointerEnter(manualClip!);
    fireEvent.pointerDown(manualClip!, { clientX: 75, clientY: 20 });
    expect(document.querySelector('.timeline-clip[data-clip-id^="manual_"]')).toBeNull();
    width.mockRestore();
  });

  it('drags out a manual clip with the add tool while the video follows the pointer', () => {
    cleanup();
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(100);
    render(<Harness />);
    const track = document.querySelector('.timeline-track-window') as HTMLDivElement;
    vi.spyOn(track, 'getBoundingClientRect').mockReturnValue({ x: 0, y: 0, left: 0, top: 0, right: 100, bottom: 62, width: 100, height: 62, toJSON: () => ({}) });
    const monitor = document.querySelector('.custom-monitor video') as HTMLVideoElement;
    Object.defineProperty(monitor, 'currentTime', { configurable: true, writable: true, value: 0 });
    fireEvent.click(screen.getByRole('button', { name: 'Add rally' }));
    fireEvent.pointerDown(track, { pointerId: 3, clientX: 50, clientY: 20 });
    fireEvent.pointerMove(track, { pointerId: 3, clientX: 65, clientY: 20 });
    expect(document.querySelector('[data-testid="timeline-draft"]')).not.toBeNull();
    expect(monitor.currentTime).toBeCloseTo(6.5, 1);
    fireEvent.pointerUp(track, { pointerId: 3, clientX: 70, clientY: 20 });
    const clip = document.querySelector<HTMLElement>('.timeline-clip[data-clip-id^="manual_"]');
    expect(clip).not.toBeNull();
    // 10 px per second on this 10 s, 100 px timeline: 5 s to 7 s
    expect(parseFloat(clip!.style.left)).toBeCloseTo(50, 0);
    expect(parseFloat(clip!.style.width)).toBeCloseTo(20, 0);
  });

  it('marks a rally with M at its start and M again at its end', () => {
    cleanup();
    render(<Harness />);
    const monitor = document.querySelector('.custom-monitor video') as HTMLVideoElement;
    Object.defineProperty(monitor, 'currentTime', { configurable: true, writable: true, value: 0 });
    monitor.currentTime = 5;
    fireEvent.keyDown(window, { key: 'm' });
    expect(screen.getByText(/press M again to end it/)).toBeVisible();
    monitor.currentTime = 8;
    fireEvent.keyDown(window, { key: 'm' });
    expect(document.querySelector('.timeline-clip[data-clip-id^="manual_"]')).not.toBeNull();
    expect(Number(screen.getByRole('slider', { name: /Resize clip end 2/ }).getAttribute('aria-valuenow'))).toBeCloseTo(8, 3);
    monitor.currentTime = 9;
    fireEvent.keyDown(window, { key: 'M' });
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByText(/press M again/)).toBeNull();
  });
});

it('favorites the clip under the playhead with F and toggles the sidebar star without playback', () => {
  cleanup();
  render(<Harness />);
  const monitor = document.querySelector('video') as HTMLVideoElement;
  const play = vi.spyOn(monitor, 'play').mockResolvedValue();
  monitor.currentTime = 3.5;
  fireEvent.keyDown(window, { key: 'f' });
  const star = screen.getByRole('button', { name: 'Remove favorite Rally 1' });
  expect(star).toHaveAttribute('aria-pressed', 'true');
  expect(document.querySelector('.timeline-clip > span')).toHaveTextContent('★ 1');
  fireEvent.keyDown(window, { key: 'f', repeat: true });
  fireEvent.keyDown(window, { key: 'f', ctrlKey: true });
  expect(star).toHaveAttribute('aria-pressed', 'true');
  monitor.currentTime = 4; // end is excluded: a gap must not favorite the preceding clip
  fireEvent.keyDown(window, { key: 'f' });
  expect(star).toHaveAttribute('aria-pressed', 'true');
  fireEvent.click(star);
  expect(screen.getByRole('button', { name: 'Favorite Rally 1' })).toHaveAttribute('aria-pressed', 'false');
  expect(play).not.toHaveBeenCalled();
  play.mockRestore();
});

it('does not steal F from text entry or toggle an unchecked clip', () => {
  cleanup();
  render(<Harness />);
  const monitor = document.querySelector('video') as HTMLVideoElement;
  monitor.currentTime = 3;
  const input = document.createElement('input');
  document.body.appendChild(input);
  fireEvent.keyDown(input, { key: 'f' });
  expect(screen.getByRole('button', { name: 'Favorite Rally 1' })).toHaveAttribute('aria-pressed', 'false');
  input.remove();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Rally 1' }));
  fireEvent.keyDown(window, { key: 'F' });
  expect(screen.getByRole('button', { name: 'Favorite Rally 1' })).toHaveAttribute('aria-pressed', 'false');
  // The list star is independent of export selection.
  fireEvent.click(screen.getByRole('button', { name: 'Favorite Rally 1' }));
  expect(screen.getByRole('button', { name: 'Remove favorite Rally 1' })).toHaveAttribute('aria-pressed', 'true');
  expect(screen.getByRole('checkbox', { name: 'Rally 1' })).not.toBeChecked();
});

it('joins chronological neighbors even when flagged rallies appear first', () => {
  cleanup();
  const clips = [initialClips[0]!, {
    ...initialClips[0]!, clipId: 'rally_002', sourceRallyId: 'rally_002', rallyIndex: 2,
    defaultStart: 5, defaultEnd: 6, start: 5, end: 6,
  }, {
    ...initialClips[0]!, clipId: 'rally_003', sourceRallyId: 'rally_003', rallyIndex: 3,
    defaultStart: 7, defaultEnd: 8, start: 7, end: 8,
  }];
  const changed = vi.fn();
  render(<CustomCutPage video={video} analysis={analysis} clips={clips} translations={messages('en')}
    mediaAvailable onClipsChange={changed} onToggleAll={vi.fn()}
    flags={new Map([['rally_003', 'check']])}
    outputs={{ combined_video: true, rally_videos: false, premiere_xml: false }}
    onOutputsChange={vi.fn()} onExport={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: messages('en').flaggedFirst }));
  fireEvent.click(screen.getByRole('button', { name: 'Join rallies 1 and 2' }));
  expect(changed).toHaveBeenCalledOnce();
  expect(changed.mock.calls[0]![0]).toEqual([
    expect.objectContaining({ source: 'manual', start: 3, end: 6 }),
    expect.objectContaining({ clipId: 'rally_003', start: 7, end: 8 }),
  ]);
  expect(screen.queryByRole('button', { name: 'Join rallies 3 and 4' })).toBeNull();
});
