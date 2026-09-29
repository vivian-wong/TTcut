import { describe, expect, it } from 'vitest';
import {
  clampTimelineScrollLeft,
  clipEdgeHitArea,
  clipEdgeHitWidth,
  chooseTimelineInterval,
  formatResizeDelta,
  formatTimelineLabel,
  shouldShowClipBoundaryMarkers,
  timelineWheelDelta,
  timelineWheelScroll,
} from '../src/renderer/CustomTimeline';
import { calculateRallyScrollbar } from '../src/renderer/CustomCutPage';

describe('custom rally scrollbar', () => {
  it('uses a draggable thumb at half the native scrollbar height without a visible track', () => {
    expect(calculateRallyScrollbar(0, 400, 1600)).toMatchObject({
      visible: true, height: 50, top: 0, maximumScroll: 1200,
    });
    expect(calculateRallyScrollbar(1200, 400, 1600).top).toBe(350);
    expect(calculateRallyScrollbar(0, 400, 400).visible).toBe(false);
  });
});

describe('custom timeline ruler', () => {
  it('uses five-minute labels when fifteen minutes fit in a 1000px viewport', () => {
    expect(chooseTimelineInterval(900 / 1000)).toBe(300);
    expect([300, 600, 900].map(formatTimelineLabel)).toEqual(['5′', '10′', '15′']);
  });

  it('uses one-second labels at maximum zoom', () => {
    expect(chooseTimelineInterval(1 / 150)).toBe(1);
    expect([1, 2].map(formatTimelineLabel)).toEqual(['1″', '2″']);
    expect(formatTimelineLabel(90)).toBe('1\u203230\u2033');
  });

  it('formats constrained resize feedback as a signed duration change', () => {
    expect(formatResizeDelta(1.236)).toBe('+1.24 s');
    expect(formatResizeDelta(-0.334)).toBe('-0.33 s');
    expect(formatResizeDelta(0.004)).toBe('0.00 s');
  });

  it('keeps wheel movement continuous across pixel, line, page, and horizontal deltas', () => {
    expect(timelineWheelDelta(0, 24, 0, 800)).toBe(24);
    expect(timelineWheelDelta(-12, 80, 0, 800)).toBe(-12);
    expect(timelineWheelDelta(0, 2, 1, 800)).toBe(32);
    expect(timelineWheelDelta(0, -1, 2, 800)).toBe(-800);
  });

  it('moves only within real overflow and releases wheel events at the ends', () => {
    expect(timelineWheelScroll(0, 100, 400, 0, 37, 0)).toEqual({
      nextScroll: 37, shouldPreventDefault: true,
    });
    expect(timelineWheelScroll(37, 100, 400, -12, 80, 0)).toEqual({
      nextScroll: 25, shouldPreventDefault: true,
    });
    expect(timelineWheelScroll(0, 100, 100, 0, 20, 0)).toEqual({
      nextScroll: 0, shouldPreventDefault: false,
    });
    expect(timelineWheelScroll(300, 100, 400, 0, 20, 0)).toEqual({
      nextScroll: 300, shouldPreventDefault: false,
    });
  });

  it('clamps stale scroll state to the real zoomed content boundary', () => {
    expect(clampTimelineScrollLeft(420, 100, 400)).toBe(300);
    expect(clampTimelineScrollLeft(-20, 100, 400)).toBe(0);
    expect(clampTimelineScrollLeft(20, 100, 100)).toBe(0);
    expect(clampTimelineScrollLeft(Number.NaN, 100, 400)).toBe(0);
  });
});

describe('custom timeline clip boundaries', () => {
  it('keeps the two pointer hit areas separate even for a one-pixel clip', () => {
    expect(clipEdgeHitWidth(1)).toBe(8.5);
    expect(clipEdgeHitWidth(8)).toBe(12);
    expect(clipEdgeHitWidth(100)).toBe(12);
  });

  it('splits the gap between two close clips so neither edge covers the other', () => {
    // 4 px apart: each edge reaches 2 px into the gap and makes up the rest inside its clip
    expect(clipEdgeHitArea(100, 4)).toEqual({ outset: 2, width: 12 });
    expect(clipEdgeHitArea(100, 0)).toEqual({ outset: 0, width: 12 });
    expect(clipEdgeHitArea(100, 40)).toEqual({ outset: 8, width: 12 });
    expect(clipEdgeHitArea(6, 0)).toEqual({ outset: 0, width: 3 });
  });

  it('only shows boundary markers when the clip has enough visual room', () => {
    expect(shouldShowClipBoundaryMarkers(23.99)).toBe(false);
    expect(shouldShowClipBoundaryMarkers(24)).toBe(true);
  });
});
