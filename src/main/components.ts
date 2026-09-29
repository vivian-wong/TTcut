import { access, mkdir, rename, writeFile } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { app } from 'electron';
import type { ComponentStatus } from '../shared/contracts';
import { loadComponentCatalog } from './component-catalog';
import { ProcessExecutionError, runProcess, type ProcessResult } from './processes';
import {
  ACTIVE_RUNTIME_MANIFEST,
  ANALYSIS_PYTHON_VERSION,
  ANALYSIS_RUNTIME_ID,
  ANALYSIS_RUNTIME_VARIANTS,
  analysisRuntimePython,
  expectedTorchVersion,
  isAnalysisRuntimeVariant,
  macosRuntimeProfile,
  MACOS_RUNTIME_DIRECTORY,
  MACOS_RUNTIME_VARIANT,
  macosRuntimePython,
  type AnalysisRuntimeVariant,
} from './runtime-layout';
import { resolveInstallationLayout } from './installation-layout';

const ANALYSIS_NUMPY_VERSION = '2.5.1';
const ANALYSIS_OPENCV_VERSION = '4.13.0';

export type AnalysisRuntimeDiagnostics = {
  pythonExecutable: string;
  torchVersion: string | null;
  torchCudaVersion: string | null;
  cudaAvailable: boolean | null;
  mpsAvailable: boolean | null;
  mpsSmoke: boolean | null;
  gpuName: string | null;
  gpuCapability: unknown[] | null;
  cudaArchList: unknown[] | null;
  stdout: string;
  stderr: string;
  exitCode: number | null;
};

export class AnalysisRuntimeValidationError extends Error {
  readonly diagnostics: AnalysisRuntimeDiagnostics;

  constructor(code: string, diagnostics: AnalysisRuntimeDiagnostics, options?: ErrorOptions) {
    super(code, options);
    this.name = 'AnalysisRuntimeValidationError';
    this.diagnostics = diagnostics;
  }
}

function parseRuntimeOutput(stdout: string): Record<string, unknown> {
  const lines = stdout.trim().split(/\r?\n/).filter(Boolean);
  const json = lines.at(-1);
  if (!json) throw new Error('ANALYSIS_RUNTIME_EMPTY_OUTPUT');
  return JSON.parse(json) as Record<string, unknown>;
}

function runtimeDiagnostics(
  python: string,
  result: { stdout: string; stderr: string; exitCode: number | null },
  value: Record<string, unknown> = {},
): AnalysisRuntimeDiagnostics {
  return {
    pythonExecutable: typeof value.python_executable === 'string' ? value.python_executable : python,
    torchVersion: typeof value.torch === 'string' ? value.torch : null,
    torchCudaVersion: typeof value.torch_cuda === 'string' ? value.torch_cuda : null,
    cudaAvailable: typeof value.cuda_available === 'boolean' ? value.cuda_available : null,
    mpsAvailable: typeof value.mps_available === 'boolean' ? value.mps_available : null,
    mpsSmoke: typeof value.mps_smoke === 'boolean' ? value.mps_smoke : null,
    gpuName: typeof value.device_name === 'string' ? value.device_name : null,
    gpuCapability: Array.isArray(value.device_capability) ? value.device_capability : null,
    cudaArchList: Array.isArray(value.cuda_arch_list) ? value.cuda_arch_list : null,
    stdout: result.stdout,
    stderr: result.stderr,
    exitCode: result.exitCode,
  };
}

function runtimeFailure(
  code: string,
  python: string,
  result: ProcessResult,
  value: Record<string, unknown>,
  cause?: unknown,
): AnalysisRuntimeValidationError {
  return new AnalysisRuntimeValidationError(
    code,
    runtimeDiagnostics(python, { ...result, exitCode: result.code }, value),
    cause === undefined ? undefined : { cause },
  );
}

function diagnosticsFromError(python: string, error: unknown): AnalysisRuntimeDiagnostics {
  if (error instanceof AnalysisRuntimeValidationError) return error.diagnostics;
  if (error instanceof ProcessExecutionError) {
    let value: Record<string, unknown> = {};
    try {
      value = parseRuntimeOutput(error.stdout);
    } catch {
      // The raw streams below remain the source of truth when Python emitted no valid JSON.
    }
    return runtimeDiagnostics(python, {
      stdout: error.stdout,
      stderr: error.stderr,
      exitCode: error.exitCode,
    }, value);
  }
  return runtimeDiagnostics(python, {
    stdout: '',
    stderr: error instanceof Error ? error.stack ?? error.message : String(error),
    exitCode: null,
  });
}

