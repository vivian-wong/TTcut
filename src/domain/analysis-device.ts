export type AnalysisDevice = 'auto' | 'cuda' | 'mps' | 'cpu';

export function requestedAnalysisDevice(requested: AnalysisDevice): AnalysisDevice {
  return requested;
}
