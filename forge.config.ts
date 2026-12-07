import type { ForgeConfig } from '@electron-forge/shared-types';
import path from 'node:path';
import { VitePlugin } from '@electron-forge/plugin-vite';
import { FusesPlugin } from '@electron-forge/plugin-fuses';
import { MakerDMG } from '@electron-forge/maker-dmg';
import { MakerZIP } from '@electron-forge/maker-zip';
import { FuseV1Options, FuseVersion } from '@electron/fuses';

function ignoreUnbuiltSource(file: string): boolean {
  if (!file) return false;
  return !file.startsWith('/.vite');
}

const config: ForgeConfig = {
  packagerConfig: {
    asar: true,
    appBundleId: 'com.weiye.ttcut',
    appCategoryType: 'public.app-category.sports',
    // The pinned arm64 Python wheels require macOS 14.
    extendInfo: { LSMinimumSystemVersion: '14.0' },
    // Electron Packager accepts PNG during development; release builds may
    // provide TTCUT_MAC_ICON when a signed .icns asset is available.
    icon: path.resolve(process.env.TTCUT_MAC_ICON?.trim() || 'public/vivian-tool-icon.png'),
    executableName: "Vivian's TT Cutting Tool",
    ignore: ignoreUnbuiltSource,
    extraResource: ['.runtime/worker', '.runtime/release-metadata', '.runtime/pose', 'resources'],
    ...(process.env.TTCUT_MAC_SIGNING_IDENTITY ? {
      osxSign: { identity: process.env.TTCUT_MAC_SIGNING_IDENTITY },
    } : {}),
    download: {
      cacheRoot: path.resolve('.electron-cache'),
    },
  },
  rebuildConfig: {},
  makers: [
    new MakerDMG({ name: "Vivian's TT Cutting Tool" }),
    new MakerZIP({}, ['darwin']),
  ],
  plugins: [
    new VitePlugin({
      build: [
        { entry: 'src/main/index.ts', config: 'vite.main.config.ts' },
        { entry: 'src/preload/index.ts', config: 'vite.preload.config.ts' },
      ],
      renderer: [{ name: 'main_window', config: 'vite.renderer.config.ts' }],
    }),
    new FusesPlugin({
      version: FuseVersion.V1,
      [FuseV1Options.RunAsNode]: false,
      [FuseV1Options.EnableCookieEncryption]: true,
      [FuseV1Options.EnableNodeOptionsEnvironmentVariable]: false,
      [FuseV1Options.EnableNodeCliInspectArguments]: false,
      [FuseV1Options.EnableEmbeddedAsarIntegrityValidation]: true,
      [FuseV1Options.OnlyLoadAppFromAsar]: true,
    }),
  ],
};

export default config;
