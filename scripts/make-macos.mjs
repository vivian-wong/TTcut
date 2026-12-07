import { execFile, spawn } from 'node:child_process';
import { access, mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { createRequire } from 'node:module';

const execFileAsync = promisify(execFile);
const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const version = require('../package.json').version;
const arch = process.env.TTCUT_MAC_ARCH?.trim() || 'arm64';
const owner = process.env.TTCUT_GITHUB_OWNER?.trim() || 'vivian-wong';
const repo = process.env.TTCUT_GITHUB_REPO?.trim() || 'TTcut';
const channel = version.includes('-') ? 'beta' : 'latest';
const runtimeRoot = path.join(root, '.runtime', 'macos');
const iconset = path.join(runtimeRoot, 'ttcut.iconset');
const generatedIcon = path.join(runtimeRoot, 'ttcut.icns');
const packaged = path.join(root, `out/Vivian's TT Cutting Tool-darwin-${arch}`);
const appBundle = path.join(packaged, "Vivian's TT Cutting Tool.app");
const builderOutput = path.join(root, 'out', 'make');

if (process.platform !== 'darwin') throw new Error('The macOS distributable must be built on macOS.');
if (arch !== 'arm64' && arch !== 'x64') throw new Error(`Unsupported macOS architecture: ${arch}`);

async function fileExists(filePath) {
  return access(filePath).then(() => true).catch(() => false);
}

async function run(command, args, options = {}) {
  await new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: root,
      env: options.env ?? process.env,
      stdio: 'inherit',
      shell: false,
    });
    child.once('error', reject);
    child.once('exit', (code, signal) => {
      if (code === 0) resolve();
      else reject(new Error(`${command} exited with ${String(code)}${signal ? ` (${signal})` : ''}.`));
    });
  });
}

async function makeIcon() {
  const requested = process.env.TTCUT_MAC_ICON?.trim();
  if (requested) {
    const resolved = path.resolve(requested);
    if (!await fileExists(resolved)) throw new Error(`TTCUT_MAC_ICON does not exist: ${resolved}`);
    return resolved;
  }
  const source = path.join(root, 'public', 'vivian-tool-icon.png');
  if (!await fileExists(source)) throw new Error(`macOS icon source is missing: ${source}`);
  await rm(iconset, { recursive: true, force: true });
  await rm(generatedIcon, { force: true });
  await mkdir(iconset, { recursive: true });
  const sizes = [16, 32, 128, 256, 512];
  for (const size of sizes) {
    await execFileAsync('sips', ['-z', String(size), String(size), source, '--out', path.join(iconset, `icon_${size}x${size}.png`)]);
    await execFileAsync('sips', ['-z', String(size * 2), String(size * 2), source, '--out', path.join(iconset, `icon_${size}x${size}@2x.png`)]);
  }
  // iconutil is unavailable on some macOS CI images. ICNS is a small
  // container whose PNG chunks are stable and documented by Apple, so build
  // the required PNG-backed entries directly from the generated iconset.
  const entries = [
    ['icp4', 'icon_16x16.png'],
    ['ic11', 'icon_16x16@2x.png'],
    ['ic12', 'icon_32x32@2x.png'],
    ['ic07', 'icon_128x128.png'],
    ['ic13', 'icon_128x128@2x.png'],
    ['ic08', 'icon_256x256.png'],
    ['ic14', 'icon_256x256@2x.png'],
    ['ic09', 'icon_512x512.png'],
    ['ic10', 'icon_512x512@2x.png'],
  ];
  const chunks = [];
  for (const [type, filename] of entries) {
    const payload = await readFile(path.join(iconset, filename));
    const header = Buffer.alloc(8);
    header.write(type, 0, 4, 'ascii');
    header.writeUInt32BE(payload.length + 8, 4);
    chunks.push(Buffer.concat([header, payload]));
  }
  const header = Buffer.alloc(8);
  header.write('icns', 0, 4, 'ascii');
  header.writeUInt32BE(8 + chunks.reduce((total, chunk) => total + chunk.length, 0), 4);
  await writeFile(generatedIcon, Buffer.concat([header, ...chunks]));
  return generatedIcon;
}

const icon = await makeIcon();
process.env.TTCUT_MAC_ICON = icon;

await run(process.execPath, ['scripts/verify-model-assets.mjs']);
await run(process.execPath, ['scripts/stage-worker.mjs']);
await run(process.execPath, ['scripts/build-pose-extractor.mjs']);
await run(process.execPath, ['scripts/generate-release-metadata.mjs']);

const { api } = await import('@electron-forge/core');
await api.package({ dir: root, platform: 'darwin', arch, interactive: false });
if (!await fileExists(path.join(appBundle, 'Contents', 'MacOS', "Vivian's TT Cutting Tool"))) {
  throw new Error(`Packaged macOS application is missing: ${appBundle}`);
}

const updateConfig = path.join(appBundle, 'Contents', 'Resources', 'app-update.yml');
await writeFile(updateConfig, [
  'provider: github',
  `owner: ${owner}`,
  `repo: ${repo}`,
  `channel: ${channel}`,
  'updaterCacheDirName: ttcut-updater',
  '',
].join('\n'), 'utf8');

// The updater configuration is written after Forge packaging. Seal the final
// resources, rather than shipping Electron's now-invalid original signature.
if (process.env.TTCUT_MAC_SIGNING_IDENTITY) {
  const { signAsync } = await import('@electron/osx-sign');
  await signAsync({ app: appBundle, identity: process.env.TTCUT_MAC_SIGNING_IDENTITY, platform: 'darwin' });
} else {
  await execFileAsync('codesign', ['--force', '--deep', '--sign', '-', appBundle]);
}
await execFileAsync('codesign', ['--verify', '--deep', '--strict', appBundle]);

const builderCli = require.resolve('electron-builder/out/cli/cli.js');
const environment = { ...process.env };
if (!process.env.TTCUT_MAC_SIGNING_IDENTITY) environment.CSC_IDENTITY_AUTO_DISCOVERY = 'false';
await run(process.execPath, [
  builderCli,
  '--mac', 'dmg', 'zip',
  `--${arch}`,
  '--publish', 'never',
  '--prepackaged', appBundle,
  '--config', path.join(root, 'electron-builder.config.cjs'),
], { env: environment });

const artifacts = [
  `Vivian-TT-Cutting-Tool-${version}-${arch}.dmg`,
  `Vivian-TT-Cutting-Tool-${version}-${arch}.zip`,
  `${channel}-mac.yml`,
];
for (const artifact of artifacts) {
  if (!await fileExists(path.join(builderOutput, artifact))) throw new Error(`The macOS artifact is missing: ${artifact}`);
}
for (const artifact of artifacts) console.log(`Created macOS artifact: ${path.join(builderOutput, artifact)}`);
