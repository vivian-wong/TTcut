import { describe, expect, it } from 'vitest';
import { cameraNearSide } from '../src/domain/calibration';

const frame = { video_width: 1920, video_height: 1080 };

describe('cameraNearSide', () => {
  it('picks the half whose end sits lower in the frame', () => {
    // IMG_4833: the table's length runs top-left -> top-right, and that far end is lower
    expect(cameraNearSide({ ...frame, points: { top_left: [717, 539], top_right: [1264, 573], bottom_right: [976, 679], bottom_left: [537, 633] } })).toBe(1);
    // the same table seen from the other end
    expect(cameraNearSide({ ...frame, points: { top_left: [700, 700], top_right: [1200, 700], bottom_right: [1100, 400], bottom_left: [800, 400] } }, 'width')).toBe(0);
  });
});
