// Compile the Apple Vision pose extractor that the analysis worker runs as a subprocess.
// Output: .runtime/pose/extract_pose, shipped by forge.config.ts as an extra resource.
import { spawnSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const arch = process.env.TTCUT_MAC_ARCH?.trim() || 'arm64';

if (process.platform !== 'darwin') throw new Error('The pose extractor must be built on macOS.');
if (arch !== 'arm64' && arch !== 'x64') throw new Error(`Unsupported macOS architecture: ${arch}`);

const source = path.join(root, 'native', 'pose', 'extract_pose.swift');
const outputDirectory = path.join(root, '.runtime', 'pose');
const output = path.join(outputDirectory, 'extract_pose');
mkdirSync(outputDirectory, { recursive: true });

// macOS 13 for the async AVAsset loading APIs.
const target = `${arch === 'arm64' ? 'arm64' : 'x86_64'}-apple-macos13.0`;
const result = spawnSync('xcrun', ['swiftc', '-O', '-target', target, source, '-o', output], {
  stdio: 'inherit',
});
if (result.status !== 0) throw new Error(`swiftc failed with status ${result.status}`);
console.log(`built ${path.relative(root, output)} (${target})`);
