// Review decisions saved as training data: <userData>/review-labels/<analysis id>.json.
// The latest review of an analysis replaces the previous one.

import { mkdir, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { app, shell } from 'electron';
import { z } from 'zod';
import type { ReviewLabelsRecord } from '../domain/review-labels';

const side = z.union([z.literal(0), z.literal(1)]).nullable();
const seconds = z.number().finite().nonnegative();

export const reviewLabelsSchema = z.object({
  schema_version: z.literal(1),
  saved_at: z.string().datetime(),
  analysis_id: z.string().uuid(),
  video: z.object({
    path: z.string().min(1),
    name: z.string().min(1),
    duration_seconds: z.number().finite().positive(),
    fps: z.number().finite().positive(),
    width: z.number().int().positive(),
    height: z.number().int().positive(),
  }).strict(),
  match_score: z.object({
    names: z.tuple([z.string().max(64), z.string().max(64)]),
    text: z.string().max(200),
    first_server: z.enum(['a', 'b', 'near', 'far']).optional(),
  }).strict().nullable(),
  clips: z.array(z.object({
    clip_id: z.string().min(1).max(80),
    source: z.enum(['detected', 'manual']),
    rally_id: z.string().nullable(),
    label: z.enum(['rally', 'junk', 'missed']),
    reason: z.enum(['handed_back', 'let', 'other']).nullable(),
    start_seconds: seconds,
    end_seconds: seconds,
    detected_start_seconds: seconds.nullable(),
    detected_end_seconds: seconds.nullable(),
    flag: z.enum(['not-point', 'check']).nullable(),
    confidence: z.number().finite().min(0).max(1).nullable(),
    serve_side: side,
    last_bounce_side: side,
    bounce_count: z.number().int().nonnegative().nullable(),
  }).strict()).max(5000),
}).strict();

export function reviewLabelsDirectory(): string {
  return path.join(app.getPath('userData'), 'review-labels');
}

export async function saveReviewLabels(record: ReviewLabelsRecord): Promise<string> {
  const directory = reviewLabelsDirectory();
  await mkdir(directory, { recursive: true });
  const target = path.join(directory, `${record.analysis_id}.json`);
  const partial = `${target}.partial`;
  await writeFile(partial, `${JSON.stringify(record, null, 2)}\n`, 'utf8');
  await rename(partial, target);
  return target;
}

export async function openReviewLabelsDirectory(): Promise<void> {
  const directory = reviewLabelsDirectory();
  await mkdir(directory, { recursive: true });
  await shell.openPath(directory);
}
