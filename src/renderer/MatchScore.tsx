import { useEffect, useMemo, useRef, useState } from 'react';
import type { CustomRallyClip } from '../domain/custom-clips';
import { decodeMatch, formatMatchScore, LOW_CONFIDENCE, parseMatchScore, type ClipEvidence, type ClipReading, type GameScore, type MatchReading, type RallyOutcome } from '../domain/match-score';
import { boardAt, type ScoreBoard, type ScoreSpan } from '../domain/score-timeline';
import type { Rally } from '../shared/contracts';
import { interpolate, type Messages } from './i18n';
import { drawScoreboard, renderScoreFrames } from './scoreboard';

export type MatchScoreInput = {
  names: [string, string];
  text: string;
  /** who served the first point, if the operator knows: by name, or by where they stood */
  firstServer?: FirstServerChoice;
  outcomes?: Record<string, RallyOutcome>;
};
export type ClipFlag = 'not-point' | 'check';
export type FirstServerChoice = 'a' | 'b' | 'near' | 'far';
const FIRST_SERVER_CHOICES: readonly FirstServerChoice[] = ['a', 'b', 'near', 'far'];

export const EMPTY_MATCH_SCORE: MatchScoreInput = { names: ['', ''], text: '' };

/** Freeze the existing cut decisions as non-points when starting a scoreboard. */
export function scoreFromSelection(value: MatchScoreInput, clips: readonly CustomRallyClip[]): MatchScoreInput {
  const outcomes = { ...value.outcomes };
  for (const clip of clips) if (!clip.selected) outcomes[clip.clipId] = 'extra';
  return { ...value, outcomes };
}

export function MatchScoreFields({ value, onChange, translations: t }: {
  value: MatchScoreInput;
  onChange: (value: MatchScoreInput) => void;
  translations: Messages;
}) {
  const games = value.text.trim() ? parseMatchScore(value.text) : null;
  const points = games?.reduce((sum, [a, b]) => sum + a + b, 0) ?? 0;
  return (
    <section className="card match-score-fields" aria-label={t.matchScoreTitle}>
      <div><h2>{t.matchScoreTitle}</h2><p>{t.matchScoreHint}</p></div>
      <div className="match-score-inputs">
        <input aria-label={t.playerA} placeholder={t.playerA} value={value.names[0]} maxLength={24} onChange={(event) => onChange({ ...value, names: [event.currentTarget.value, value.names[1]] })} />
        <input aria-label={t.playerB} placeholder={t.playerB} value={value.names[1]} maxLength={24} onChange={(event) => onChange({ ...value, names: [value.names[0], event.currentTarget.value] })} />
        <input className="match-score-games" aria-label={t.matchScoreTitle} placeholder={t.matchScorePlaceholder} value={value.text} onChange={(event) => onChange({ ...value, text: event.currentTarget.value })} />
        <label className="match-score-server">
          <span>{t.firstServer}</span>
          <select aria-label={t.firstServer} value={value.firstServer ?? ''} onChange={(event) => {
            const choice = event.currentTarget.value as FirstServerChoice;
            const { firstServer: _previous, ...rest } = value;
            onChange(FIRST_SERVER_CHOICES.includes(choice) ? { ...rest, firstServer: choice } : rest);
          }}>
            <option value="">{t.firstServerUnknown}</option>
            <option value="a">{value.names[0] || t.playerA}</option>
            <option value="b">{value.names[1] || t.playerB}</option>
            <option value="near">{t.firstServerNear}</option>
            <option value="far">{t.firstServerFar}</option>
          </select>
        </label>
      </div>
      {value.text.trim() && (games
        ? <p className="match-score-status">{interpolate(t.matchScoreSummary, { games: games.length, points, scores: formatMatchScore(games) })}</p>
        : <p className="match-score-status inline-error" role="alert">{t.matchScoreInvalid}</p>)}
    </section>
  );
}

