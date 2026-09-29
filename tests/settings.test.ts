import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({ userData: '' }));

vi.mock('electron', () => ({
  app: { getPath: () => state.userData },
}));

import { SETTINGS_VERSION } from '../src/shared/contracts';
import { loadSettings, saveSettings } from '../src/main/settings';

describe('settings migration', () => {
  beforeEach(async () => {
    state.userData = await mkdtemp(path.join(tmpdir(), 'ttcut-settings-'));
  });

  afterEach(async () => {
    await rm(state.userData, { recursive: true, force: true });
  });

  it('defaults old settings to automatic calibration and drops the legacy export strategy', async () => {
    await writeFile(path.join(state.userData, 'settings.json'), JSON.stringify({
      language: 'en', export_strategy: 'compatible', pre_roll_seconds: 5, post_roll_seconds: 0.5,
    }), 'utf8');
    await expect(loadSettings()).resolves.toEqual({
      language: 'en', calibration_method: 'automatic',
      // rolls written before version 2 compensated for a worker that under-padded; the
      // worker now pads itself, so they are reset once
      pre_roll_seconds: 0, post_roll_seconds: 0,
      analysis_mode: 'full', settings_version: SETTINGS_VERSION,
    });
  });

  it('defaults missing timing values to no extra padding', async () => {
    await writeFile(path.join(state.userData, 'settings.json'), JSON.stringify({
      language: 'zh-CN', calibration_method: 'automatic',
    }), 'utf8');
    await expect(loadSettings()).resolves.toMatchObject({
      pre_roll_seconds: 0,
      post_roll_seconds: 0,
    });
  });

  it('keeps rolls that were chosen after the migration', async () => {
    // The reset is one-time. Once the file carries the current version, a deliberate
    // choice of padding has to survive.
    await writeFile(path.join(state.userData, 'settings.json'), JSON.stringify({
      language: 'zh-CN', calibration_method: 'automatic',
      pre_roll_seconds: 2.5, post_roll_seconds: 1,
      analysis_mode: 'full', settings_version: SETTINGS_VERSION,
    }), 'utf8');
    await expect(loadSettings()).resolves.toMatchObject({
      pre_roll_seconds: 2.5, post_roll_seconds: 1,
    });
  });

  it('saves settings without an export strategy atomically', async () => {
    const settings = {
      language: 'zh-CN' as const, calibration_method: 'automatic' as const,
      pre_roll_seconds: 2.5 as const, post_roll_seconds: 2 as const,
      analysis_mode: 'full' as const, settings_version: SETTINGS_VERSION,
    };
    await expect(saveSettings(settings)).resolves.toEqual(settings);
    expect(JSON.parse(await readFile(path.join(state.userData, 'settings.json'), 'utf8'))).toEqual(settings);
  });

  it('drops persisted model selection while preserving the remaining settings', async () => {
    await writeFile(path.join(state.userData, 'settings.json'), JSON.stringify({
      language: 'zh-CN', calibration_method: 'automatic', ball_model_profile: 'blurball_v1',
      pre_roll_seconds: 2.5, post_roll_seconds: 2,
    }), 'utf8');
    await expect(loadSettings()).resolves.toEqual({
      language: 'zh-CN', calibration_method: 'automatic', pre_roll_seconds: 0, post_roll_seconds: 0,
      analysis_mode: 'full', settings_version: SETTINGS_VERSION,
    });
    expect(JSON.parse(await readFile(path.join(state.userData, 'settings.json'), 'utf8'))).not.toHaveProperty('ball_model_profile');
  });

  it('always analyses with the full pass, even if two-stage was saved', async () => {
    await writeFile(path.join(state.userData, 'settings.json'), JSON.stringify({
      language: 'zh-CN', calibration_method: 'automatic', pre_roll_seconds: 2.5, post_roll_seconds: 2,
      analysis_mode: 'two_stage', blurball_confidence_threshold: 0.4,
    }), 'utf8');
    await expect(loadSettings()).resolves.toMatchObject({ analysis_mode: 'full' });
    const settings = await loadSettings();
    await saveSettings(settings);
    const persisted = JSON.parse(await readFile(path.join(state.userData, 'settings.json'), 'utf8')) as Record<string, unknown>;
    expect(persisted.analysis_mode).toBe('full');
    expect(persisted).not.toHaveProperty('blurball_confidence_threshold');
  });
});
