export const OPENCV_FFMPEG_READ_ATTEMPTS = '65536';

export function analysisProcessEnvironment(
  environment: NodeJS.ProcessEnv,
): NodeJS.ProcessEnv {
  return {
    ...environment,
    // Worker modules live inside the sealed macOS bundle. Importing them must
    // not create __pycache__ files and invalidate its signature after first use.
    PYTHONDONTWRITEBYTECODE: '1',
    // GoPro MP4 files can place tens of thousands of telemetry/timecode
    // packets between video packets. OpenCV's default budget is only 4,096.
    OPENCV_FFMPEG_READ_ATTEMPTS,
    ...(process.platform === 'darwin'
      ? { PYTORCH_ENABLE_MPS_FALLBACK: environment.PYTORCH_ENABLE_MPS_FALLBACK ?? '1' }
      : {}),
  };
}