export function clipEvidence(clip: CustomRallyClip, rallies: ReadonlyMap<string, Rally>): ClipEvidence {
  const rally = clip.sourceRallyId ? rallies.get(clip.sourceRallyId) : undefined;
  return {
    durationSeconds: clip.end - clip.start,
    ...(rally?.serve_side !== undefined ? { serveSide: rally.serve_side } : {}),
    ...(rally?.last_bounce_side !== undefined ? { lastBounceSide: rally.last_bounce_side } : {}),
    ...(rally?.confidence !== undefined ? { confidence: rally.confidence } : {}),
  };
}

export function decodeClips(
  clips: readonly CustomRallyClip[],
  rallies: ReadonlyMap<string, Rally>,
  games: readonly GameScore[] | null,
  firstServer?: FirstServerChoice,
  nearSide?: 0 | 1,
  outcomes?: Readonly<Record<string, RallyOutcome>>,
): MatchReading | null {
  if (!games || !clips.length) return null;
  const hint = firstServer === 'a' || firstServer === 'b'
    ? { firstServerIsA: firstServer === 'a' }
    : (firstServer === 'near' || firstServer === 'far') && nearSide !== undefined
      ? { firstServerSide: (firstServer === 'near' ? nearSide : 1 - nearSide) as 0 | 1 }
      : {};
  return decodeMatch(clips.map((clip) => ({ ...clipEvidence(clip, rallies),
    ...(outcomes?.[clip.clipId] ? { outcome: outcomes[clip.clipId]! } : {}),
  })), games, hint);
}

export function RallyScoreEditor({ clip, reading, value, onChange, translations: t }: {
  clip: CustomRallyClip;
  reading: ClipReading | undefined;
  value: MatchScoreInput;
  onChange: (value: MatchScoreInput) => void;
  translations: Messages;
}) {
  const names = [value.names[0] || t.playerA, value.names[1] || t.playerB];
  const confirmed = value.outcomes?.[clip.clipId];
  const outcomeName = (outcome: RallyOutcome) => outcome === 'extra' ? t.flagNotPoint
    : outcome.split('').map((winner) => names[winner === 'a' ? 0 : 1]).join(' → ');
  const proposed = reading?.kind === 'extra' ? 'extra' : reading?.outcome;
  return <div className="rally-score-editor" onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
    <div className="rally-score-tally">
      <span>{reading && reading.kind !== 'extra'
        ? `${t.scoreGame} ${reading.game + 1} · ${reading.scoreBefore.join('–')} → ${reading.scoreAfter.join('–')}`
        : reading ? t.flagNotPoint : t.scorePending}</span>
      <small>{confirmed ? t.scoreConfirmed : t.scoreDraft}</small>
    </div>
    <label><span>{t.rallyWinner}</span>
      <select aria-label={`${t.rallyWinner} ${t.rally} ${clip.rallyIndex}`} value={confirmed ?? ''} onChange={(event) => {
        const outcomes = { ...value.outcomes };
        const outcome = event.currentTarget.value as RallyOutcome | '';
        if (outcome) outcomes[clip.clipId] = outcome;
        else delete outcomes[clip.clipId];
        onChange({ ...value, outcomes });
      }}>
        <option value="">{t.scoreAutomatic}{proposed ? `: ${outcomeName(proposed)}` : ''}</option>
        <option value="a">{names[0]}</option><option value="b">{names[1]}</option>
        <option value="extra">{t.flagNotPoint}</option>
        <optgroup label={t.scoreTwoPoints}>{(['aa', 'ab', 'ba', 'bb'] as const).map((outcome) =>
          <option key={outcome} value={outcome}>{outcomeName(outcome)}</option>)}</optgroup>
      </select>
    </label>
  </div>;
}

