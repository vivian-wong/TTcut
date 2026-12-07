// The review screen's working state, kept per analysis so reopening a video from History picks
// up where the operator left off: <userData>/review-drafts/<analysis id>.json.

import { mkdir, readFile, rename, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { app } from 'electron';
import { z } from 'zod';
import type { ReviewDraft } from '../shared/api';

const seconds = z.number().finite().nonnegative();

export const reviewDraftSchema = z.object({
  schema_version: z.literal(1),
  analysis_id: z.string().uuid(),
  saved_at: z.string().datetime(),
  clips: z.array(z.object({
    clipId: z.string().min(1).max(80),
    source: z.enum(['detected', 'manual']),
    sourceRallyId: z.string().nullable(),
    rallyIndex: z.number().int().nonnegative(),
    bounceCount: z.number().int().nonnegative().nullable(),
    defaultStart: seconds,
    defaultEnd: seconds,
    start: seconds,
    end: seconds,
    selected: z.boolean(),
    favorite: z.boolean().optional(),
  }).strict()).max(5000),
  reasons: z.array(z.tuple([z.string().min(1).max(80), z.enum(['handed_back', 'let', 'other'])])).max(5000),
  match_score: z.object({
    names: z.tuple([z.string().max(64), z.string().max(64)]),
    text: z.string().max(200),
    firstServer: z.enum(['a', 'b', 'near', 'far']).optional(),
    outcomes: z.record(z.string().min(1).max(80), z.enum(['a', 'b', 'extra', 'aa', 'ab', 'ba', 'bb'])).optional(),
  }).strict(),
}).strict();

const ID = /^[0-9a-f-]{36}$/i;

function draftPath(analysisId: string): string {
  if (!ID.test(analysisId)) throw new Error('INVALID_REQUEST');
  return path.join(app.getPath('userData'), 'review-drafts', `${analysisId}.json`);
}

export async function saveReviewDraft(draft: ReviewDraft): Promise<void> {
  const target = draftPath(draft.analysis_id);
  await mkdir(path.dirname(target), { recursive: true });
  const partial = `${target}.partial`;
  await writeFile(partial, JSON.stringify(draft), 'utf8');
  await rename(partial, target);
}

/** The saved draft, or null when there is none or it cannot be read back. */
export async function loadReviewDraft(analysisId: string): Promise<ReviewDraft | null> {
  try {
    const parsed = reviewDraftSchema.safeParse(JSON.parse(await readFile(draftPath(analysisId), 'utf8')));
    return parsed.success && parsed.data.analysis_id === analysisId ? parsed.data as ReviewDraft : null;
  } catch {
    return null;
  }
}

export async function deleteReviewDraft(analysisId: string): Promise<void> {
  if (!ID.test(analysisId)) return;
  await rm(draftPath(analysisId), { force: true });
}

export async function clearReviewDrafts(): Promise<void> {
  await rm(path.join(app.getPath('userData'), 'review-drafts'), { recursive: true, force: true });
}
