import type { Calibration } from '../shared/contracts';

export type CalibrationIssue = 'out_of_bounds' | 'overlap' | 'not_convex' | 'area_too_small' | 'wrong_order';

export function validateCalibration(calibration: Calibration): CalibrationIssue | null {
  const { video_width: width, video_height: height } = calibration;
  const points = [
    calibration.points.top_left,
    calibration.points.top_right,
    calibration.points.bottom_right,
    calibration.points.bottom_left,
  ];
  if (points.some(([x, y]) => !Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0 || x >= width || y >= height)) {
    return 'out_of_bounds';
  }

  const minimumDistance = Math.max(3, Math.hypot(width, height) * 0.005);
  for (let first = 0; first < points.length; first += 1) {
    for (let second = first + 1; second < points.length; second += 1) {
      const a = points[first]!;
      const b = points[second]!;
      if (Math.hypot(a[0] - b[0], a[1] - b[1]) < minimumDistance) return 'overlap';
    }
  }

  const crosses = points.map((current, index) => {
    const next = points[(index + 1) % points.length]!;
    const after = points[(index + 2) % points.length]!;
    return (next[0] - current[0]) * (after[1] - next[1]) - (next[1] - current[1]) * (after[0] - next[0]);
  });
  if (crosses.some((value) => Math.abs(value) < 1e-6)
    || !(crosses.every((value) => value > 0) || crosses.every((value) => value < 0))) {
    return 'not_convex';
  }

  const twiceArea = Math.abs(points.reduce((sum, point, index) => {
    const next = points[(index + 1) % points.length]!;
    return sum + point[0] * next[1] - next[0] * point[1];
  }, 0));
  if (twiceArea / 2 < width * height * 0.001) return 'area_too_small';

  const [topLeft, topRight, bottomRight, bottomLeft] = points;
  const topY = (topLeft![1] + topRight![1]) / 2;
  const bottomY = (bottomLeft![1] + bottomRight![1]) / 2;
  const leftX = (topLeft![0] + bottomLeft![0]) / 2;
  const rightX = (topRight![0] + bottomRight![0]) / 2;
  if (topY >= bottomY || leftX >= rightX) return 'wrong_order';
  return null;
}

const TABLE_LENGTH_CM = 274;
const TABLE_WIDTH_CM = 152.5;

/** Homography taking table centimetres to image pixels, from the four calibrated corners. */
function tableToImage(calibration: Calibration): (x: number, y: number) => [number, number] {
  const table: [number, number][] = [[0, 0], [TABLE_LENGTH_CM, 0], [TABLE_LENGTH_CM, TABLE_WIDTH_CM], [0, TABLE_WIDTH_CM]];
  const image = [calibration.points.top_left, calibration.points.top_right, calibration.points.bottom_right, calibration.points.bottom_left];
  // solve the 8 unknowns of H (h33 = 1) from 4 point pairs
  const a: number[][] = [];
  const b: number[] = [];
  table.forEach(([x, y], i) => {
    const [u, v] = image[i]!;
    a.push([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.push(u);
    a.push([0, 0, 0, x, y, 1, -v * x, -v * y]); b.push(v);
  });
  const h = solve(a, b);
  return (x, y) => {
    const w = h[6]! * x + h[7]! * y + 1;
    return [(h[0]! * x + h[1]! * y + h[2]!) / w, (h[3]! * x + h[4]! * y + h[5]!) / w];
  };
}

function solve(matrix: number[][], vector: number[]): number[] {
  const n = vector.length;
  const m = matrix.map((row, i) => [...row, vector[i]!]);
  for (let col = 0; col < n; col += 1) {
    let pivot = col;
    for (let row = col + 1; row < n; row += 1) if (Math.abs(m[row]![col]!) > Math.abs(m[pivot]![col]!)) pivot = row;
    [m[col], m[pivot]] = [m[pivot]!, m[col]!];
    for (let row = 0; row < n; row += 1) {
      if (row === col) continue;
      const factor = m[row]![col]! / m[col]![col]!;
      for (let k = col; k <= n; k += 1) m[row]![k]! -= factor * m[col]![k]!;
    }
  }
  return m.map((row, i) => row[n]! / row[i]!);
}

/**
 * Which half of the table is nearer the camera: 0 or 1, in the analysis's own side numbering
 * (1 is the half past the net in table coordinates). The nearer end sits lower in the frame.
 */
export function cameraNearSide(calibration: Calibration, netAxis: 'length' | 'width' = 'length'): 0 | 1 {
  const project = tableToImage(calibration);
  const [end0, end1] = netAxis === 'length'
    ? [project(0, TABLE_WIDTH_CM / 2), project(TABLE_LENGTH_CM, TABLE_WIDTH_CM / 2)]
    : [project(TABLE_LENGTH_CM / 2, 0), project(TABLE_LENGTH_CM / 2, TABLE_WIDTH_CM)];
  return end1[1] > end0[1] ? 1 : 0;
}
