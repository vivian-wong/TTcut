import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { app } from 'electron';
import {
  POST_ROLL_VALUES,
  PRE_ROLL_VALUES,
  SETTINGS_VERSION,
  appSettingsSchema,
  type AppSettings,
} from '../shared/contracts';

const defaults: AppSettings = {
  language: 'en',
  calibration_method: 'automatic',
  pre_roll_seconds: 0,
  post_roll_seconds: 0,
  analysis_mode: 'full',
  settings_version: SETTINGS_VERSION,
};

function settingsPath(): string {
  return path.join(app.getPath('userData'), 'settings.json');
}

async function writeSettings(settings: AppSettings): Promise<void> {
  const target = settingsPath();
  const temp = `${target}.${process.pid}.tmp`;
  await mkdir(path.dirname(target), { recursive: true });
  await writeFile(temp, `${JSON.stringify(settings, null, 2)}\n`, 'utf8');
  await rename(temp, target);
}

export async function loadSettings(): Promise<AppSettings> {
  try {
    const raw = JSON.parse(await readFile(settingsPath(), 'utf8')) as Record<string, unknown>;
    const stale = Number(raw.settings_version ?? 0) < SETTINGS_VERSION;
    const settings = appSettingsSchema.parse({
      language: raw.language === 'en' || raw.language === 'zh-CN' ? raw.language : defaults.language,
      calibration_method: raw.calibration_method === 'automatic' || raw.calibration_method === 'manual'
        ? raw.calibration_method
        : defaults.calibration_method,
      // Settings written before version 2 carry rolls that compensated for a worker which
      // no longer under-pads, so they are reset once rather than carried forward.
      pre_roll_seconds: stale || !PRE_ROLL_VALUES.includes(Number(raw.pre_roll_seconds) as never)
        ? defaults.pre_roll_seconds
        : raw.pre_roll_seconds,
      post_roll_seconds: stale || !POST_ROLL_VALUES.includes(Number(raw.post_roll_seconds) as never)
        ? defaults.post_roll_seconds
        : raw.post_roll_seconds,
      // Always the full pass. Two-stage skipped player pose and missed 12 of 80 rallies on a
      // match where the full pass missed 3; the setting that chose it is gone.
      analysis_mode: 'full',
      settings_version: SETTINGS_VERSION,
    });
    if (stale || Object.hasOwn(raw, 'ball_model_profile')) {
      await writeSettings(settings).catch(() => undefined);
    }
    return settings;
  } catch {
    return { ...defaults };
  }
}

export async function saveSettings(value: unknown): Promise<AppSettings> {
  const settings = appSettingsSchema.parse(value);
  await writeSettings(settings);
  return settings;
}

