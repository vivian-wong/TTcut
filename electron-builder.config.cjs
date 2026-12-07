const version = require('./package.json').version;
const updateChannel = version.includes('-') ? 'beta' : 'latest';
const owner = process.env.TTCUT_GITHUB_OWNER || 'vivian-wong';
const repo = process.env.TTCUT_GITHUB_REPO || 'TTcut';

module.exports = {
  appId: 'com.weiye.ttcut',
  productName: "Vivian's TT Cutting Tool",
  asar: true,
  directories: {
    output: 'out/make',
    buildResources: 'public',
  },
  artifactName: 'Vivian-TT-Cutting-Tool-${version}-${arch}.${ext}',
  generateUpdatesFilesForAllChannels: true,
  publish: [{
    provider: 'github',
    owner,
    repo,
    channel: updateChannel,
  }],
  mac: {
    minimumSystemVersion: '14.0',
    target: [
      { target: 'dmg', arch: ['arm64'] },
      { target: 'zip', arch: ['arm64'] },
    ],
    icon: process.env.TTCUT_MAC_ICON || 'public/vivian-tool-icon.png',
    category: 'public.app-category.sports',
    hardenedRuntime: Boolean(process.env.TTCUT_MAC_SIGNING_IDENTITY),
    gatekeeperAssess: false,
  },
  dmg: {
    title: "Vivian's TT Cutting Tool",
    icon: process.env.TTCUT_MAC_ICON || 'public/vivian-tool-icon.png',
    sign: Boolean(process.env.TTCUT_MAC_SIGNING_IDENTITY),
  },
};
