import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const arch = process.env.TTCUT_MAC_ARCH?.trim() || process.arch;

if (process.platform !== 'darwin') throw new Error('The macOS package must be built on macOS.');
if (arch !== 'arm64' && arch !== 'x64') throw new Error(`Unsupported macOS architecture: ${arch}`);

const { api } = await import('@electron-forge/core');
await api.package({ dir: root, platform: 'darwin', arch, interactive: false });
