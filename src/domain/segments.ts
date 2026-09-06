import type { AnalysisResultV1, CutGroup, CutSelectionV1, Rally } from '../shared/contracts';

const EPSILON = 1e-9;
// The worker's rally boundaries already carry the lead-in/lead-out convention they were
// fitted to (see rally_params.py), so the export adds no tail of its own. Adding one here
// again double-padded every clip and inflated the gaps between them.
export const FINAL_RALLY_TAIL_SECONDS = 0;

export class SelectionError extends Error {
  constructor(public readonly code: 'NO_RALLIES' | 'NO_HIGHLIGHTS' | 'NO_CUSTOM_SELECTION') {
    super(code);
  }
}

export function selectRallies(result: AnalysisResultV1, selection: CutSelectionV1): Rally[] {
  const unique = new Map(result.rallies.map((rally) => [rally.id, rally]));
  const rallies = [...unique.values()].sort(
    (a, b) => a.start_time_seconds - b.start_time_seconds || a.index - b.index,
  );

  if (selection.mode === 'all') {
    if (rallies.length === 0) throw new SelectionError('NO_RALLIES');
    return rallies;
  }

  if (selection.mode === 'highlight') {
    const filtered = rallies.filter((rally) => rally.bounce_count > selection.highlight_threshold);
    if (filtered.length === 0) throw new SelectionError('NO_HIGHLIGHTS');
    return filtered;
  }

  throw new SelectionError('NO_CUSTOM_SELECTION');
}

export function buildCutGroups(
  rallies: readonly Rally[],
  preRollSeconds: number,
  postRollSeconds: number,
  videoDuration: number,
): CutGroup[] {
  if (!Number.isFinite(videoDuration) || videoDuration <= 0) return [];
  if (!Number.isFinite(preRollSeconds) || preRollSeconds < 0) return [];
  if (!Number.isFinite(postRollSeconds) || postRollSeconds < 0) return [];

  const seen = new Set<string>();
  const ordered = rallies
    .filter((rally) => {
      if (seen.has(rally.id)) return false;
      seen.add(rally.id);
      return Number.isFinite(rally.start_time_seconds)
        && Number.isFinite(rally.end_time_seconds)
        && rally.start_time_seconds >= 0
        && rally.end_time_seconds > rally.start_time_seconds;
    })
    .sort((a, b) => a.start_time_seconds - b.start_time_seconds || a.index - b.index);

  // One cut group per rally. Grouping nearby rallies used to merge genuinely separate
  // points into a single clip -- on a real match that collapsed 116 rallies into 58 clips.
  const raw: Array<Omit<CutGroup, 'start' | 'end'>> = ordered.map((rally) => ({
    rallyIds: [rally.id],
    rawStart: rally.start_time_seconds,
    rawEnd: rally.end_time_seconds,
  }));

  const expanded: CutGroup[] = [];
  for (const group of raw) {
    let start = Math.max(0, group.rawStart - preRollSeconds);
    const end = Math.min(videoDuration, group.rawEnd + FINAL_RALLY_TAIL_SECONDS + postRollSeconds);
    if (end <= start) continue;
    const previous = expanded.at(-1);
    if (previous && start < previous.end - EPSILON) {
      // Padding made two clips overlap. Split rather than merge -- merging is what this
      // function no longer does. The boundary goes at the midpoint of the gap the rallies
      // actually left, so it does not move when pre- and post-roll are set differently.
      // (./custom-clips splits the overlap itself instead; the two agree whenever the rolls
      // are symmetric, and it has extra minimum-duration constraints this does not.)
      const midpoint = (previous.rawEnd + group.rawStart) / 2;
      const boundary = Math.max(previous.rawEnd, Math.min(group.rawStart, midpoint));
      previous.end = Math.min(previous.end, boundary);
      start = Math.max(start, boundary);
    }
    if (end <= start) continue;
    expanded.push({ ...group, start, end });
  }
  return expanded;
}

export function createCutGroups(result: AnalysisResultV1, selection: CutSelectionV1): CutGroup[] {
  if (selection.mode === 'custom') throw new SelectionError('NO_CUSTOM_SELECTION');
  const rallies = selectRallies(result, selection);
  return buildCutGroups(
    rallies,
    selection.pre_roll_seconds,
    selection.post_roll_seconds,
    result.video.duration_seconds,
  );
}