export function analysisRuntimeDiagnostics(error: unknown): AnalysisRuntimeDiagnostics | null {
  let current = error;
  const seen = new Set<unknown>();
  while (current instanceof Error && !seen.has(current)) {
    seen.add(current);
    if (current instanceof AnalysisRuntimeValidationError) return current.diagnostics;
    current = current.cause;
  }
  return null;
}

export function formatAnalysisRuntimeDiagnostics(error: unknown): string | null {
  const diagnostics = analysisRuntimeDiagnostics(error);
  if (!diagnostics) return null;
  const boundedStream = (value: string): string => {
    const maximumLength = 7_000;
    if (value.length <= maximumLength) return value;
    return `${value.slice(0, maximumLength)}...[truncated ${value.length - maximumLength} chars]`;
  };
  return [
    `python path=${JSON.stringify(diagnostics.pythonExecutable)}`,
    `torch.__version__=${JSON.stringify(diagnostics.torchVersion)}`,
    `torch.version.cuda=${JSON.stringify(diagnostics.torchCudaVersion)}`,
    `torch.cuda.is_available()=${JSON.stringify(diagnostics.cudaAvailable)}`,
    `torch.backends.mps.is_available()=${JSON.stringify(diagnostics.mpsAvailable)}`,
    `MPS smoke test=${JSON.stringify(diagnostics.mpsSmoke)}`,
    `GPU name=${JSON.stringify(diagnostics.gpuName)}`,
    `GPU capability=${JSON.stringify(diagnostics.gpuCapability)}`,
    `torch.cuda.get_arch_list()=${JSON.stringify(diagnostics.cudaArchList)}`,
    `exit code=${JSON.stringify(diagnostics.exitCode)}`,
    `stdout=${JSON.stringify(boundedStream(diagnostics.stdout))}`,
    `stderr=${JSON.stringify(boundedStream(diagnostics.stderr))}`,
  ].join('; ');
}

async function exists(value: string): Promise<boolean> {
  try {
    await access(value);
    return true;
  } catch {
    return false;
  }
}

export type RuntimeLocation = AnalysisRuntimeVariant | typeof MACOS_RUNTIME_VARIANT | 'external' | 'legacy';
export type MediaEncoder = 'libopenh264' | 'libx264';
export type UsableMediaComponents = {
  ffmpeg: string;
  ffprobe: string;
  mediaEncoder: MediaEncoder | 'unavailable';
  supportsStripFps: boolean;
};
type RequestedDevice = 'auto' | 'cuda' | 'mps' | 'cpu';
type ExpectedRuntimeVariant = AnalysisRuntimeVariant | typeof MACOS_RUNTIME_VARIANT;

export type ComponentPaths = {
  python: string | null;
  runtimeVariant: RuntimeLocation | null;
  worker: string;
  blurballWeights: string;
  tableAnalyzeWeights: string;
  // Optional: when missing, rally segmentation falls back to the ball alone.
  poseExtractor: string;
  ffmpeg: string | null;
  ffprobe: string | null;
  mediaEncoder: MediaEncoder | 'unavailable';
};

type RuntimeCandidate = { python: string; variant: RuntimeLocation };
type MediaCandidate = { ffmpeg: string; ffprobe: string; encoder: MediaEncoder | 'auto' };

function resource(...parts: string[]): string {
  return path.join(app.isPackaged ? process.resourcesPath : app.getAppPath(), ...parts);
}

