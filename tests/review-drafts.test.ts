import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';

let root = '';
vi.mock('electron', () => ({ app: { getPath: () => root } }));
const drafts = await import('../src/main/review-drafts');

const id = '22222222-2222-4222-8222-222222222222';
const draft = {
  schema_version: 1 as const, analysis_id: id, saved_at: '2026-09-29T00:00:00.000Z',
  clips: [{ clipId: 'rally_001', source: 'detected' as const, sourceRallyId: 'rally_001', rallyIndex: 1, bounceCount: 4, defaultStart: 1, defaultEnd: 5, start: 1.5, end: 5, selected: false }],
  reasons: [['rally_001', 'handed_back']] as [string, 'handed_back'][],
  match_score: { names: ['A', 'B'] as [string, string], text: '5, 5', firstServer: 'b' as const },
};

beforeAll(async () => { root = await mkdtemp(path.join(tmpdir(), 'ttcut-drafts-')); });
afterAll(async () => { await rm(root, { recursive: true, force: true }); });

describe('review drafts', () => {
  it('restores winner corrections by stable clip id and rejects invalid outcomes', async () => {
    const edited = { ...draft, match_score: { ...draft.match_score, outcomes: { rally_001: 'ba' as const } } };
    await drafts.saveReviewDraft(drafts.reviewDraftSchema.parse(edited) as never);
    expect(await drafts.loadReviewDraft(id)).toEqual(edited);
    expect(drafts.reviewDraftSchema.safeParse({ ...draft,
      match_score: { ...draft.match_score, outcomes: { rally_001: 'unknown' } },
    }).success).toBe(false);
  });
  it('round-trips, and is gone once deleted', async () => {
    await drafts.saveReviewDraft(drafts.reviewDraftSchema.parse(draft) as never);
    expect(await drafts.loadReviewDraft(id)).toEqual(draft);
    await drafts.deleteReviewDraft(id);
    expect(await drafts.loadReviewDraft(id)).toBeNull();
  });

  it('refuses ids that are not analysis ids', async () => {
    await expect(drafts.saveReviewDraft({ ...draft, analysis_id: '../../evil' } as never)).rejects.toThrow('INVALID_REQUEST');
    expect(await drafts.loadReviewDraft('../x')).toBeNull();
  });
});

it('saves favorites and restores them from review history', async () => {
  const favoriteDraft = { ...draft, clips: draft.clips.map((clip) => ({ ...clip, favorite: true })) };
  await drafts.saveReviewDraft(drafts.reviewDraftSchema.parse(favoriteDraft) as never);
  expect(await drafts.loadReviewDraft(id)).toEqual(favoriteDraft);
});
