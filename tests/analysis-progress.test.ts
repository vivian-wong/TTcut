import { describe, expect, it } from 'vitest';
import { overallAnalysisProgress, overallCalibrationProgress } from '../src/domain/analysis-progress';

describe('analysis progress mapping', () => {
  it('maps manual BlurBall analysis, then player pose, onto one bar', () => {
    expect(overallAnalysisProgress('load_model', 100)).toBe(10);
    expect(overallAnalysisProgress('analysis', 50)).toBe(47);
    expect(overallAnalysisProgress('postprocess', 100)).toBe(100);
  });

  it('runs player pose between ball analysis and postprocess without a jump', () => {
    for (const method of ['manual', 'automatic', 'precalibrated'] as const) {
      for (const processing of ['source', 'normalized'] as const) {
        const analysisEnd = overallAnalysisProgress('analysis', 100, method, 'full', processing);
        const poseStart = overallAnalysisProgress('pose_analysis', 0, method, 'full', processing);
        const poseEnd = overallAnalysisProgress('pose_analysis', 100, method, 'full', processing);
        const postprocessStart = overallAnalysisProgress('postprocess', 0, method, 'full', processing);
        expect(poseStart).toBe(analysisEnd);
        expect(poseEnd).toBe(postprocessStart);
        expect(poseEnd).toBeGreaterThan(poseStart);
      }
    }
  });

  it('reserves 5% for automatic calibration and 95% for analysis', () => {
    expect(overallAnalysisProgress('table_sampling', 50, 'automatic')).toBe(1);
    expect(overallAnalysisProgress('table_model', 100, 'automatic')).toBe(3);
    expect(overallAnalysisProgress('table_inference', 100, 'automatic')).toBe(5);
    expect(overallAnalysisProgress('load_model', 100, 'automatic')).toBe(5);
    expect(overallAnalysisProgress('analysis', 50, 'automatic')).toBe(46.5);
    expect(overallAnalysisProgress('postprocess', 100, 'automatic')).toBe(100);
  });

  it('treats precalibrated analysis as BlurBall-only work', () => {
    expect(overallAnalysisProgress('load_model', 100, 'precalibrated')).toBe(10);
    expect(overallAnalysisProgress('analysis', 50, 'precalibrated')).toBe(47);
  });

  it('reserves the first 25% for CFR preparation in a pre-calibrated VFR run', () => {
    expect(overallAnalysisProgress('analysis', 0, 'precalibrated', 'full', 'normalized')).toBe(25);
    expect(overallAnalysisProgress('analysis', 100, 'precalibrated', 'full', 'normalized')).toBe(86);
    expect(overallAnalysisProgress('postprocess', 100, 'precalibrated', 'full', 'normalized')).toBe(100);
  });

  it('reserves 5% for calibration and 25% for CFR preparation in an automatic VFR run', () => {
    expect(overallAnalysisProgress('table_inference', 100, 'automatic', 'full', 'normalized')).toBe(5);
    expect(overallAnalysisProgress('analysis', 0, 'automatic', 'full', 'normalized')).toBe(30);
    expect(overallAnalysisProgress('analysis', 100, 'automatic', 'full', 'normalized')).toBe(90);
    expect(overallAnalysisProgress('pose_analysis', 100, 'automatic', 'full', 'normalized')).toBe(100);
  });

  it('keeps two-stage progress monotonic across candidate and refinement passes', () => {
    expect(overallAnalysisProgress('candidate_analysis', 100, 'precalibrated', 'two_stage')).toBe(55);
    expect(overallAnalysisProgress('interval_union', 100, 'precalibrated', 'two_stage')).toBe(56);
    expect(overallAnalysisProgress('refinement_analysis', 0, 'precalibrated', 'two_stage')).toBe(56);
    expect(overallAnalysisProgress('refinement_analysis', 100, 'precalibrated', 'two_stage')).toBe(96);
    expect(overallAnalysisProgress('postprocess', 100, 'precalibrated', 'two_stage')).toBe(100);
  });

  it('maps the three automatic calibration stages onto one continuous bar', () => {
    expect(overallCalibrationProgress('table_sampling', 50)).toBe(20);
    expect(overallCalibrationProgress('table_sampling', 100)).toBe(40);
    expect(overallCalibrationProgress('table_model', 0)).toBe(40);
    expect(overallCalibrationProgress('table_model', 100)).toBe(60);
    expect(overallCalibrationProgress('table_inference', 50)).toBe(80);
    expect(overallCalibrationProgress('table_inference', 100)).toBe(100);
  });
});