function commandPath(command: string): string | null {
  const result = spawnSync('which', [command], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
  if (result.status !== 0) return null;
  const value = result.stdout.trim();
  return value || null;
}

function macBinaryCandidates(name: string): string[] {
  const values = [
    `/opt/homebrew/bin/${name}`,
    `/usr/local/bin/${name}`,
    `/usr/bin/${name}`,
    commandPath(name),
  ];
  return [...new Set(values.filter((value): value is string => Boolean(value)))];
}

function macPythonCandidates(): string[] {
  const home = app.getPath('home');
  const condaRoots = [
    process.env.CONDA_PREFIX,
    path.join(home, 'miniconda3'),
    path.join(home, 'anaconda3'),
    path.join(home, 'miniforge3'),
    path.join(home, 'mambaforge'),
  ].filter((value): value is string => Boolean(value));
  const values = [
    process.env.TTCUT_PYTHON,
    ...condaRoots.flatMap((root) => [
      path.join(root, 'bin', 'python3.12'),
      path.join(root, 'bin', 'python3'),
    ]),
    path.join(home, 'Library', 'Python', '3.12', 'bin', 'python3'),
    path.join(home, '.pyenv', 'shims', 'python3.12'),
    '/opt/homebrew/bin/python3.12',
    '/usr/local/bin/python3.12',
    '/Library/Frameworks/Python.framework/Versions/3.12/bin/python3',
    path.join(app.getAppPath(), '.venv', 'bin', 'python3'),
    path.join(app.getAppPath(), '.venv', 'bin', 'python'),
    commandPath('python3.12'),
    commandPath('python3'),
  ];
  return [...new Set(values.filter((value): value is string => Boolean(value)))];
}

export function managedComponentsRoot(): string {
  if (!app.isPackaged && process.env.TTCUT_E2E === '1' && process.env.TTCUT_E2E_COMPONENTS_ROOT) {
    return path.resolve(process.env.TTCUT_E2E_COMPONENTS_ROOT);
  }
  return resolveInstallationLayout().componentRoot;
}

function requestedVariants(device: RequestedDevice): AnalysisRuntimeVariant[] {
  if (device === 'cpu') return ['cpu'];
  if (device === 'cuda') return ['cu132', 'cu126'];
  if (device === 'mps') return [];
  return ['cu132', 'cu126', 'cpu'];
}

async function runtimeCandidates(device: RequestedDevice): Promise<RuntimeCandidate[]> {
  const managedRoot = managedComponentsRoot();
  if (process.platform === 'darwin') {
    const candidates: RuntimeCandidate[] = [];
    if (process.env.TTCUT_PYTHON) candidates.push({ python: process.env.TTCUT_PYTHON, variant: 'external' });
    candidates.push({
      python: path.join(managedRoot, ...macosRuntimePython().split('/')),
      variant: MACOS_RUNTIME_VARIANT,
    });
    for (const python of macPythonCandidates()) {
      candidates.push({ python, variant: 'external' });
    }
    const seen = new Set<string>();
    const available: RuntimeCandidate[] = [];
    for (const candidate of candidates) {
      const key = path.resolve(candidate.python);
      if (seen.has(key) || !await exists(candidate.python)) continue;
      seen.add(key);
      available.push(candidate);
    }
    return available;
  }
  const allowDevelopmentFallbacks = !app.isPackaged && !(
    process.env.TTCUT_E2E === '1' && process.env.TTCUT_E2E_DISABLE_DEV_COMPONENTS === '1'
  );
  const candidates: RuntimeCandidate[] = [];
  if (process.env.TTCUT_PYTHON) candidates.push({ python: process.env.TTCUT_PYTHON, variant: 'external' });
  for (const variant of requestedVariants(device)) {
    candidates.push({ python: path.join(managedRoot, ...analysisRuntimePython(variant).split('/')), variant });
  }
  if (allowDevelopmentFallbacks) {
    candidates.push({ python: path.join(managedRoot, 'python-3.12.13', 'python.exe'), variant: 'legacy' });
  }
  const seen = new Set<string>();
  const available: RuntimeCandidate[] = [];
  for (const candidate of candidates) {
    const key = path.resolve(candidate.python).toLowerCase();
    if (seen.has(key) || !await exists(candidate.python)) continue;
    seen.add(key);
    available.push(candidate);
  }
  return available;
}

async function firstExisting(values: string[]): Promise<string | null> {
  for (const value of values) if (await exists(value)) return value;
  return null;
}

async function mediaCandidates(): Promise<MediaCandidate[]> {
  const managedRoot = managedComponentsRoot();
  const raw: MediaCandidate[] = [];
  if (process.env.TTCUT_FFMPEG && process.env.TTCUT_FFPROBE) {
    raw.push({
      ffmpeg: process.env.TTCUT_FFMPEG,
      ffprobe: process.env.TTCUT_FFPROBE,
      encoder: process.platform === 'darwin' ? 'auto' : 'libopenh264',
    });
  }
  if (process.platform === 'darwin') {
    const managedCandidates: Array<[string, MediaEncoder | 'auto']> = [
      ['ffmpeg-x264-N-125716-g1b1f602699', 'libx264' as const],
      ['ffmpeg-8.1', 'auto' as const],
      ['ffmpeg-macos', 'auto' as const],
    ];
    for (const [directory, encoder] of managedCandidates) {
      const ffmpeg = path.join(managedRoot, directory, 'bin', 'ffmpeg');
      const ffprobe = path.join(managedRoot, directory, 'bin', 'ffprobe');
      raw.push({ ffmpeg, ffprobe, encoder });
    }
    raw.push({
      ffmpeg: resource('resources', 'ffmpeg', 'ffmpeg'),
      ffprobe: resource('resources', 'ffmpeg', 'ffprobe'),
      encoder: 'auto',
    });
    const ffmpegPaths = macBinaryCandidates('ffmpeg');
    const ffprobePaths = macBinaryCandidates('ffprobe');
    for (const ffmpeg of ffmpegPaths) {
      const sibling = path.join(path.dirname(ffmpeg), 'ffprobe');
      const ffprobe = ffprobePaths.includes(sibling) ? sibling : ffprobePaths[0];
      if (ffprobe) raw.push({ ffmpeg, ffprobe, encoder: 'auto' });
    }
  } else {
    raw.push(
      {
        ffmpeg: path.join(managedRoot, 'ffmpeg-x264-N-125716-g1b1f602699', 'bin', 'ffmpeg.exe'),
        ffprobe: path.join(managedRoot, 'ffmpeg-x264-N-125716-g1b1f602699', 'bin', 'ffprobe.exe'),
        encoder: 'libx264',
      },
      {
        ffmpeg: path.join(managedRoot, 'ffmpeg-8.1', 'bin', 'ffmpeg.exe'),
        ffprobe: path.join(managedRoot, 'ffmpeg-8.1', 'bin', 'ffprobe.exe'),
        encoder: 'libopenh264',
      },
      {
        ffmpeg: resource('resources', 'ffmpeg', 'ffmpeg.exe'),
        ffprobe: resource('resources', 'ffmpeg', 'ffprobe.exe'),
        encoder: 'libopenh264',
      },
    );
  }
  const available: MediaCandidate[] = [];
  const seen = new Set<string>();
  for (const candidate of raw) {
    const key = `${path.resolve(candidate.ffmpeg)}\0${path.resolve(candidate.ffprobe)}`;
    if (seen.has(key)) continue;
    if (await exists(candidate.ffmpeg) && await exists(candidate.ffprobe)) {
      seen.add(key);
      available.push(candidate);
    }
  }
  return available;
}

export async function resolveComponents(device: RequestedDevice = 'auto'): Promise<ComponentPaths> {
  const runtimes = await runtimeCandidates(device);
  const media = (await mediaCandidates())[0] ?? null;
  return {
    python: runtimes[0]?.python ?? null,
    runtimeVariant: runtimes[0]?.variant ?? null,
    worker: resource('worker'),
    blurballWeights: process.env.TTCUT_BLURBALL_WEIGHTS || resource('resources', 'models', 'blurball_best.pt'),
    tableAnalyzeWeights: process.env.TTCUT_TABLE_ANALYZE_WEIGHTS || resource('resources', 'models', 'table_analyze.pt'),
    poseExtractor: process.env.TTCUT_POSE_EXTRACTOR
      || (app.isPackaged ? resource('pose', 'extract_pose') : resource('.runtime', 'pose', 'extract_pose')),
    ffmpeg: media?.ffmpeg ?? null,
    ffprobe: media?.ffprobe ?? null,
    mediaEncoder: media && media.encoder !== 'auto' ? media.encoder : 'unavailable',
  };
}

export async function activateManagedAnalysisRuntime(variant: AnalysisRuntimeVariant): Promise<void> {
  const root = managedComponentsRoot();
  await mkdir(root, { recursive: true });
  const target = path.join(root, ACTIVE_RUNTIME_MANIFEST);
  const temporary = `${target}.partial`;
  await writeFile(temporary, JSON.stringify({
    schema_version: 1,
    runtime_id: ANALYSIS_RUNTIME_ID,
    variant,
    activated_at: new Date().toISOString(),
  }, null, 2), 'utf8');
  await rename(temporary, target);
}

export async function validateAnalysisComponent(
  python: string,
  expectedVariant?: ExpectedRuntimeVariant,
): Promise<{ version: string; pythonVersion: string; torchVersion: string; acceleration: 'cuda' | 'mps' | 'cpu'; variant: RuntimeLocation }> {
  return validateAnalysisRuntime(python, expectedVariant);
}

const runtimeProbeScript = String.raw`import json,sys
value={"python_executable":sys.executable,"python":sys.version.split()[0],"torch":None,"torch_cuda":None,"opencv":None,"numpy":None,"acceleration":None,"cuda_available":None,"mps_available":None,"cuda_smoke":False,"mps_smoke":False,"device_name":None,"device_capability":None,"cuda_arch_list":None,"compiled_arch_list":None}
try:
 import cv2,numpy,torch
 value.update({"torch":torch.__version__,"torch_cuda":torch.version.cuda,"opencv":cv2.__version__,"numpy":numpy.__version__})
 value["cuda_available"]=torch.cuda.is_available()
 mps=getattr(getattr(torch,"backends",None),"mps",None)
 value["mps_available"]=bool(mps and mps.is_built() and mps.is_available())
 value["compiled_arch_list"]=getattr(torch._C,"_cuda_getArchFlags",lambda:" ")().split() if value["cuda_available"] else []
 value["cuda_arch_list"]=torch.cuda.get_arch_list() if value["cuda_available"] else []
 if value["cuda_available"]:
  value["acceleration"]="cuda";value["device_name"]=torch.cuda.get_device_name(0);value["device_capability"]=list(torch.cuda.get_device_capability(0))
  try:
   x=torch.ones((1,3,4,4),device="cuda");w=torch.ones((1,3,3,3),device="cuda");torch.nn.functional.conv2d(x,w);torch.cuda.synchronize();value["cuda_smoke"]=True
  except Exception as error:value["cuda_smoke_error"]=str(error)
 elif value["mps_available"]:
  value["acceleration"]="mps"
  try:
   x=torch.ones((1,3,4,4),device="mps");w=torch.ones((1,3,3,3),device="mps");torch.nn.functional.conv2d(x,w)
   synchronize=getattr(getattr(torch,"mps",None),"synchronize",None)
   if synchronize: synchronize()
   value["mps_smoke"]=True
  except Exception as error:value["mps_smoke_error"]=str(error);value["acceleration"]="cpu"
 else:value["acceleration"]="cpu"
except Exception as error:
 value["diagnostic_error"]=repr(error);print(json.dumps(value),flush=True);raise
print(json.dumps(value),flush=True)`;

export async function validateAnalysisRuntime(
  python: string,
  expectedVariant?: ExpectedRuntimeVariant,
): Promise<{ version: string; pythonVersion: string; torchVersion: string; acceleration: 'cuda' | 'mps' | 'cpu'; variant: RuntimeLocation }> {
  let result: ProcessResult;
  try {
    result = await runProcess(python, [
      '-c',
      runtimeProbeScript,
    ], {
      timeoutMs: 30_000,
      env: {
        ...process.env,
        PYTHONUTF8: '1',
        PYTHONIOENCODING: 'utf-8',
      },
    });
  } catch (error) {
    const code = process.platform === 'darwin' && expectedVariant === MACOS_RUNTIME_VARIANT
      ? 'ANALYSIS_RUNTIME_SELF_TEST_FAILED'
      : expectedVariant && expectedVariant !== 'cpu'
      ? 'CUDA_RUNTIME_SELF_TEST_FAILED'
      : 'ANALYSIS_RUNTIME_SELF_TEST_FAILED';
    throw new AnalysisRuntimeValidationError(code, diagnosticsFromError(python, error), { cause: error });
  }
  let value: Record<string, unknown>;
  try {
    value = parseRuntimeOutput(result.stdout);
  } catch (error) {
    const code = process.platform === 'darwin' && expectedVariant === MACOS_RUNTIME_VARIANT
      ? 'ANALYSIS_RUNTIME_SELF_TEST_FAILED'
      : expectedVariant && expectedVariant !== 'cpu'
      ? 'CUDA_RUNTIME_SELF_TEST_FAILED'
      : 'ANALYSIS_RUNTIME_SELF_TEST_FAILED';
    throw runtimeFailure(code, python, result, {}, error);
  }
  const macRuntime = process.platform === 'darwin'
    && (expectedVariant === undefined || expectedVariant === MACOS_RUNTIME_VARIANT);
  if (macRuntime) {
    const profile = macosRuntimeProfile();
    if (typeof value.python !== 'string' || !/^3\.12\./.test(value.python)
      || value.torch !== profile.torch
      || value.numpy !== profile.numpy
      || value.opencv !== profile.opencv) {
      throw runtimeFailure('ANALYSIS_RUNTIME_VERSION_MISMATCH', python, result, value);
    }
    if (value.acceleration !== 'cpu' && value.acceleration !== 'mps') {
      throw runtimeFailure('ANALYSIS_RUNTIME_SELF_TEST_FAILED', python, result, value);
    }
    if (expectedVariant === MACOS_RUNTIME_VARIANT && value.acceleration === 'mps' && value.mps_smoke !== true) {
      throw runtimeFailure('MPS_RUNTIME_SELF_TEST_FAILED', python, result, value);
    }
    return {
      version: `Python ${value.python} / PyTorch ${value.torch}`,
      pythonVersion: String(value.python),
      torchVersion: String(value.torch),
      acceleration: value.acceleration,
      variant: expectedVariant ?? 'external',
    };
  }
  const acceptedTorchVersions = new Set<string>([
    ...ANALYSIS_RUNTIME_VARIANTS.map((variant) => expectedTorchVersion(variant)),
  ]);
  if (value.python !== ANALYSIS_PYTHON_VERSION || typeof value.torch !== 'string' || !acceptedTorchVersions.has(value.torch)) {
    throw runtimeFailure('ANALYSIS_RUNTIME_VERSION_MISMATCH', python, result, value);
  }
  if (value.numpy !== ANALYSIS_NUMPY_VERSION || value.opencv !== ANALYSIS_OPENCV_VERSION) throw runtimeFailure('ANALYSIS_RUNTIME_VERSION_MISMATCH', python, result, value);
  if (value.acceleration !== 'cuda' && value.acceleration !== 'cpu') throw runtimeFailure('ANALYSIS_RUNTIME_SELF_TEST_FAILED', python, result, value);
  const inferredVariant = ANALYSIS_RUNTIME_VARIANTS.find((variant) => value.torch === expectedTorchVersion(variant));
  if (!inferredVariant) throw runtimeFailure('ANALYSIS_RUNTIME_VERSION_MISMATCH', python, result, value);
  if (expectedVariant && isAnalysisRuntimeVariant(expectedVariant)
    && value.torch !== expectedTorchVersion(expectedVariant)) throw runtimeFailure('ANALYSIS_RUNTIME_VARIANT_MISMATCH', python, result, value);
  if (expectedVariant === 'cpu' && (value.torch_cuda !== null || value.acceleration !== 'cpu')) throw runtimeFailure('ANALYSIS_RUNTIME_VARIANT_MISMATCH', python, result, value);
  if (expectedVariant && expectedVariant !== 'cpu') {
    const expectedCuda = expectedVariant === 'cu132' ? '13.2' : '12.6';
    if (value.torch_cuda !== expectedCuda || value.acceleration !== 'cuda') throw runtimeFailure('CUDA_RUNTIME_SELF_TEST_FAILED', python, result, value);
    const capability = Array.isArray(value.device_capability) && value.device_capability.length === 2
      ? Number(value.device_capability[0]) + Number(value.device_capability[1]) / 10
      : null;
    if (capability === null) throw runtimeFailure('CUDA_RUNTIME_UNSUPPORTED_ARCHITECTURE', python, result, value);
    if (value.cuda_smoke !== true) throw runtimeFailure('CUDA_RUNTIME_SELF_TEST_FAILED', python, result, value);
  }
  return {
    version: `Python ${value.python} / PyTorch ${value.torch}`,
    pythonVersion: String(value.python),
    torchVersion: value.torch,
    acceleration: value.acceleration,
    variant: expectedVariant ?? inferredVariant,
  };
}

export async function resolveUsableAnalysisComponents(device: RequestedDevice): Promise<ComponentPaths> {
  const base = await resolveComponents(device);
  const candidates = await runtimeCandidates(device);
  if (!candidates.length) throw new Error('RUNTIME_MISSING');
  let lastError: unknown = null;
  for (const candidate of candidates) {
    try {
      const expected = isAnalysisRuntimeVariant(candidate.variant) || candidate.variant === MACOS_RUNTIME_VARIANT
        ? candidate.variant
        : undefined;
      const validation = await validateAnalysisComponent(candidate.python, expected);
      if (device === 'cuda' && validation.acceleration !== 'cuda') throw new Error('DEVICE_UNAVAILABLE');
      if (device === 'mps' && validation.acceleration !== 'mps') throw new Error('DEVICE_UNAVAILABLE');
      if (device === 'cpu' && validation.acceleration !== 'cpu' && process.platform !== 'darwin') throw new Error('DEVICE_UNAVAILABLE');
      if (isAnalysisRuntimeVariant(candidate.variant)) await activateManagedAnalysisRuntime(candidate.variant);
      return { ...base, python: candidate.python, runtimeVariant: candidate.variant };
    } catch (error) {
      lastError = error;
    }
  }
  if (device === 'cuda' || device === 'mps') throw new Error('DEVICE_UNAVAILABLE', { cause: lastError ?? undefined });
  throw lastError instanceof Error ? lastError : new Error('ANALYSIS_RUNTIME_SELF_TEST_FAILED');
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

// An Intel FFmpeg under Rosetta can take ~20 s just to list its encoders the first time,
// longer while an analysis is saturating the machine; 10 s killed it with SIGTERM and failed
// the export.
const MEDIA_PROBE_TIMEOUT_MS = 60_000;

export async function validateMediaComponent(
  ffmpeg: string,
  ffprobe: string,
  encoder: MediaEncoder | 'auto' = 'libopenh264',
): Promise<{ version: string; encoder: MediaEncoder; supportsStripFps: boolean }> {
  const [version, probeVersion, build, encoders] = await Promise.all([
    runProcess(ffmpeg, ['-version'], { timeoutMs: MEDIA_PROBE_TIMEOUT_MS }),
    runProcess(ffprobe, ['-version'], { timeoutMs: MEDIA_PROBE_TIMEOUT_MS }),
    runProcess(ffmpeg, ['-buildconf'], { timeoutMs: MEDIA_PROBE_TIMEOUT_MS }),
    runProcess(ffmpeg, ['-hide_banner', '-encoders'], { timeoutMs: MEDIA_PROBE_TIMEOUT_MS }),
  ]);
  const firstLine = version.stdout.split(/\r?\n/)[0] ?? '';
  const probeFirstLine = probeVersion.stdout.split(/\r?\n/)[0] ?? '';
  if (process.platform === 'darwin' || encoder === 'auto') {
    const hasX264 = /\blibx264\b/.test(encoders.stdout);
    const hasOpenH264 = /\blibopenh264\b/.test(encoders.stdout);
    const selected = encoder === 'auto'
      ? (hasX264 ? 'libx264' : hasOpenH264 ? 'libopenh264' : null)
      : encoder;
    if (!selected || (selected === 'libx264' && !hasX264) || (selected === 'libopenh264' && !hasOpenH264)) {
      throw new Error('MEDIA_RUNTIME_ENCODER_MISSING:h264');
    }
    if (!/\baac\b/.test(encoders.stdout)) throw new Error('MEDIA_RUNTIME_ENCODER_MISSING:aac');
    const setptsHelp = await runProcess(ffmpeg, ['-hide_banner', '-h', 'filter=setpts'], { timeoutMs: MEDIA_PROBE_TIMEOUT_MS })
      .catch(() => null);
    return {
      version: firstLine.replace(/^ffmpeg version\s+/, ''),
      encoder: selected,
      supportsStripFps: Boolean(setptsHelp?.stdout.includes('strip_fps')),
    };
  }
  const catalog = await loadComponentCatalog();
  const asset = encoder === 'libx264' ? catalog.ffmpeg_x264 : catalog.ffmpeg;
  if (!firstLine.includes(asset.version_line) || !probeFirstLine.includes(asset.version_line)) {
    throw new Error('MEDIA_RUNTIME_VERSION_MISMATCH');
  }
  const configuration = `${version.stdout}\n${build.stdout}`;
  for (const flag of asset.required_build_flags) {
    if (!configuration.includes(flag)) throw new Error(`MEDIA_RUNTIME_BUILD_FLAG_MISSING:${flag}`);
  }
  for (const requiredEncoder of asset.required_encoders) {
    if (!new RegExp(`\\b${escapeRegExp(requiredEncoder)}\\b`).test(encoders.stdout)) throw new Error(`MEDIA_RUNTIME_ENCODER_MISSING:${requiredEncoder}`);
  }
  const setptsHelp = await runProcess(ffmpeg, ['-hide_banner', '-h', 'filter=setpts'], { timeoutMs: MEDIA_PROBE_TIMEOUT_MS })
    .catch(() => null);
  return {
    version: firstLine.replace(/^ffmpeg version\s+/, ''),
    encoder,
    supportsStripFps: Boolean(setptsHelp?.stdout.includes('strip_fps')),
  };
}

export async function validateX264EightKCapability(ffmpeg: string): Promise<void> {
  try {
    await runProcess(ffmpeg, [
      '-hide_banner', '-f', 'lavfi', '-i', 'color=c=black:s=7680x4320:r=1:d=1',
      '-frames:v', '1', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18',
      '-pix_fmt', 'yuv420p', '-f', 'null', '-',
    ], { timeoutMs: 60_000 });
  } catch (error) {
    throw new Error('X264_8K_SELF_TEST_FAILED', { cause: error });
  }
}

export async function resolveUsableMediaComponents(): Promise<UsableMediaComponents> {
  let lastError: unknown = null;
  for (const candidate of await mediaCandidates()) {
    try {
      const validation = await validateMediaComponent(candidate.ffmpeg, candidate.ffprobe, candidate.encoder);
      return {
        ffmpeg: candidate.ffmpeg,
        ffprobe: candidate.ffprobe,
        mediaEncoder: validation.encoder,
        supportsStripFps: validation.supportsStripFps,
      };
    } catch (error) {
      lastError = error;
    }
  }
  if (lastError instanceof Error) throw lastError;
  throw new Error('MEDIA_COMPONENT_MISSING');
}

export async function inspectComponentPaths(paths: ComponentPaths, x264Available = false): Promise<ComponentStatus> {
  let analysisVersion: string | null = null;
  let acceleration: 'cuda' | 'mps' | 'cpu' | 'unavailable' = 'unavailable';
  let analysisDetail: string | null = null;
  const modelsAvailable = await exists(paths.blurballWeights)
    && await exists(paths.tableAnalyzeWeights);
  if (paths.python && modelsAvailable) {
    try {
      const expected = paths.runtimeVariant && (
        isAnalysisRuntimeVariant(paths.runtimeVariant) || paths.runtimeVariant === MACOS_RUNTIME_VARIANT
      ) ? paths.runtimeVariant : undefined;
      const result = await validateAnalysisComponent(paths.python, expected);
      analysisVersion = `${result.version} (${result.variant})`;
      acceleration = result.acceleration;
    } catch (error) {
      analysisDetail = error instanceof Error ? error.message : String(error);
    }
  } else {
    analysisDetail = !paths.python ? 'ANALYSIS_RUNTIME_MISSING' : 'MODEL_RESOURCE_MISSING';
  }

  let mediaVersion: string | null = null;
  let mediaDetail: string | null = null;
  if (paths.ffmpeg && paths.ffprobe) {
    try {
      mediaVersion = (await validateMediaComponent(
        paths.ffmpeg,
        paths.ffprobe,
        paths.mediaEncoder === 'unavailable' ? 'auto' : paths.mediaEncoder,
      )).version;
    } catch (error) {
      mediaDetail = error instanceof Error ? error.message : String(error);
    }
  } else {
    mediaDetail = 'MEDIA_RUNTIME_MISSING';
  }
  return {
    analysis: {
      available: Boolean(paths.python && modelsAvailable && !analysisDetail),
      version: analysisVersion,
      path: paths.python,
      acceleration,
      detail: analysisDetail,
    },
    media: {
      available: Boolean(paths.ffmpeg && paths.ffprobe && !mediaDetail),
      version: mediaVersion,
      path: paths.ffmpeg,
      active_encoder: mediaDetail ? 'unavailable' : paths.mediaEncoder,
      x264_available: x264Available || (!mediaDetail && paths.mediaEncoder === 'libx264'),
      detail: mediaDetail,
    },
  };
}

export async function inspectComponents(): Promise<ComponentStatus> {
  const raw = await resolveComponents('auto');
  const usableMedia = await resolveUsableMediaComponents().catch(() => null);
  const paths = usableMedia ? { ...raw, ...usableMedia } : raw;
  const catalog = await loadComponentCatalog();
  const x264Root = path.join(managedComponentsRoot(), catalog.ffmpeg_x264.install_directory, 'bin');
  const x264Binary = process.platform === 'darwin' ? 'ffmpeg' : 'ffmpeg.exe';
  const x264ProbeBinary = process.platform === 'darwin' ? 'ffprobe' : 'ffprobe.exe';
  const x264Ffmpeg = path.join(x264Root, x264Binary);
  const x264Ffprobe = path.join(x264Root, x264ProbeBinary);
  const x264Available = await validateMediaComponent(x264Ffmpeg, x264Ffprobe, 'libx264')
    .then(() => true)
    .catch(() => false);
  try {
    const analysis = await resolveUsableAnalysisComponents('auto');
    return inspectComponentPaths({
      ...analysis,
      ffmpeg: paths.ffmpeg,
      ffprobe: paths.ffprobe,
      mediaEncoder: paths.mediaEncoder,
    }, x264Available);
  } catch {
    return inspectComponentPaths(paths, x264Available);
  }
}