/** Reuse the export drawing in the source-video review monitor. */
export function ReviewScoreOverlay({ board, names, width, height }: {
  board: ScoreBoard | null;
  names: readonly [string, string]; width: number; height: number;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const context = canvas.current?.getContext('2d');
    if (!context) return;
    context.clearRect(0, 0, width, height);
    if (board) drawScoreboard(context, width, height, board, names);
  }, [board, names, width, height]);
  return <canvas ref={canvas} width={width} height={height} className="score-preview-overlay" aria-hidden="true" />;
}

/** Review flags: what the score says is not a point, else what the analysis is unsure of. */
export function reviewFlags(
  clips: readonly CustomRallyClip[],
  rallies: ReadonlyMap<string, Rally>,
  reading: MatchReading | null,
): Map<string, ClipFlag> {
  const flags = new Map<string, ClipFlag>();
  clips.forEach((clip, index) => {
    if (reading?.clips[index]?.kind === 'extra') {
      flags.set(clip.clipId, 'not-point');
      return;
    }
    const confidence = clip.sourceRallyId ? rallies.get(clip.sourceRallyId)?.confidence : undefined;
    if (reading?.clips[index]?.kind === 'double' || (confidence !== undefined && confidence < LOW_CONFIDENCE)) flags.set(clip.clipId, 'check');
  });
  return flags;
}

export function ScorePreview({ mediaUrl, spans, names, translations: t, onSave }: {
  mediaUrl: string;
  spans: readonly ScoreSpan[] | null;
  names: readonly [string, string];
  translations: Messages;
  onSave: (frames: ReturnType<typeof renderScoreFrames>, blank: string) => Promise<void>;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const available = Boolean(spans?.length);
  // on by default whenever there is a tally, until the viewer says otherwise
  const [showChoice, setShowChoice] = useState<boolean | null>(null);
  const showScore = available && (showChoice ?? true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || !spans || !showScore) return undefined;
    let frame = 0;
    const paint = () => {
      const context = canvas.getContext('2d');
      const width = video.videoWidth || 1280;
      const height = video.videoHeight || 720;
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      const board = boardAt(spans, video.currentTime);
      if (context) {
        if (board) drawScoreboard(context, width, height, board, names);
        else context.clearRect(0, 0, width, height);
      }
      frame = window.requestAnimationFrame(paint);
    };
    paint();
    return () => window.cancelAnimationFrame(frame);
  }, [spans, names, showScore]);

  const save = async () => {
    const video = videoRef.current;
    if (!spans || !video) return;
    setSaving(true);
    try {
      const width = video.videoWidth || 1280;
      const height = video.videoHeight || 720;
      const blankCanvas = document.createElement('canvas');
      blankCanvas.width = width;
      blankCanvas.height = height;
      const blank = blankCanvas.toDataURL('image/png').replace(/^data:image\/png;base64,/, '');
      await onSave(renderScoreFrames(spans, names, width, height), blank);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="score-preview">
      <div className="score-preview-stage">
        <video ref={videoRef} className="output-preview" src={mediaUrl} controls preload="metadata" />
        {available && showScore && <canvas ref={canvasRef} className="score-preview-overlay" aria-hidden="true" />}
      </div>
      {available && (
        <div className="score-preview-controls">
          <label className="export-checkbox">
            <input type="checkbox" checked={showScore} onChange={(event) => setShowChoice(event.currentTarget.checked)} />
            <span className="export-checkbox-control" aria-hidden="true"><span className="export-checkbox-gloss" /></span>
            <span className="export-checkbox-text">{t.showScore}</span>
          </label>
          {showScore && <button className="secondary" type="button" disabled={saving} onClick={() => void save()}>{saving ? t.savingWithScore : t.saveWithScore}</button>}
        </div>
      )}
    </div>
  );
}

export function useRallyIndex(rallies: readonly Rally[] | undefined): Map<string, Rally> {
  return useMemo(() => new Map((rallies ?? []).map((rally) => [rally.id, rally])), [rallies]);
}
