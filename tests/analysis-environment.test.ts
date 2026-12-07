import { describe, expect, it } from 'vitest';
import {
  analysisProcessEnvironment,
  OPENCV_FFMPEG_READ_ATTEMPTS,
} from '../src/main/analysis-environment';

describe('analysisProcessEnvironment', () => {
  it('forces the OpenCV packet budget before the Python process starts', () => {
    const environment = analysisProcessEnvironment({
      KEEP_ME: 'yes',
      PYTHONDONTWRITEBYTECODE: '0',
      OPENCV_FFMPEG_READ_ATTEMPTS: '4096',
    });

    expect(environment).toMatchObject({
      KEEP_ME: 'yes',
      PYTHONDONTWRITEBYTECODE: '1',
      OPENCV_FFMPEG_READ_ATTEMPTS: '65536',
    });
    if (process.platform === 'darwin') expect(environment.PYTORCH_ENABLE_MPS_FALLBACK).toBe('1');
    expect(OPENCV_FFMPEG_READ_ATTEMPTS).toBe('65536');
  });
});
