// What the operator decided during review, kept as training data for a future junk filter.
//
// Every detected clip ends up in one of three states: kept (a rally), unchecked or deleted
// (junk, with the operator's reason), and every clip they added by hand is a rally the
// detector missed. The evidence the analysis had for each clip is stored alongside, so a
// model can be trained on exactly what the app saw.

import type { CustomRallyClip } from './custom-clips';
import type { AnalysisResultV1 } from '../shared/contracts';

export type RemovalReason = 'handed_back' | 'let' | 'other';
export const REMOVAL_REASONS: readonly RemovalReason[] = ['handed_back', 'let', 'other'];
export const DEFAULT_REMOVAL_REASON: RemovalReason = 'handed_back';

export type ReviewLabel = {
  clip_id: string;
  source: 'detected' | 'manual';
  rally_id: string | null;
  label: 'rally' | 'junk' | 'missed';
  reason: RemovalReason | null;
  start_seconds: number;
  end_seconds: number;
  detected_start_seconds: number | null;
  detected_end_seconds: number | null;
  flag: 'not-point' | 'check' | null;
  confidence: number | null;
  serve_side: 0 | 1 | null;
  last_bounce_side: 0 | 1 | null;
  bounce_count: number | null;
};

export type ReviewLabelsRecord = {
  schema_version: 1;
  saved_at: string;
  analysis_id: string;
  video: {
    path: string;
    name: string;
    duration_seconds: number;
    fps: number;
    width: number;
    height: number;
  };
  match_score: { names: [string, string]; text: string; first_server?: 'a' | 'b' | 'near' | 'far' | undefined } | null;
  clips: ReviewLabel[];
};

export function buildReviewLabels(input: {
  analysisId: string;
  analysis: AnalysisResultV1;
  videoName: string;
  clips: readonly CustomRallyClip[];
  reasons: ReadonlyMap<string, RemovalReason>;
  flags: ReadonlyMap<string, 'not-point' | 'check'>;
  matchScore: { names: [string, string]; text: string; firstServer?: 'a' | 'b' | 'near' | 'far' };
  savedAt?: Date;
}): ReviewLabelsRecord {
  const { analysis, clips, reasons, flags } = input;
  const rallies = new Map(analysis.rallies.map((rally) => [rally.id, rally]));
  const inDraft = new Set(clips.map((clip) => clip.sourceRallyId).filter((id): id is string => id !== null));
  const evidence = (rallyId: string | null) => {
    const rally = rallyId ? rallies.get(rallyId) : undefined;
    return {
      confidence: rally?.confidence ?? null,
      serve_side: rally?.serve_side ?? null,
      last_bounce_side: rally?.last_bounce_side ?? null,
      bounce_count: rally?.bounce_count ?? null,
    };
  };

  const labels: ReviewLabel[] = [];
  for (const clip of clips) {
    if (clip.source === 'manual') {
      // an added clip the operator then unchecked is neither a rally nor detector junk
      if (!clip.selected) continue;
      labels.push({
        clip_id: clip.clipId, source: 'manual', rally_id: null, label: 'missed', reason: null,
        start_seconds: clip.start, end_seconds: clip.end,
        detected_start_seconds: null, detected_end_seconds: null,
        flag: null, ...evidence(null),
      });
      continue;
    }
    labels.push({
      clip_id: clip.clipId, source: 'detected', rally_id: clip.sourceRallyId,
      label: clip.selected ? 'rally' : 'junk',
      reason: clip.selected ? null : reasons.get(clip.clipId) ?? DEFAULT_REMOVAL_REASON,
      start_seconds: clip.start, end_seconds: clip.end,
      // the analysis's own times, before any pre/post-roll padding
      detected_start_seconds: rallies.get(clip.sourceRallyId ?? '')?.start_time_seconds ?? clip.defaultStart,
      detected_end_seconds: rallies.get(clip.sourceRallyId ?? '')?.end_time_seconds ?? clip.defaultEnd,
      flag: flags.get(clip.clipId) ?? null, ...evidence(clip.sourceRallyId),
    });
  }
  // clips removed with the delete tool are gone from the draft but are junk all the same
  for (const rally of analysis.rallies) {
    if (inDraft.has(rally.id)) continue;
    labels.push({
      clip_id: rally.id, source: 'detected', rally_id: rally.id, label: 'junk',
      reason: reasons.get(rally.id) ?? DEFAULT_REMOVAL_REASON,
      start_seconds: rally.start_time_seconds, end_seconds: rally.end_time_seconds,
      detected_start_seconds: rally.start_time_seconds, detected_end_seconds: rally.end_time_seconds,
      flag: null, ...evidence(rally.id),
    });
  }
  labels.sort((a, b) => a.start_seconds - b.start_seconds);

  return {
    schema_version: 1,
    saved_at: (input.savedAt ?? new Date()).toISOString(),
    analysis_id: input.analysisId,
    video: {
      path: analysis.video.path,
      name: input.videoName,
      duration_seconds: analysis.video.duration_seconds,
      fps: analysis.video.fps,
      width: analysis.video.width,
      height: analysis.video.height,
    },
    match_score: input.matchScore.text.trim() || input.matchScore.names.some(Boolean)
      ? {
        names: input.matchScore.names,
        text: input.matchScore.text,
        ...(input.matchScore.firstServer ? { first_server: input.matchScore.firstServer } : {}),
      }
      : null,
    clips: labels,
  };
}
